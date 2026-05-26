from fastapi import FastAPI, APIRouter, HTTPException, Depends, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import io
import csv
import re
import ssl
import uuid
import logging
import asyncio
import imaplib
import email as email_lib
from email.header import decode_header
from email.utils import parseaddr, parsedate_to_datetime
from email.message import EmailMessage
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional, Literal
from datetime import datetime, timezone, timedelta
import jwt
from cryptography.fernet import Fernet
from langdetect import detect, DetectorFactory
from emergentintegrations.llm.chat import LlmChat, UserMessage

DetectorFactory.seed = 0
ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

MONGO_URL = os.environ['MONGO_URL']
DB_NAME = os.environ['DB_NAME']
JWT_SECRET = os.environ['JWT_SECRET']
FERNET_KEY = os.environ['FERNET_KEY']
EMERGENT_LLM_KEY = os.environ['EMERGENT_LLM_KEY']
JWT_ALG = "HS256"

fernet = Fernet(FERNET_KEY.encode())
client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

app = FastAPI()
api_router = APIRouter(prefix="/api")
security = HTTPBearer()

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


# ---------- Models ----------
class YandexLoginIn(BaseModel):
    yandex_email: EmailStr
    app_password: str

class UserOut(BaseModel):
    id: str
    yandex_email: str

class GenerateDraftIn(BaseModel):
    email_id: Optional[str] = None
    thread_id: Optional[str] = None
    instructions: Optional[str] = None

class RegenerateDraftIn(BaseModel):
    instructions: Optional[str] = None
    current_body: Optional[str] = None

class DraftUpdateIn(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None

class ResetIn(BaseModel):
    forget_credentials: bool = False


class CampaignContactIn(BaseModel):
    email: str
    name: Optional[str] = ""
    company: Optional[str] = ""
    domain: Optional[str] = ""

class CampaignCreateIn(BaseModel):
    name: str
    subject: str
    brief: str
    tone: Optional[str] = "warm"
    language_mode: Optional[str] = "auto"  # auto | en | ru
    use_user_style: bool = True
    exclude_recent_days: int = 14
    contacts: List[CampaignContactIn]
    save_audience_as: Optional[str] = None  # if set, also save audience

class AudienceCreateIn(BaseModel):
    name: str
    contacts: List[CampaignContactIn]

class CampaignDraftEditIn(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None

class CampaignRegenerateIn(BaseModel):
    instructions: Optional[str] = None


# ---------- Auth helpers ----------
def make_token(user_id: str) -> str:
    payload = {"sub": user_id, "exp": datetime.now(timezone.utc) + timedelta(days=30)}
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)

async def get_current_user(creds: HTTPAuthorizationCredentials = Depends(security)):
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=[JWT_ALG])
        user_id = payload["sub"]
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await db.users.find_one({"id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


# ---------- Auth Routes ----------
@api_router.post("/auth/yandex-login")
async def yandex_login(data: YandexLoginIn):
    """Single-step login: validate against Yandex IMAP. If valid, upsert user and return JWT."""
    yandex_email = data.yandex_email.lower()

    def _test():
        imap = _connect_imap(yandex_email, data.app_password)
        imap.logout()
    try:
        await asyncio.get_event_loop().run_in_executor(None, _test)
    except Exception as e:
        msg = str(e)
        if "AUTHENTICATIONFAILED" in msg or "invalid credentials" in msg.lower():
            raise HTTPException(status_code=401, detail="Invalid Yandex email or app password. Check your app password at id.yandex.com/security/app-passwords")
        raise HTTPException(status_code=400, detail=f"Yandex login failed: {msg}")

    enc = fernet.encrypt(data.app_password.encode()).decode()
    existing = await db.users.find_one({"yandex_email": yandex_email}, {"_id": 0})
    if existing:
        user_id = existing["id"]
        await db.users.update_one(
            {"id": user_id},
            {"$set": {"yandex_password_enc": enc, "last_login_at": datetime.now(timezone.utc).isoformat()}},
        )
    else:
        user_id = str(uuid.uuid4())
        await db.users.insert_one({
            "id": user_id,
            "yandex_email": yandex_email,
            "yandex_password_enc": enc,
            "style_profile": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "last_login_at": datetime.now(timezone.utc).isoformat(),
        })
    return {"token": make_token(user_id), "user": {"id": user_id, "yandex_email": yandex_email}}


@api_router.get("/auth/me", response_model=UserOut)
async def me(user=Depends(get_current_user)):
    return UserOut(id=user["id"], yandex_email=user["yandex_email"])


# ---------- IMAP helpers ----------
YANDEX_IMAP_HOST = "imap.yandex.com"
YANDEX_IMAP_PORT = 993

def _decode_header_str(value) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out = []
    for text, charset in parts:
        if isinstance(text, bytes):
            try:
                out.append(text.decode(charset or "utf-8", errors="replace"))
            except Exception:
                out.append(text.decode("utf-8", errors="replace"))
        else:
            out.append(text)
    return "".join(out)

def _get_body(msg) -> str:
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get("Content-Disposition") or "")
            # Skip attachments entirely (any disposition with "attachment", or non-text/*)
            if "attachment" in cdispo.lower():
                continue
            if ctype == "text/plain":
                try:
                    payload = part.get_payload(decode=True)
                    charset = part.get_content_charset() or "utf-8"
                    body = payload.decode(charset, errors="replace")
                    break
                except Exception:
                    continue
        if not body:
            for part in msg.walk():
                cdispo = str(part.get("Content-Disposition") or "")
                if "attachment" in cdispo.lower():
                    continue
                if part.get_content_type() == "text/html":
                    try:
                        payload = part.get_payload(decode=True)
                        charset = part.get_content_charset() or "utf-8"
                        html = payload.decode(charset, errors="replace")
                        # strip tags + collapse whitespace
                        html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.IGNORECASE | re.DOTALL)
                        body = re.sub(r"<[^>]+>", " ", html)
                        body = re.sub(r"\s+", " ", body).strip()
                        break
                    except Exception:
                        continue
    else:
        try:
            payload = msg.get_payload(decode=True)
            charset = msg.get_content_charset() or "utf-8"
            body = payload.decode(charset, errors="replace") if payload else ""
        except Exception:
            body = msg.get_payload() or ""
    # Strip lines that look like base64/binary noise (long unbroken strings of non-space chars)
    if body:
        cleaned_lines = []
        for line in body.split("\n"):
            if len(line) > 200 and " " not in line.strip():
                continue  # skip base64/quoted-printable blob lines
            cleaned_lines.append(line)
        body = "\n".join(cleaned_lines)
    return body[:8000]


# ---------- Attachments ----------
import base64

ATTACHMENT_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
ATTACHMENT_EXTRACT_CHAR_CAP = 8000       # cap extracted text per attachment


def _extract_attachments(msg, store_bytes: bool = True) -> list:
    """Walk a parsed RFC822 message and return a list of stored attachments.
    Each entry: {filename, mime_type, size, content_b64 or None (if too big), too_big: bool}
    Aggregate cap of 12MB per email to stay safely under MongoDB's 16MB doc limit.

    When store_bytes=False (used for very large mailboxes): extract text inline and
    store it in entry["attachment_text"] instead of keeping the raw bytes around.
    """
    out = []
    if not msg.is_multipart():
        return out
    AGG_CAP = 12 * 1024 * 1024
    total_stored = 0
    for part in msg.walk():
        cdispo = str(part.get("Content-Disposition") or "")
        if "attachment" not in cdispo.lower() and "inline" not in cdispo.lower():
            continue
        filename = part.get_filename() or ""
        try:
            filename = _decode_header_str(filename) if filename else ""
        except Exception:
            pass
        if not filename:
            continue
        mime_type = part.get_content_type() or "application/octet-stream"
        try:
            payload = part.get_payload(decode=True) or b""
        except Exception:
            payload = b""
        size = len(payload)
        if size == 0:
            continue
        entry = {
            "filename": filename[:200],
            "mime_type": mime_type,
            "size": size,
            "content_b64": None,
            "too_big": False,
        }
        if size > ATTACHMENT_MAX_BYTES:
            entry["too_big"] = True
        elif store_bytes:
            if total_stored + size > AGG_CAP:
                entry["too_big"] = True
            else:
                entry["content_b64"] = base64.b64encode(payload).decode("ascii")
                total_stored += size
        else:
            # Large-mailbox mode: extract text NOW, discard bytes
            try:
                tmp_att = {
                    "filename": entry["filename"],
                    "mime_type": mime_type,
                    "size": size,
                    "content_b64": base64.b64encode(payload).decode("ascii"),
                    "too_big": False,
                }
                txt = _extract_text_from_attachment(tmp_att)
                entry["attachment_text"] = txt
                entry["content_b64"] = None  # bytes discarded
            except Exception as ex:
                logger.warning(f"inline extract failed {filename}: {ex}")
                entry["attachment_text"] = ""
        out.append(entry)
        if len(out) >= 20:
            break  # safety: max 20 attachments per email
    return out


def _extract_text_from_attachment(att: dict) -> str:
    """Extract text from a stored attachment dict. Returns up to ATTACHMENT_EXTRACT_CHAR_CAP chars."""
    if not att or att.get("too_big") or not att.get("content_b64"):
        return ""
    try:
        raw = base64.b64decode(att["content_b64"])
    except Exception:
        return ""
    mime = (att.get("mime_type") or "").lower()
    filename = (att.get("filename") or "").lower()
    text = ""
    try:
        if mime == "application/pdf" or filename.endswith(".pdf"):
            from pypdf import PdfReader
            from io import BytesIO
            reader = PdfReader(BytesIO(raw))
            pages = []
            for p in reader.pages[:30]:  # cap at 30 pages
                try:
                    pages.append(p.extract_text() or "")
                except Exception:
                    pages.append("")
            text = "\n".join(pages)
        elif filename.endswith(".docx") or "wordprocessingml" in mime:
            from docx import Document
            from io import BytesIO
            doc = Document(BytesIO(raw))
            text = "\n".join(p.text for p in doc.paragraphs)
        elif filename.endswith(".xlsx") or "spreadsheetml" in mime:
            from openpyxl import load_workbook
            from io import BytesIO
            wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
            chunks = []
            for ws in wb.worksheets[:5]:  # cap at 5 sheets
                chunks.append(f"# Sheet: {ws.title}")
                row_count = 0
                for row in ws.iter_rows(values_only=True):
                    if row_count >= 200:
                        break
                    chunks.append("\t".join("" if v is None else str(v) for v in row))
                    row_count += 1
            text = "\n".join(chunks)
        elif mime.startswith("image/") or filename.endswith((".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp")):
            import pytesseract
            from PIL import Image
            from io import BytesIO
            img = Image.open(BytesIO(raw))
            # eng + rus (we may add more languages as user mailbox grows)
            text = pytesseract.image_to_string(img, lang="eng+rus")
        elif mime.startswith("text/") or filename.endswith((".txt", ".csv", ".log", ".md")):
            for enc in ("utf-8", "cp1251", "latin-1"):
                try:
                    text = raw.decode(enc)
                    break
                except Exception:
                    continue
    except Exception as e:
        logger.warning(f"attachment extract failed {filename}: {e}")
        return ""
    text = (text or "").strip()
    if len(text) > ATTACHMENT_EXTRACT_CHAR_CAP:
        text = text[:ATTACHMENT_EXTRACT_CHAR_CAP] + "…[truncated]"
    return text


async def _ensure_attachment_text(email_id: str, user_id: str) -> str:
    """Return cached or freshly-extracted attachment_text for an email. Caches in db.emails.
    Runs CPU-bound extraction (pypdf/OCR) in a thread executor to avoid blocking the event loop.
    """
    row = await db.emails.find_one(
        {"user_id": user_id, "id": email_id},
        {"_id": 0, "attachments": 1, "attachment_text": 1},
    )
    if not row:
        return ""
    cached = row.get("attachment_text")
    if cached is not None:  # explicit "" means we tried and got nothing
        return cached or ""
    atts = row.get("attachments") or []
    if not atts:
        await db.emails.update_one({"user_id": user_id, "id": email_id}, {"$set": {"attachment_text": ""}})
        return ""

    def _extract_all_sync(attachments):
        parts = []
        for att in attachments:
            t = _extract_text_from_attachment(att)
            if t:
                parts.append(f"[Attachment: {att.get('filename','')}]\n{t}")
        return "\n\n".join(parts)

    combined = await asyncio.to_thread(_extract_all_sync, atts)
    await db.emails.update_one(
        {"user_id": user_id, "id": email_id},
        {"$set": {"attachment_text": combined}},
    )
    return combined

def _connect_imap(email_addr: str, password: str, timeout: int = 90) -> imaplib.IMAP4_SSL:
    ctx = ssl.create_default_context()
    imap = imaplib.IMAP4_SSL(YANDEX_IMAP_HOST, YANDEX_IMAP_PORT, ssl_context=ctx, timeout=timeout)
    imap.login(email_addr, password)
    # Set socket timeout so a stuck FETCH eventually fails instead of hanging forever
    try:
        imap.sock.settimeout(timeout)
    except Exception:
        pass
    return imap

def normalize_subject(s: str) -> str:
    """Strip Re:, Fwd:, RE:, FW:, SV:, AW:, Ответ: etc. prefixes."""
    s = (s or "").strip()
    while True:
        m = re.match(r"^(re|fwd?|fw|sv|aw|ответ|пере)\s*[:\-]\s*", s, re.IGNORECASE)
        if not m:
            break
        s = s[m.end():]
    return s.strip()


def thread_key(normalized_subj: str, other_party_addr: str) -> str:
    return f"{(normalized_subj or '').lower()}||{(other_party_addr or '').lower()}"


def detect_language(text: str) -> str:
    try:
        return detect(text[:2000]) if text and text.strip() else "en"
    except Exception:
        return "en"

def extract_company_from_email(addr: str, name: str = "") -> Optional[dict]:
    if not addr or "@" not in addr:
        return None
    domain = addr.split("@")[-1].lower().strip()
    skip = {"gmail.com", "yandex.com", "yandex.ru", "yahoo.com", "hotmail.com",
            "outlook.com", "icloud.com", "mail.ru", "proton.me", "protonmail.com",
            "aol.com", "live.com", "msn.com"}
    if domain in skip:
        return None
    raw = domain.split(".")[0]
    company_name = raw.replace("-", " ").replace("_", " ").title()
    return {"domain": domain, "company": company_name, "contact_name": name or addr.split("@")[0]}


def _parse_imap_message(raw: bytes, folder: str, uid_str: str, store_attachment_bytes: bool = True) -> Optional[dict]:
    try:
        msg = email_lib.message_from_bytes(raw)
        subject = _decode_header_str(msg.get("Subject", ""))
        from_name, from_addr = parseaddr(_decode_header_str(msg.get("From", "")))
        to_name, to_addr = parseaddr(_decode_header_str(msg.get("To", "")))
        date_str = msg.get("Date", "")
        try:
            sent_at = parsedate_to_datetime(date_str).astimezone(timezone.utc).isoformat() if date_str else datetime.now(timezone.utc).isoformat()
        except Exception:
            sent_at = datetime.now(timezone.utc).isoformat()
        body = _get_body(msg)
        attachments = _extract_attachments(msg, store_bytes=store_attachment_bytes)
        # Aggregate per-email attachment_text if extraction was inlined (store_bytes=False)
        att_text_inline = None
        if not store_attachment_bytes and attachments:
            parts = []
            for att in attachments:
                t = att.get("attachment_text") or ""
                if t:
                    parts.append(f"[Attachment: {att.get('filename','')}]\n{t}")
            att_text_inline = "\n\n".join(parts) if parts else ""
        message_id = msg.get("Message-ID", "") or msg.get("Message-Id", "") or uid_str
        out = {
            "message_id": message_id.strip(),
            "imap_uid": int(uid_str) if uid_str.isdigit() else 0,
            "in_reply_to": (msg.get("In-Reply-To", "") or "").strip(),
            "references": (msg.get("References", "") or "").strip(),
            "subject": subject,
            "from_name": from_name,
            "from_addr": from_addr.lower() if from_addr else "",
            "to_name": to_name,
            "to_addr": to_addr.lower() if to_addr else "",
            "body": body,
            "snippet": body[:280],
            "sent_at": sent_at,
            "folder": folder,
            "language": detect_language(body or subject),
            "attachments": attachments,
        }
        if att_text_inline is not None:
            out["attachment_text"] = att_text_inline
        return out
    except Exception as e:
        logger.warning(f"parse error uid={uid_str}: {e}")
        return None


def _bulk_fetch_uids(imap: imaplib.IMAP4_SSL, uids: list, chunk: int = 50, on_batch=None) -> list:
    """Fetch many messages in one IMAP FETCH command per chunk. Returns [(uid_str, raw_bytes), ...].
    on_batch(parsed_count_in_this_batch) — optional callback fired after each FETCH batch completes.

    Raises ConnectionError if the underlying IMAP socket dies (socket timeout, EOF) so the
    caller can abandon this connection and start a fresh one instead of spinning on a dead socket.
    """
    out = []
    DEAD_SOCKET_HINTS = ("timed out", "EOF", "abort", "closed", "broken pipe", "reset by peer")
    for i in range(0, len(uids), chunk):
        batch = uids[i:i+chunk]
        ids_str = b",".join(batch).decode() if isinstance(batch[0], bytes) else ",".join(batch)
        batch_out = []
        try:
            typ, data = imap.uid("FETCH", ids_str, "(RFC822)")
        except Exception as e:
            emsg = str(e).lower()
            if any(h in emsg for h in DEAD_SOCKET_HINTS):
                # Socket is dead — bail out so the outer loop can reconnect.
                raise ConnectionError(f"IMAP socket dead: {e}") from e
            logger.warning(f"bulk fetch error: {e}")
            if on_batch:
                try: on_batch(0)
                except Exception: pass
            continue
        if typ != "OK" or not data:
            if on_batch:
                try: on_batch(0)
                except Exception: pass
            continue
        for entry in data:
            if isinstance(entry, tuple) and len(entry) >= 2:
                meta = entry[0]
                raw = entry[1]
                if not raw:
                    continue
                m = re.search(rb"UID\s+(\d+)", meta or b"")
                uid = m.group(1).decode() if m else ""
                batch_out.append((uid, raw))
        out.extend(batch_out)
        if on_batch:
            try: on_batch(len(batch_out))
            except Exception: pass
    return out


def _fetch_uid_chunk_isolated(yandex_email: str, password: str, folder: str, uids: list, on_parsed_batch=None, store_attachment_bytes: bool = True) -> list:
    """Open a dedicated IMAP connection and fetch a chunk of UIDs. Used for parallelism.
    on_parsed_batch(list_of_parsed_emails) — optional callback fired after each 50-UID batch parsed.
    Reconnects the IMAP socket if it dies mid-fetch (Yandex sometimes times out on long sessions).
    """
    out = []
    MAX_RECONNECTS = 3
    reconnects = 0
    idx = 0  # next UID index to fetch
    imap = None
    # Check the cancel flag if the caller's on_parsed_batch carries one (set by _make_*_cb)
    cancel_check = getattr(on_parsed_batch, "_cancel_flag", None)
    try:
        while idx < len(uids):
            # Quick top-of-loop bail on cancel
            if cancel_check and cancel_check.get("requested"):
                raise CancelledSync()
            # (Re)connect if needed
            if imap is None:
                try:
                    imap = _connect_imap(yandex_email, password)
                    imap.select(f'"{folder}"', readonly=True)
                except Exception as e:
                    logger.warning(f"reconnect failed for {folder}: {e}")
                    break
            batch_uids = uids[idx:idx+50]
            try:
                fetched = _bulk_fetch_uids(imap, batch_uids, chunk=50)
            except ConnectionError as ce:
                # IMAP socket died — discard this connection, reconnect, retry the same batch
                logger.warning(f"IMAP socket died on {folder} chunk @ idx={idx}: {ce}")
                try: imap.logout()
                except Exception: pass
                imap = None
                reconnects += 1
                if reconnects > MAX_RECONNECTS:
                    logger.warning(f"giving up on chunk after {reconnects} reconnects")
                    break
                # tiny backoff before retrying
                import time as _t
                _t.sleep(1.5)
                continue
            except Exception as e:
                logger.warning(f"unexpected fetch error on {folder} idx={idx}: {e}")
                idx += 50  # skip this batch and keep going
                continue
            parsed_batch = []
            for uid_str, raw in fetched:
                parsed = _parse_imap_message(raw, folder, uid_str, store_attachment_bytes=store_attachment_bytes)
                if parsed:
                    parsed_batch.append(parsed)
            if on_parsed_batch and parsed_batch:
                try:
                    on_parsed_batch(parsed_batch)
                except CancelledSync:
                    # User cancelled — abort cleanly, drop the connection
                    raise
                except Exception as cbex:
                    logger.warning(f"on_parsed_batch error: {cbex}")
            if on_parsed_batch is None:
                out.extend(parsed_batch)
            idx += 50
    finally:
        if imap is not None:
            try: imap.logout()
            except Exception: pass
    return out


def fetch_folder_emails_parallel(yandex_email: str, password: str, folder: str, limit: Optional[int] = None, since_uid: int = 0, parallelism: int = 2, progress_cb=None, chunk_cb=None, store_attachment_bytes: bool = True) -> tuple:
    """Discover UIDs on one connection, then fetch them in parallel on multiple connections.
    Uses many SMALL chunks (~200 UIDs each) with a bounded worker pool, so progress + chunk
    callbacks fire frequently (every ~50 emails per worker batch).

    limit=None (default): no cap — fetch every email in the folder.
    progress_cb(done:int, total:int) — called as parsed emails accumulate (thread-safe expected).
    chunk_cb(parsed_emails:list) — called with each 50-email batch so caller can stream-insert.
                                    When chunk_cb is set, parsed emails are NOT accumulated
                                    in memory (caller is responsible for persistence).
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    # Step 1: discover UIDs
    try:
        imap = _connect_imap(yandex_email, password)
        try:
            status_, _ = imap.select(f'"{folder}"', readonly=True)
            if status_ != "OK":
                return [], since_uid
            if since_uid > 0:
                status_, data = imap.uid("SEARCH", None, f"UID {since_uid + 1}:*")
            else:
                status_, data = imap.uid("SEARCH", None, "ALL")
        finally:
            try: imap.logout()
            except Exception: pass
    except Exception as e:
        logger.warning(f"discover UIDs failed for {folder}: {e}")
        return [], since_uid
    if status_ != "OK" or not data or not data[0]:
        return [], since_uid
    uids = data[0].split()
    # Only apply a cap if the caller explicitly set one
    if since_uid == 0 and limit is not None and len(uids) > limit:
        uids = uids[-limit:]
    if not uids:
        if progress_cb:
            try: progress_cb(0, 0)
            except Exception: pass
        return [], since_uid

    total = len(uids)
    if progress_cb:
        try: progress_cb(0, total)
        except Exception: pass

    # Step 2: split into MANY small chunks of ~200 UIDs each
    CHUNK = 200
    chunks = [uids[i:i + CHUNK] for i in range(0, len(uids), CHUNK)]

    # Thread-safe state (only counters; we DO NOT keep parsed emails in RAM when streaming)
    lock = threading.Lock()
    streaming = chunk_cb is not None
    results = []  # remains empty when streaming
    highest = since_uid
    done = 0

    def _per_batch(parsed_batch):
        nonlocal done, highest
        with lock:
            for r in parsed_batch:
                if r["imap_uid"] > highest:
                    highest = r["imap_uid"]
            if not streaming:
                results.extend(parsed_batch)
            done += len(parsed_batch)
            local_done, local_total = done, total
        if chunk_cb and parsed_batch:
            try: chunk_cb(parsed_batch)
            except Exception as e:
                logger.warning(f"chunk_cb error: {e}")
        if progress_cb:
            try: progress_cb(local_done, local_total)
            except Exception: pass

    # Step 3: parallel fetch — bounded worker pool, many small chunks
    with ThreadPoolExecutor(max_workers=parallelism) as ex:
        futures = [
            ex.submit(_fetch_uid_chunk_isolated, yandex_email, password, folder, c, _per_batch, store_attachment_bytes)
            for c in chunks
        ]
        cancelled = False
        for fut in as_completed(futures):
            if cancelled:
                fut.cancel()
                continue
            try:
                fut.result(timeout=300)
            except CancelledSync:
                cancelled = True
                # Cancel everything else still pending
                for other in futures:
                    if not other.done():
                        other.cancel()
                logger.info(f"parallel fetch on {folder} cancelled by user")
            except Exception as e:
                logger.warning(f"parallel chunk failed: {e}")
        if cancelled:
            raise CancelledSync()

    return results, highest


def fetch_folder_emails(imap: imaplib.IMAP4_SSL, folder: str, limit: int, since_uid: int = 0) -> tuple:
    """Bulk-fetch emails from a folder.
    If since_uid > 0: incremental — only fetch UIDs greater than since_uid (no limit).
    Else: full — fetch the last `limit` messages.
    Returns (list_of_parsed_emails, highest_uid_seen).
    """
    results = []
    highest = since_uid
    try:
        status_, _ = imap.select(f'"{folder}"', readonly=True)
        if status_ != "OK":
            return results, highest
        if since_uid > 0:
            status_, data = imap.uid("SEARCH", None, f"UID {since_uid + 1}:*")
        else:
            status_, data = imap.uid("SEARCH", None, "ALL")
        if status_ != "OK" or not data or not data[0]:
            return results, highest
        uids = data[0].split()
        if since_uid == 0 and len(uids) > limit:
            uids = uids[-limit:]
        if not uids:
            return results, highest
        fetched = _bulk_fetch_uids(imap, uids)
        for uid_str, raw in fetched:
            parsed = _parse_imap_message(raw, folder, uid_str)
            if not parsed:
                continue
            results.append(parsed)
            if parsed["imap_uid"] > highest:
                highest = parsed["imap_uid"]
    except Exception as e:
        logger.warning(f"folder {folder} error: {e}")
    return results, highest


def _find_special_folder(imap: imaplib.IMAP4_SSL, flag: str, fallbacks: list) -> str:
    """Find an IMAP folder by RFC 6154 special-use flag (e.g. \\Drafts, \\Sent). Fallback to common names."""
    try:
        typ, data = imap.list()
        if typ == "OK" and data:
            for raw in data:
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
                if flag in line:
                    m = re.search(r'"([^"]+)"\s*$', line)
                    if m:
                        return m.group(1)
                    parts = line.split()
                    if parts:
                        return parts[-1].strip('"')
    except Exception as e:
        logger.warning(f"_find_special_folder LIST error: {e}")
    for name in fallbacks:
        try:
            typ, _ = imap.select(f'"{name}"', readonly=True)
            if typ == "OK":
                return name
        except Exception:
            continue
    return fallbacks[0] if fallbacks else "INBOX"


def _find_drafts_folder(imap: imaplib.IMAP4_SSL) -> str:
    return _find_special_folder(imap, "\\Drafts", ["Drafts", "Черновики", "INBOX/Drafts"])


def _find_sent_folder(imap: imaplib.IMAP4_SSL) -> str:
    return _find_special_folder(imap, "\\Sent", ["Sent", "Отправленные", "Sent Items", "INBOX/Sent"])


def save_draft_to_yandex(imap: imaplib.IMAP4_SSL, from_addr: str, from_name: str,
                          to_addr: str, to_name: str, subject: str, body: str,
                          in_reply_to: str = "", references: str = "") -> tuple:
    """Save a draft to Yandex Drafts folder. Returns (ok: bool, error: str)."""
    last_err = "unknown"
    try:
        from email.utils import formataddr, make_msgid, formatdate
        msg = EmailMessage()
        msg["From"] = formataddr((str(from_name or ""), str(from_addr)))
        msg["To"] = formataddr((str(to_name or ""), str(to_addr)))
        msg["Subject"] = subject or ""
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain="yandex.com")
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
        if references:
            msg["References"] = references
        msg.set_content(body or "", subtype="plain", charset="utf-8")

        folder = _find_drafts_folder(imap)
        # imaplib.Time2Internaldate requires tz-aware datetime on modern Python
        when = datetime.now(timezone.utc)
        for folder_arg in (f'"{folder}"', folder):
            try:
                result = imap.append(folder_arg, "\\Draft", imaplib.Time2Internaldate(when), msg.as_bytes())
                if result and result[0] == "OK":
                    return True, ""
                last_err = f"APPEND to {folder_arg} returned {result}"
            except Exception as e:
                last_err = str(e)
                continue
        return False, f"APPEND to {folder} failed: {last_err}"
    except Exception as e:
        logger.error(f"save_draft_to_yandex failed: {e}")
        return False, str(e)


# ---------- IMAP routes (legacy connect kept for compat, no-op since yandex-login handles it) ----------
@api_router.post("/imap/disconnect")
async def imap_disconnect(user=Depends(get_current_user)):
    """Removes Yandex credentials. User must sign in again."""
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"yandex_password_enc": None}},
    )
    return {"ok": True}


@api_router.post("/reset")
async def reset_data(data: ResetIn, user=Depends(get_current_user)):
    """Wipe all synced data + campaigns + audiences for the current user.
    Also force-kills any in-flight sync job so a fresh sync starts from UID 0."""
    uid = user["id"]
    # Force-kill any active/zombie sync jobs FIRST so the watcher signal stops them
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.sync_jobs.update_many(
        {"user_id": uid, "state": {"$in": ["queued", "running", "cancelling"]}},
        {"$set": {
            "state": "cancelled",
            "error": "Reset by user — sync force-killed",
            "ended_at": now_iso,
        }},
    )
    await db.emails.delete_many({"user_id": uid})
    await db.threads.delete_many({"user_id": uid})
    await db.drafts.delete_many({"user_id": uid})
    await db.companies.delete_many({"user_id": uid})
    await db.campaigns.delete_many({"user_id": uid})
    await db.audiences.delete_many({"user_id": uid})
    # Also wipe stale/old sync_jobs records so the dashboard doesn't show ghost progress
    await db.sync_jobs.delete_many({"user_id": uid})
    update = {"style_profile": None, "last_synced_at": None, "last_uids": {}}
    if data.forget_credentials:
        update["yandex_password_enc"] = None
    await db.users.update_one({"id": uid}, {"$set": update})
    return {"ok": True, "logout_required": data.forget_credentials}


# ---------- Mailbox Sync ----------
class CancelledSync(Exception):
    """Raised inside the IMAP fetch thread when the user requested cancellation."""
    pass


async def _update_job(job_id: str, **fields):
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.sync_jobs.update_one({"id": job_id}, {"$set": fields})


async def _run_sync_job(user_id: str, job_id: str):
    """Background task: performs full IMAP sync for a user, with progress updates."""
    try:
        user = await db.users.find_one({"id": user_id}, {"_id": 0})
        if not user:
            await _update_job(job_id, state="error", error="User not found")
            return
        if not user.get("yandex_password_enc"):
            await _update_job(job_id, state="error", error="Yandex not connected")
            return

        yandex_email = user["yandex_email"]
        password = fernet.decrypt(user["yandex_password_enc"].encode()).decode()

        await _update_job(job_id, state="running", stage="connecting", progress=5, message="Connecting to Yandex…")

        def _probe():
            imap_probe = _connect_imap(yandex_email, password)
            try:
                return _find_sent_folder(imap_probe)
            finally:
                try: imap_probe.logout()
                except Exception: pass

        loop = asyncio.get_event_loop()
        sent_folder = await loop.run_in_executor(None, _probe)
        last_uids = user.get("last_uids") or {}

        # Determine attachment storage mode based on existing mailbox size.
        # Attachments (PDFs, images, etc.) can balloon MongoDB storage 10–100×.
        # We default to NOT storing raw attachment bytes — text is still extracted
        # inline so AI/drafts retain full capability. Bytes are only kept for very
        # small mailboxes where the bloat risk is negligible.
        ATTACHMENT_BYTES_KEEP_THRESHOLD = int(os.environ.get("LARGE_MAILBOX_THRESHOLD", "500"))
        existing_email_count = await db.emails.count_documents({"user_id": user["id"]})
        store_attachment_bytes = existing_email_count <= ATTACHMENT_BYTES_KEEP_THRESHOLD
        if not store_attachment_bytes:
            logger.info(f"large-mailbox mode: {existing_email_count} existing emails → text-only attachments (no raw bytes)")

        # Pre-load existing message_ids for dedup during streaming inserts.
        # Skip on a true first sync (nothing to dedup against).
        existing_mids = set()
        if existing_email_count > 0:
            async for row in db.emails.find({"user_id": user["id"]}, {"_id": 0, "message_id": 1}):
                mid = row.get("message_id")
                if mid:
                    existing_mids.add(mid)

        # Shared mutable counters across stages
        counters = {"inbox_fetched": 0, "outbox_fetched": 0, "inbox_inserted": 0, "outbox_inserted": 0}
        mids_lock = asyncio.Lock()
        # Throttle DB writes to ~1.5s
        progress_throttle = {"inbox": 0.0, "outbox": 0.0}
        # Track in-flight chunk inserts so we can drain before rebuilding threads
        pending_inserts = []
        # Track highest UID seen per (direction, folder) for incremental persistence
        highest_uid_per_folder = {"INBOX": int(last_uids.get("INBOX") or 0),
                                  sent_folder: int(last_uids.get(sent_folder) or 0)}
        last_uid_persist_at = {"count": 0}  # persist every 500 inserts
        # Shared cancel flag — accessed by both the asyncio loop AND IMAP fetch threads.
        # Python's GIL guarantees atomic reads/writes to a dict slot.
        cancel_flag = {"requested": False}
        import time as _time

        async def _cancel_watcher():
            """Background task: poll the DB once per second for a cancel signal.
            Sets cancel_flag if state changed to cancelling/cancelled OR the job was deleted (reset)."""
            while not cancel_flag["requested"]:
                try:
                    row = await db.sync_jobs.find_one({"id": job_id}, {"_id": 0, "state": 1})
                    if row is None:
                        # Job was deleted (likely from a Reset) — treat as cancelled
                        cancel_flag["requested"] = True
                        logger.info(f"sync job {job_id}: job document missing — treating as cancelled")
                        return
                    state = row.get("state")
                    if state in ("cancelling", "cancelled"):
                        cancel_flag["requested"] = True
                        logger.info(f"sync job {job_id}: cancel signal received (state={state})")
                        return
                    if state in ("error", "done"):
                        return
                except Exception:
                    pass
                await asyncio.sleep(1.0)

        watcher_task = asyncio.create_task(_cancel_watcher())

        async def _insert_chunk(parsed_chunk, direction):
            nonlocal existing_mids
            new_docs = []
            async with mids_lock:
                for e in parsed_chunk:
                    mid = (e.get("message_id") or "").strip()
                    if mid and mid in existing_mids:
                        continue
                    new_docs.append({**e, "id": str(uuid.uuid4()), "user_id": user["id"], "direction": direction})
                    if mid:
                        existing_mids.add(mid)
            if new_docs:
                try:
                    await db.emails.insert_many(new_docs, ordered=False)
                    counters[f"{direction}_inserted"] += len(new_docs)
                    # Track highest UID for incremental resume
                    folder_for_dir = "INBOX" if direction == "inbox" else sent_folder
                    max_uid_in_chunk = max((d.get("imap_uid") or 0) for d in new_docs)
                    if max_uid_in_chunk > highest_uid_per_folder.get(folder_for_dir, 0):
                        highest_uid_per_folder[folder_for_dir] = max_uid_in_chunk
                    # Persist last_uids every ~500 inserts so a backend restart resumes correctly
                    last_uid_persist_at["count"] += len(new_docs)
                    if last_uid_persist_at["count"] >= 500:
                        last_uid_persist_at["count"] = 0
                        try:
                            await db.users.update_one(
                                {"id": user["id"]},
                                {"$set": {"last_uids": dict(highest_uid_per_folder)}},
                            )
                        except Exception as ex:
                            logger.warning(f"incremental last_uids persist failed: {ex}")
                except Exception as ex:
                    logger.warning(f"streaming insert failed: {ex}")

        def _make_progress_cb(direction, base, span):
            def cb(done, total):
                # Cheap, lock-free, in-thread cancel check
                if cancel_flag["requested"]:
                    raise CancelledSync()
                # Throttle: skip if we updated less than 1.5s ago and we're not at the end
                now = _time.time()
                if total and done < total and (now - progress_throttle[direction]) < 1.5:
                    counters[f"{direction}_fetched"] = done
                    return
                progress_throttle[direction] = now
                pct = base + (int(span * (done / total)) if total else span)
                counters[f"{direction}_fetched"] = done
                msg = f"Fetching {direction} · {done}/{total}"
                # Fire-and-forget: don't block the IMAP fetch thread on Mongo writes
                try:
                    asyncio.run_coroutine_threadsafe(
                        _update_job(job_id, progress=min(pct, base + span),
                                    message=msg, counts=dict(counters)),
                        loop,
                    )
                except Exception: pass
            return cb

        def _make_chunk_cb(direction):
            def cb(parsed_chunk):
                # Cheap, lock-free, in-thread cancel check — runs BEFORE we schedule the insert
                if cancel_flag["requested"]:
                    raise CancelledSync()
                # Fire-and-forget streaming insert. Memory stays bounded because each
                # parsed_chunk is ~50 emails (8KB body cap) ≈ 500KB.
                try:
                    fut = asyncio.run_coroutine_threadsafe(
                        _insert_chunk(parsed_chunk, direction),
                        loop,
                    )
                    pending_inserts.append(fut)
                except Exception as ex:
                    logger.warning(f"chunk schedule failed: {ex}")
            # Attach the flag so the IMAP worker can short-circuit between batches
            cb._cancel_flag = cancel_flag
            return cb

        await _update_job(job_id, stage="fetching_inbox", progress=15, message="Fetching inbox…")
        inbox, inbox_last = await loop.run_in_executor(
            None,
            lambda: fetch_folder_emails_parallel(
                yandex_email, password, "INBOX", limit=None,
                since_uid=int(last_uids.get("INBOX") or 0), parallelism=2,
                progress_cb=_make_progress_cb("inbox", 15, 30),
                chunk_cb=_make_chunk_cb("inbox"),
                store_attachment_bytes=store_attachment_bytes,
            ),
        )
        await _update_job(job_id, stage="fetching_sent", progress=45,
                          message=f"Fetched {counters['inbox_fetched']} inbox · loading sent…",
                          counts=dict(counters))
        sent, sent_last = await loop.run_in_executor(
            None,
            lambda: fetch_folder_emails_parallel(
                yandex_email, password, sent_folder, limit=None,
                since_uid=int(last_uids.get(sent_folder) or 0), parallelism=2,
                progress_cb=_make_progress_cb("outbox", 45, 20),
                chunk_cb=_make_chunk_cb("outbox"),
                store_attachment_bytes=store_attachment_bytes,
            ),
        )

        await _update_job(job_id, stage="indexing", progress=68,
                          message=f"Indexing {counters['inbox_inserted'] + counters['outbox_inserted']} new emails…",
                          counts=dict(counters))

        # Drain any in-flight chunk inserts before rebuilding threads/companies
        if pending_inserts:
            try:
                await asyncio.gather(
                    *[asyncio.wrap_future(f) for f in pending_inserts],
                    return_exceptions=True,
                )
            except Exception as ex:
                logger.warning(f"drain pending inserts failed: {ex}")

        inbox_last_uid, sent_last_uid = inbox_last, sent_last

        # Final flush of last_uids — capture the tail of inserts that didn't cross
        # the 500-insert threshold, so a backend restart after this point resumes correctly.
        try:
            await db.users.update_one(
                {"id": user["id"]},
                {"$set": {"last_uids": dict(highest_uid_per_folder)}},
            )
        except Exception as ex:
            logger.warning(f"final last_uids flush failed: {ex}")

        # Note: emails are already streaming-inserted; pass empty lists to skip re-insert.
        result = await _perform_sync_persistence(user, [], [], inbox_last_uid, sent_last_uid, sent_folder, job_id)
        # Merge fetched counts into final result for UI display
        result["inbox"] = counters["inbox_fetched"]
        result["outbox"] = counters["outbox_fetched"]
        result["new"] = counters["inbox_inserted"] + counters["outbox_inserted"]
        await _update_job(job_id, state="done", progress=100, stage="done",
                          message=f"Synced · {result['threads']} threads, {result['companies']} companies",
                          counts=result, ended_at=datetime.now(timezone.utc).isoformat())
        # Stop the cancel watcher
        watcher_task.cancel()
    except CancelledSync:
        logger.info(f"sync job {job_id} cancelled by user")
        # Stop the cancel watcher
        if 'watcher_task' in locals():
            try: watcher_task.cancel()
            except Exception: pass
        # Drain any pending inserts so already-fetched emails are persisted
        if 'pending_inserts' in locals() and pending_inserts:
            try:
                await asyncio.gather(*[asyncio.wrap_future(f) for f in pending_inserts],
                                     return_exceptions=True)
            except Exception: pass
        # Final flush of last_uids (only if user still exists)
        if 'highest_uid_per_folder' in locals():
            try:
                still_there = await db.users.find_one({"id": user["id"]}, {"_id": 0, "id": 1})
                if still_there:
                    await db.users.update_one(
                        {"id": user["id"]},
                        {"$set": {"last_uids": dict(highest_uid_per_folder)}},
                    )
            except Exception: pass
        # Only update the job if it still exists (Reset may have deleted it)
        job_still_exists = await db.sync_jobs.find_one({"id": job_id}, {"_id": 0, "id": 1})
        if job_still_exists:
            total_inserted = (counters["inbox_inserted"] + counters["outbox_inserted"]) if 'counters' in locals() else 0
            await _update_job(
                job_id, state="cancelled", progress=100, stage="cancelled",
                message=f"Cancelled · {total_inserted} new emails saved · click Sync to continue",
                counts=dict(counters) if 'counters' in locals() else {},
                ended_at=datetime.now(timezone.utc).isoformat(),
            )
    except Exception as e:
        # Stop the cancel watcher
        if 'watcher_task' in locals():
            try: watcher_task.cancel()
            except Exception: pass
        # If a CancelledSync got wrapped (e.g. by ThreadPoolExecutor), unwrap it
        if isinstance(e.__cause__, CancelledSync) or "CancelledSync" in repr(e):
            logger.info(f"sync job {job_id} cancelled (wrapped)")
            await _update_job(
                job_id, state="cancelled", progress=100, stage="cancelled",
                message="Cancelled by user · already-fetched emails saved",
                ended_at=datetime.now(timezone.utc).isoformat(),
            )
            return
        logger.exception(f"sync job {job_id} failed")
        await _update_job(job_id, state="error", error=str(e)[:500],
                          ended_at=datetime.now(timezone.utc).isoformat())


async def _perform_sync_persistence(user, inbox, sent, inbox_last_uid, sent_last_uid, sent_folder, job_id):
    """Persist fetched emails, rebuild threads + companies. Returns counts dict.

    Memory-bounded: streams emails from MongoDB via async cursor with field projection
    (no body/attachments loaded), so works on mailboxes of any size.
    """

    user_yandex = (user.get("yandex_email") or "").lower()

    # NOTE: when called from the streaming sync path, `inbox` and `sent` are empty —
    # all emails already went into MongoDB via chunk_cb. We still keep this branch
    # for backwards compatibility with any callers that pass pre-fetched email lists.
    if inbox or sent:
        existing_mids = set()
        cursor = db.emails.find({"user_id": user["id"]}, {"_id": 0, "message_id": 1})
        async for row in cursor:
            if row.get("message_id"):
                existing_mids.add(row["message_id"])

        new_docs = []
        for e in inbox + sent:
            mid = (e.get("message_id") or "").strip()
            if mid and mid in existing_mids:
                continue
            direction = "inbox" if e["folder"] == "INBOX" else "outbox"
            new_docs.append({**e, "id": str(uuid.uuid4()), "user_id": user["id"], "direction": direction})
            if mid:
                existing_mids.add(mid)
        if new_docs:
            await db.emails.insert_many(new_docs)
    else:
        new_docs = []

    await _update_job(job_id, stage="rebuilding_threads", progress=80,
                      message="Rebuilding threads…")

    # Rebuild threads + companies from full DB — STREAM via cursor with field projection.
    # body/attachments/attachment_text not needed here, so we project them away.
    await db.threads.delete_many({"user_id": user["id"]})
    await db.companies.delete_many({"user_id": user["id"]})

    PROJECTION = {
        "_id": 0, "id": 1, "message_id": 1, "in_reply_to": 1, "references": 1,
        "subject": 1, "from_name": 1, "from_addr": 1, "to_name": 1, "to_addr": 1,
        "snippet": 1, "sent_at": 1, "language": 1, "direction": 1, "folder": 1,
    }

    companies_map = {}
    threads_map = {}
    processed = 0

    cursor = db.emails.find({"user_id": user["id"]}, PROJECTION).sort("sent_at", 1)
    async for e in cursor:
        direction = e.get("direction", "inbox")
        # company extraction from "other side"
        other_addr = e.get("from_addr", "") if direction == "inbox" else e.get("to_addr", "")
        other_name = e.get("from_name", "") if direction == "inbox" else e.get("to_name", "")
        # Skip the user's own email — they are not their own contact
        skip_company = bool(other_addr and other_addr.lower() == user_yandex)
        c = None if skip_company else extract_company_from_email(other_addr, other_name)
        if c:
            key = c["domain"]
            if key not in companies_map:
                companies_map[key] = {
                    "id": str(uuid.uuid4()),
                    "user_id": user["id"],
                    "domain": c["domain"],
                    "company": c["company"],
                    "contacts_by_email": {},  # canonical: email -> best display name
                    "email_count": 0,
                    "last_seen": e["sent_at"],
                }
            cm = companies_map[key]
            email_lc = other_addr.lower()
            existing = cm["contacts_by_email"].get(email_lc, "")
            new_name = (other_name or "").strip()
            if new_name and (not existing or len(new_name) > len(existing)):
                cm["contacts_by_email"][email_lc] = new_name
            elif email_lc not in cm["contacts_by_email"]:
                cm["contacts_by_email"][email_lc] = new_name
            cm["email_count"] += 1
            if e["sent_at"] > cm["last_seen"]:
                cm["last_seen"] = e["sent_at"]

        # Thread grouping by (normalized subject, other_party)
        nsubj = normalize_subject(e.get("subject", ""))
        tkey = thread_key(nsubj, other_addr)
        if tkey not in threads_map:
            threads_map[tkey] = {
                "id": str(uuid.uuid4()),
                "user_id": user["id"],
                "subject": nsubj or "(no subject)",
                "other_party_addr": other_addr,
                "other_party_name": other_name,
                "messages": [],
                "last_at": e["sent_at"],
                "language": e.get("language", "en"),
                "has_inbound": False,
                "has_outbound": False,
            }
        t = threads_map[tkey]
        t["messages"].append({
            "email_id": e["id"],
            "direction": direction,
            "from_name": e.get("from_name", ""), "from_addr": e.get("from_addr", ""),
            "to_name": e.get("to_name", ""), "to_addr": e.get("to_addr", ""),
            "subject": e.get("subject", ""),
            "snippet": e.get("snippet", ""),
            "sent_at": e["sent_at"],
            "language": e.get("language", "en"),
            "message_id": e.get("message_id", ""),
            "in_reply_to": e.get("in_reply_to", ""),
            "references": e.get("references", ""),
        })
        if direction == "inbox": t["has_inbound"] = True
        else: t["has_outbound"] = True
        if e["sent_at"] > t["last_at"]:
            t["last_at"] = e["sent_at"]
            t["language"] = e.get("language", t["language"])
        # update other_party with most recent non-empty name
        if not t["other_party_name"] and other_name:
            t["other_party_name"] = other_name

        processed += 1
        # Heartbeat so the job stays "alive" during long rebuilds
        if processed % 5000 == 0:
            try:
                await _update_job(job_id, stage="rebuilding_threads",
                                  message=f"Indexed {processed} emails into {len(threads_map)} threads…")
            except Exception:
                pass

    # Finalize and store threads
    thread_docs = []
    for t in threads_map.values():
        t["messages"].sort(key=lambda m: m["sent_at"])
        t["message_count"] = len(t["messages"])
        t["last_snippet"] = t["messages"][-1]["snippet"]
        t["last_direction"] = t["messages"][-1]["direction"]
        thread_docs.append(t)
    if thread_docs:
        await db.threads.insert_many(thread_docs)

    company_docs = []
    for c in companies_map.values():
        contacts = [{"name": nm, "email": em} for em, nm in c["contacts_by_email"].items()]
        company_docs.append({
            "id": c["id"], "user_id": user["id"], "domain": c["domain"],
            "company": c["company"], "contacts": contacts,
            "email_count": c["email_count"], "last_seen": c["last_seen"],
        })
    if company_docs:
        await db.companies.insert_many(company_docs)

    await _update_job(job_id, stage="finalizing", progress=95, message="Finalizing…")

    # Compute user identity (display name) from sent emails (load from DB since sent list may be empty due to streaming inserts)
    user_display_name = ""
    sent_for_name = await db.emails.find(
        {"user_id": user["id"], "direction": "outbox", "from_addr": {"$regex": f"^{re.escape(user_yandex)}$", "$options": "i"}},
        {"_id": 0, "from_name": 1, "from_addr": 1},
    ).limit(200).to_list(200)
    for e in sent_for_name:
        nm = (e.get("from_name") or "").strip()
        if nm and len(nm) > len(user_display_name):
            user_display_name = nm
    # Update last_uids for incremental sync next time
    last_uids = user.get("last_uids") or {}
    if inbox_last_uid:
        last_uids["INBOX"] = max(int(inbox_last_uid), int(last_uids.get("INBOX") or 0))
    if sent_last_uid:
        last_uids[sent_folder] = max(int(sent_last_uid), int(last_uids.get(sent_folder) or 0))

    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {
            "last_synced_at": datetime.now(timezone.utc).isoformat(),
            "display_name": user_display_name or user_yandex.split("@")[0],
            "last_uids": last_uids,
        }},
    )

    # Refresh campaign stats (reply / sent / bounce detection)
    try:
        await _refresh_campaign_stats(user["id"])
    except Exception as ex:
        logger.warning(f"campaign stats refresh failed: {ex}")
    return {
        "inbox": len([e for e in inbox + sent if e.get("folder") == "INBOX"]),
        "outbox": len([e for e in inbox + sent if e.get("folder") != "INBOX"]),
        "new": len(new_docs),
        "companies": len(company_docs),
        "threads": len(thread_docs),
    }


@api_router.post("/mailbox/sync")
async def mailbox_sync(user=Depends(get_current_user)):
    """Create or attach to an active background sync job for this user."""
    if not user.get("yandex_password_enc"):
        raise HTTPException(status_code=400, detail="Yandex not connected. Sign in again.")

    # If an active job already exists, return it (idempotent) — unless it's stale
    active = await db.sync_jobs.find_one(
        {"user_id": user["id"], "state": {"$in": ["queued", "running"]}},
        {"_id": 0},
    )
    if active:
        try:
            last_update = datetime.fromisoformat(active.get("updated_at") or active.get("started_at"))
        except Exception:
            last_update = datetime.now(timezone.utc)
        if (datetime.now(timezone.utc) - last_update).total_seconds() < 300:
            return active
        # Stale job — mark as error and start a fresh one
        await _update_job(active["id"], state="error", error="Job stalled (no progress for 5 minutes)",
                          ended_at=datetime.now(timezone.utc).isoformat())

    job_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    job_doc = {
        "id": job_id,
        "user_id": user["id"],
        "state": "queued",
        "progress": 0,
        "stage": "queued",
        "message": "Queued…",
        "counts": {},
        "error": None,
        "started_at": now,
        "updated_at": now,
        "ended_at": None,
    }
    await db.sync_jobs.insert_one(job_doc)
    asyncio.create_task(_run_sync_job(user["id"], job_id))
    job_doc.pop("_id", None)
    return job_doc


@api_router.get("/mailbox/sync/status/{job_id}")
async def mailbox_sync_status(job_id: str, user=Depends(get_current_user)):
    job = await db.sync_jobs.find_one({"id": job_id, "user_id": user["id"]}, {"_id": 0})
    if not job:
        raise HTTPException(status_code=404, detail="Sync job not found")
    return job


@api_router.get("/mailbox/sync/active")
async def mailbox_sync_active(user=Depends(get_current_user)):
    """Returns the latest active sync job (if any) so the UI can resume after refresh."""
    job = await db.sync_jobs.find_one(
        {"user_id": user["id"], "state": {"$in": ["queued", "running", "cancelling"]}},
        {"_id": 0},
        sort=[("started_at", -1)],
    )
    return job or {}


@api_router.post("/mailbox/sync/cancel/{job_id}")
async def mailbox_sync_cancel(job_id: str, user=Depends(get_current_user)):
    """Force-cancel a running sync job. Marks state as 'cancelled' IMMEDIATELY so the
    UI exits polling without delay. The background worker will see the state change
    on its next chunk boundary and bail out (already-fetched emails stay in the DB)."""
    job = await db.sync_jobs.find_one({"id": job_id, "user_id": user["id"]}, {"_id": 0})
    if not job:
        raise HTTPException(status_code=404, detail="Sync job not found")
    if job.get("state") in ("done", "error", "cancelled"):
        return job  # already terminal
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.sync_jobs.update_one(
        {"id": job_id},
        {"$set": {
            "state": "cancelled",
            "stage": "cancelled",
            "message": "Cancelled by user · already-fetched emails saved",
            "ended_at": now_iso,
            "updated_at": now_iso,
        }},
    )
    updated = await db.sync_jobs.find_one({"id": job_id}, {"_id": 0})
    return updated


@api_router.post("/mailbox/sync/force-kill-all")
async def mailbox_sync_force_kill_all(user=Depends(get_current_user)):
    """Nuke ALL active sync jobs for this user. Use when a job is stuck and
    plain Cancel isn't working. Already-fetched emails stay in the DB."""
    now_iso = datetime.now(timezone.utc).isoformat()
    r = await db.sync_jobs.update_many(
        {"user_id": user["id"], "state": {"$in": ["queued", "running", "cancelling"]}},
        {"$set": {
            "state": "cancelled",
            "stage": "cancelled",
            "message": "Force-killed by user",
            "error": "Force-killed",
            "ended_at": now_iso,
            "updated_at": now_iso,
        }},
    )
    return {"killed": r.modified_count}


# ---------- Threads ----------
@api_router.get("/threads")
async def list_threads(direction: Optional[str] = None, q: Optional[str] = None, limit: int = 300, user=Depends(get_current_user)):
    query = {"user_id": user["id"]}
    if direction == "inbox":
        query["has_inbound"] = True
    elif direction == "outbox":
        query["has_outbound"] = True
    if q:
        query["$or"] = [
            {"subject": {"$regex": re.escape(q), "$options": "i"}},
            {"other_party_addr": {"$regex": re.escape(q), "$options": "i"}},
            {"other_party_name": {"$regex": re.escape(q), "$options": "i"}},
            {"last_snippet": {"$regex": re.escape(q), "$options": "i"}},
        ]
    cursor = db.threads.find(
        query,
        {"_id": 0, "messages.body": 0},
    ).sort("last_at", -1).limit(limit)
    rows = await cursor.to_list(limit)
    for r in rows:
        r["messages"] = r.get("messages", [])
    return rows

@api_router.get("/threads/{thread_id}")
async def get_thread(thread_id: str, user=Depends(get_current_user)):
    t = await db.threads.find_one({"id": thread_id, "user_id": user["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(status_code=404, detail="Thread not found")
    # Merge bodies from emails collection (bodies are NOT stored in threads to keep doc size small)
    email_ids = [m.get("email_id") for m in t.get("messages", []) if m.get("email_id")]
    bodies = {}
    if email_ids:
        cursor = db.emails.find(
            {"user_id": user["id"], "id": {"$in": email_ids}},
            {"_id": 0, "id": 1, "body": 1},
        )
        async for row in cursor:
            bodies[row["id"]] = row.get("body", "")
    for m in t.get("messages", []):
        m["body"] = bodies.get(m.get("email_id"), "")
    return t


# ---------- Email routes ----------
@api_router.get("/emails")
async def list_emails(direction: Optional[str] = None, q: Optional[str] = None, limit: int = 200, user=Depends(get_current_user)):
    query = {"user_id": user["id"]}
    if direction in ("inbox", "outbox"):
        query["direction"] = direction
    if q:
        query["$or"] = [
            {"subject": {"$regex": re.escape(q), "$options": "i"}},
            {"from_addr": {"$regex": re.escape(q), "$options": "i"}},
            {"to_addr": {"$regex": re.escape(q), "$options": "i"}},
            {"snippet": {"$regex": re.escape(q), "$options": "i"}},
        ]
    cursor = db.emails.find(query, {"_id": 0, "body": 0}).sort("sent_at", -1).limit(limit)
    return await cursor.to_list(limit)

@api_router.get("/emails/{email_id}")
async def get_email(email_id: str, user=Depends(get_current_user)):
    e = await db.emails.find_one({"id": email_id, "user_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(status_code=404, detail="Email not found")
    return e


# ---------- Style Analysis ----------
async def analyze_writing_style(user_id: str) -> dict:
    sent = await db.emails.find(
        {"user_id": user_id, "direction": "outbox"},
        {"_id": 0, "body": 1, "subject": 1, "language": 1}
    ).sort("sent_at", -1).limit(100).to_list(100)
    if not sent:
        return {"summary": "No sent emails available to learn from.", "samples": 0, "languages": []}
    # truncate each body to fit context window comfortably
    samples = "\n\n---\n\n".join([
        f"Subject: {e.get('subject','')}\n\n{(e.get('body','') or '')[:900]}"
        for e in sent
    ])
    languages = list({e.get("language", "en") for e in sent})
    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"style-{user_id}",
        system_message="You are an expert linguist and writing-style analyst. Analyze sent emails to extract a precise stylistic profile.",
    ).with_model("openai", "gpt-5.2")
    prompt = f"""Analyze the following user-sent emails and produce a concise writing-style profile in JSON with keys:
- tone (e.g. formal/casual/warm/direct)
- greeting_style (typical openings)
- signoff_style (typical closings)
- formality (1-5)
- avg_length (short/medium/long)
- vocabulary_traits (list)
- punctuation_quirks (list)
- common_phrases (list of 5)
- languages_used (list)
Return ONLY valid JSON, no markdown fences.

EMAILS ({len(sent)} samples):
{samples[:60000]}
"""
    profile = None
    try:
        resp = await chat.send_message(UserMessage(text=prompt))
        import json as _json
        text = (resp or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
        profile = _json.loads(text)
    except Exception as e:
        logger.error(f"style parse fail: {e}")
        profile = {"tone": "neutral", "error": str(e)}
    profile["samples"] = len(sent)
    profile["languages"] = languages
    await db.users.update_one({"id": user_id}, {"$set": {"style_profile": profile}})
    return profile

@api_router.post("/style/analyze")
async def analyze_style(user=Depends(get_current_user)):
    return await analyze_writing_style(user["id"])

@api_router.get("/style")
async def get_style(user=Depends(get_current_user)):
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0, "style_profile": 1})
    return u.get("style_profile") or {}


# ---------- Drafts ----------
async def _build_draft_context(user_id: str, thread: dict) -> dict:
    """Return FULL message bodies from related threads (same person + same domain)."""
    other_addr = (thread.get("other_party_addr") or "").lower()
    domain = other_addr.split("@")[-1] if "@" in other_addr else ""
    person_threads = []
    domain_threads = []
    if other_addr:
        cursor = db.threads.find(
            {"user_id": user_id, "other_party_addr": other_addr, "id": {"$ne": thread["id"]}},
            {"_id": 0},
        ).sort("last_at", -1).limit(10)
        person_threads = await cursor.to_list(10)
    if domain:
        cursor = db.threads.find(
            {
                "user_id": user_id,
                "id": {"$ne": thread["id"]},
                "$and": [
                    {"other_party_addr": {"$regex": f"@{re.escape(domain)}$"}},
                    {"other_party_addr": {"$ne": other_addr}},
                ],
            },
            {"_id": 0},
        ).sort("last_at", -1).limit(10)
        domain_threads = await cursor.to_list(10)
    return {"person_threads": person_threads, "domain_threads": domain_threads, "domain": domain}


async def _enrich_thread_with_bodies(user_id: str, thread: dict) -> dict:
    """Load full bodies (and lazily-extracted attachment text) from emails collection and attach them to thread.messages."""
    msgs = thread.get("messages") or []
    if not msgs:
        return thread
    ids = [m.get("email_id") for m in msgs if m.get("email_id")]
    if not ids:
        return thread
    rows_by_id = {}
    cursor = db.emails.find(
        {"user_id": user_id, "id": {"$in": ids}},
        {"_id": 0, "id": 1, "body": 1, "attachments": 1, "attachment_text": 1},
    )
    async for row in cursor:
        rows_by_id[row["id"]] = row
    for m in msgs:
        row = rows_by_id.get(m.get("email_id"), {})
        if "body" not in m:
            m["body"] = row.get("body", "")
        # Lazily extract attachment text if not yet cached
        if row.get("attachments") and row.get("attachment_text") is None:
            try:
                m["attachment_text"] = await _ensure_attachment_text(m["email_id"], user_id)
            except Exception as ex:
                logger.warning(f"attachment extract failed for {m.get('email_id')}: {ex}")
                m["attachment_text"] = ""
        else:
            m["attachment_text"] = row.get("attachment_text") or ""
    return thread


def _dump_thread_full(t: dict, user_yandex: str, max_msgs: int = 30, body_cap: int = 1800) -> str:
    """Dump a thread as a chronological transcript with full bodies + extracted attachment text."""
    msgs = sorted(t.get("messages", []), key=lambda m: m.get("sent_at", ""))[:max_msgs]
    lines = [f"[Thread] Subject: \"{t.get('subject','')}\"  With: {t.get('other_party_name') or ''} <{t.get('other_party_addr','')}>  ({len(msgs)} msgs)"]
    for m in msgs:
        is_user = (m.get("from_addr") or "").lower() == user_yandex or m.get("direction") == "outbox"
        who = "YOU (the user)" if is_user else f"{m.get('from_name') or m.get('from_addr') or 'OTHER'} <{m.get('from_addr','')}>"
        when = (m.get("sent_at") or "")[:19]
        lang = m.get("language", "")
        body = (m.get("body") or "")[:body_cap]
        block = f"\n--- [{when}] [{lang}] FROM {who} ---\n{body}"
        att_text = (m.get("attachment_text") or "").strip()
        if att_text:
            block += f"\n\n[Attachments — extracted text]\n{att_text[:body_cap]}"
        lines.append(block)
    return "\n".join(lines)


async def _generate_draft_text(user, thread: dict, instructions: Optional[str], current_body: Optional[str] = None) -> tuple:
    """Returns (body, language, reply_subject, target_message)."""
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    style = u.get("style_profile")
    if not style:
        style = await analyze_writing_style(user["id"])
    user_yandex = (u.get("yandex_email") or "").lower()
    user_name = u.get("display_name") or user_yandex.split("@")[0]

    messages = thread.get("messages", [])
    inbound = [m for m in messages if m.get("direction") == "inbox" or (m.get("from_addr") or "").lower() != user_yandex]
    target = inbound[-1] if inbound else (messages[-1] if messages else None)
    if not target:
        raise HTTPException(status_code=400, detail="Thread is empty")
    lang = target.get("language") or thread.get("language") or "en"

    # Current thread + cross-context: load bodies for all involved threads
    thread = await _enrich_thread_with_bodies(user["id"], thread)
    ctx = await _build_draft_context(user["id"], thread)
    enriched_person = []
    for t in ctx["person_threads"]:
        enriched_person.append(await _enrich_thread_with_bodies(user["id"], t))
    enriched_domain = []
    for t in ctx["domain_threads"]:
        enriched_domain.append(await _enrich_thread_with_bodies(user["id"], t))

    # Full current thread (chronological, full bodies)
    current_dump = _dump_thread_full(thread, user_yandex, max_msgs=30, body_cap=2500)

    person_blocks = "\n\n".join(_dump_thread_full(t, user_yandex, max_msgs=20, body_cap=1500) for t in enriched_person) or "(none)"
    domain_blocks = "\n\n".join(_dump_thread_full(t, user_yandex, max_msgs=15, body_cap=1200) for t in enriched_domain) or "(none)"

    import json as _json
    style_json = _json.dumps(style, ensure_ascii=False)[:3500]

    if current_body:
        action_block = f"""You previously drafted the reply below. Now REVISE it based on the user's feedback. Keep what works; change what the user asked. Do NOT drop facts that were already correctly referenced.

PREVIOUS DRAFT:
\"\"\"
{current_body[:6000]}
\"\"\"

USER FEEDBACK FOR REVISION:
{instructions or "Improve clarity, faithfulness, and alignment with the user's style."}"""
    else:
        action_block = f"""Write a NEW reply to the latest inbound message in the CURRENT THREAD.

ADDITIONAL INSTRUCTIONS FROM USER (optional — follow precisely):
{instructions or "(none)"}"""

    target_summary = f"From: {target.get('from_name','')} <{target.get('from_addr','')}>\nSubject: {target.get('subject','')}\nDate: {(target.get('sent_at') or '')[:19]}\n\n{(target.get('body') or '')[:4000]}"

    prompt = f"""=== YOUR IDENTITY (CRITICAL — DO NOT GET CONFUSED) ===
You are writing AS: **{user_name}** <{user_yandex}>.
You are NOT any sender of any email shown below. If an inbound email is FROM someone named "Nikita", that is the OTHER person — YOU are still {user_name}.
NEVER sign the email with a name other than {user_name}. NEVER refer to yourself as anyone else.

=== USER'S WRITING STYLE PROFILE (JSON, learned from {style.get('samples', '?')} sent emails) ===
{style_json}

=== CURRENT THREAD (the conversation you must reply to — oldest first) ===
{current_dump}

=== LATEST INBOUND MESSAGE (this is what you are replying to) ===
{target_summary}

=== OTHER PAST CONVERSATIONS WITH THIS SAME PERSON ({thread.get('other_party_addr','')}) ===
Use these for context only. Reference them only if the user's instruction asks for it or if they are clearly relevant.
{person_blocks}

=== OTHER CONVERSATIONS WITH THE SAME COMPANY (@{ctx['domain']}) ===
Use these to understand the broader business relationship. Reference only when clearly relevant.
{domain_blocks}

=== ANTI-HALLUCINATION RULES (NON-NEGOTIABLE) ===
1. Use ONLY facts that appear in the emails above. Do NOT invent figures, dates, names, prices, deadlines, or commitments that are not present in the provided content.
2. If the user's instruction asks you to "include details from the previous email" or similar, locate those details in the threads above and quote/restate them accurately. If you cannot find them, write the reply WITHOUT inventing — and add a single bracketed note at the end like "[I could not find the specific detail you referenced — please verify.]"
3. Reply in the SAME language as the latest inbound message (detected: {lang}).
4. Write in {user_name}'s voice using the style profile.
5. Output ONLY the email body in plain text. No subject line. No "Dear ..." preamble unless that matches the user's usual greeting style. No markdown. No "[your name]" placeholders — use {user_name} if a signature is needed.
6. Be specific and concrete. Avoid generic filler ("I hope this finds you well") unless the style profile shows the user uses it.

=== TASK ===
{action_block}

Now produce the email body."""

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"draft-{thread['id']}-{uuid.uuid4()}",
        system_message=(
            f"You are an expert email-drafting assistant writing emails on behalf of {user_name} <{user_yandex}>. "
            f"Your replies must be factually grounded in the email history provided — NEVER invent facts. "
            f"Always reply in the language of the most recent inbound email. "
            f"Match {user_name}'s personal writing style precisely. "
            f"Output ONLY the email reply body in plain text. No subject. No markdown. No quoted original. No preamble. "
            f"You are NOT any sender of any email shown — you are always {user_name}."
        ),
    ).with_model("openai", "gpt-5.2")

    body = ""
    try:
        body = await chat.send_message(UserMessage(text=prompt))
    except Exception as ex:
        raise HTTPException(status_code=500, detail=f"LLM failed: {ex}")

    reply_subject = target.get("subject") or thread.get("subject") or ""
    if reply_subject and not re.match(r"^re:\s*", reply_subject, re.IGNORECASE):
        reply_subject = "Re: " + reply_subject

    return (body or "").strip(), lang, reply_subject, target


@api_router.post("/drafts/generate")
async def generate_draft(data: GenerateDraftIn, user=Depends(get_current_user)):
    thread = None
    if data.thread_id:
        thread = await db.threads.find_one({"id": data.thread_id, "user_id": user["id"]}, {"_id": 0})
    elif data.email_id:
        # legacy: find thread containing this email
        thread = await db.threads.find_one(
            {"user_id": user["id"], "messages.email_id": data.email_id},
            {"_id": 0},
        )
    if not thread:
        raise HTTPException(status_code=404, detail="Thread or email not found")

    body, lang, reply_subject, target = await _generate_draft_text(user, thread, data.instructions, None)

    draft_id = str(uuid.uuid4())
    draft = {
        "id": draft_id,
        "user_id": user["id"],
        "thread_id": thread["id"],
        "email_id": target.get("email_id", ""),
        "in_reply_to_message_id": target.get("message_id", ""),
        "references": (target.get("references") or "") + (" " + target.get("message_id", "") if target.get("message_id") else ""),
        "to_addr": thread.get("other_party_addr", ""),
        "to_name": thread.get("other_party_name", ""),
        "subject": reply_subject,
        "body": body,
        "language": lang,
        "saved_to_yandex": False,
        "original_subject": target.get("subject", ""),
        "original_snippet": target.get("snippet", ""),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.drafts.insert_one(draft)
    draft.pop("_id", None)
    return draft


@api_router.post("/drafts/{draft_id}/regenerate")
async def regenerate_draft(draft_id: str, data: RegenerateDraftIn, user=Depends(get_current_user)):
    d = await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Not found")
    thread = await db.threads.find_one({"id": d.get("thread_id"), "user_id": user["id"]}, {"_id": 0})
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    body, lang, reply_subject, target = await _generate_draft_text(
        user, thread, data.instructions, data.current_body or d.get("body")
    )
    await db.drafts.update_one(
        {"id": draft_id, "user_id": user["id"]},
        {"$set": {
            "body": body,
            "language": lang,
            "saved_to_yandex": False,
            "regenerated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})


@api_router.get("/drafts")
async def list_drafts(user=Depends(get_current_user)):
    return await db.drafts.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(500)

@api_router.get("/drafts/{draft_id}")
async def get_draft(draft_id: str, user=Depends(get_current_user)):
    d = await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Not found")
    return d

@api_router.put("/drafts/{draft_id}")
async def update_draft(draft_id: str, data: DraftUpdateIn, user=Depends(get_current_user)):
    update = {k: v for k, v in data.model_dump(exclude_none=True).items()}
    if not update:
        return {"ok": True}
    await db.drafts.update_one({"id": draft_id, "user_id": user["id"]}, {"$set": update})
    d = await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})
    return d

@api_router.delete("/drafts/{draft_id}")
async def delete_draft(draft_id: str, user=Depends(get_current_user)):
    await db.drafts.delete_one({"id": draft_id, "user_id": user["id"]})
    return {"ok": True}

@api_router.delete("/drafts")
async def clear_all_drafts(user=Depends(get_current_user)):
    """Delete ALL standalone drafts (does NOT touch campaign drafts)."""
    result = await db.drafts.delete_many({"user_id": user["id"], "campaign_id": {"$exists": False}})
    return {"ok": True, "deleted": result.deleted_count}

@api_router.post("/drafts/{draft_id}/save-to-yandex")
async def save_draft(draft_id: str, user=Depends(get_current_user)):
    d = await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Not found")
    if not user.get("yandex_password_enc"):
        raise HTTPException(status_code=400, detail="Yandex not connected. Sign in again.")
    password = fernet.decrypt(user["yandex_password_enc"].encode()).decode()

    def _save():
        imap = _connect_imap(user["yandex_email"], password)
        ok, err = False, "unknown"
        try:
            ok, err = save_draft_to_yandex(
                imap,
                from_addr=user["yandex_email"], from_name=user.get("display_name") or "",
                to_addr=d["to_addr"], to_name=d.get("to_name", ""),
                subject=d["subject"], body=d["body"],
                in_reply_to=d.get("in_reply_to_message_id", ""),
                references=d.get("references", ""),
            )
        finally:
            try: imap.logout()
            except Exception: pass
        return ok, err

    ok, err = await asyncio.get_event_loop().run_in_executor(None, _save)
    if not ok:
        raise HTTPException(status_code=500, detail=f"Could not save draft to Yandex: {err}")
    await db.drafts.update_one({"id": draft_id, "user_id": user["id"]}, {"$set": {"saved_to_yandex": True, "saved_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True}


# ---------- Companies ----------
@api_router.get("/companies")
async def list_companies(user=Depends(get_current_user)):
    return await db.companies.find({"user_id": user["id"]}, {"_id": 0}).sort("email_count", -1).to_list(2000)

@api_router.get("/companies/export.csv")
async def export_companies_csv(token: str, user_id: Optional[str] = None):
    # accept token via query for direct browser download
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        uid = payload["sub"]
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    companies = await db.companies.find({"user_id": uid}, {"_id": 0}).sort("email_count", -1).to_list(5000)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Company", "Domain", "Email Count", "Last Seen", "Contacts"])
    for c in companies:
        contacts_str = "; ".join([f"{x.get('name','')} <{x.get('email','')}>" for x in c.get("contacts", [])])
        writer.writerow([c.get("company",""), c.get("domain",""), c.get("email_count",0), c.get("last_seen",""), contacts_str])
    buf.seek(0)
    # Prepend UTF-8 BOM so Excel/Yandex Disk auto-detect encoding correctly
    csv_bytes = b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=companies.csv"},
    )


# ---------- Stats ----------
@api_router.get("/stats")
async def stats(user=Depends(get_current_user)):
    uid = user["id"]
    total_emails = await db.emails.count_documents({"user_id": uid})
    inbox = await db.emails.count_documents({"user_id": uid, "direction": "inbox"})
    outbox = await db.emails.count_documents({"user_id": uid, "direction": "outbox"})
    threads = await db.threads.count_documents({"user_id": uid})
    drafts = await db.drafts.count_documents({"user_id": uid})
    companies = await db.companies.count_documents({"user_id": uid})
    # language distribution
    pipeline = [
        {"$match": {"user_id": uid}},
        {"$group": {"_id": "$language", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    langs = []
    async for row in db.emails.aggregate(pipeline):
        langs.append({"language": row["_id"] or "unknown", "count": row["count"]})
    u = await db.users.find_one({"id": uid}, {"_id": 0, "last_synced_at": 1})
    campaigns_count = await db.campaigns.count_documents({"user_id": uid})
    return {
        "total_emails": total_emails,
        "inbox": inbox,
        "outbox": outbox,
        "threads": threads,
        "drafts": drafts,
        "companies": companies,
        "campaigns": campaigns_count,
        "languages": langs,
        "last_synced_at": u.get("last_synced_at") if u else None,
    }


@api_router.get("/personal-contacts")
async def personal_contacts(user=Depends(get_current_user)):
    """Aggregate personal-domain contacts (gmail, yahoo, etc.) from synced emails."""
    personal_domains = {"gmail.com", "yandex.com", "yandex.ru", "yahoo.com", "hotmail.com",
                        "outlook.com", "icloud.com", "mail.ru", "proton.me", "protonmail.com",
                        "aol.com", "live.com", "msn.com"}
    user_yandex = (user.get("yandex_email") or "").lower()
    pipeline = [
        {"$match": {"user_id": user["id"]}},
        {"$project": {
            "_id": 0,
            "other_addr": {"$cond": [{"$eq": ["$direction", "inbox"]}, "$from_addr", "$to_addr"]},
            "other_name": {"$cond": [{"$eq": ["$direction", "inbox"]}, "$from_name", "$to_name"]},
            "sent_at": 1,
        }},
        {"$match": {"other_addr": {"$ne": ""}}},
        {"$sort": {"sent_at": -1}},
    ]
    seen = {}  # email -> {name, last_seen, count, domain}
    async for row in db.emails.aggregate(pipeline):
        addr = (row.get("other_addr") or "").lower()
        if not addr or "@" not in addr or addr == user_yandex:
            continue
        domain = addr.split("@", 1)[1]
        if domain not in personal_domains:
            continue
        cur = seen.get(addr)
        nm = (row.get("other_name") or "").strip()
        if not cur:
            seen[addr] = {"email": addr, "name": nm, "domain": domain, "count": 1, "last_seen": row.get("sent_at", "")}
        else:
            cur["count"] += 1
            if nm and len(nm) > len(cur["name"]):
                cur["name"] = nm
    contacts = sorted(seen.values(), key=lambda x: -x["count"])
    # Group by domain for the UI
    by_domain = {}
    for c in contacts:
        by_domain.setdefault(c["domain"], []).append(c)
    groups = [{"domain": d, "contacts": cs, "count": len(cs)} for d, cs in by_domain.items()]
    groups.sort(key=lambda g: -g["count"])
    return {"groups": groups, "total": len(contacts)}


# ---------- Audiences ----------
@api_router.get("/audiences")
async def list_audiences(user=Depends(get_current_user)):
    return await db.audiences.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)

@api_router.post("/audiences")
async def create_audience(data: AudienceCreateIn, user=Depends(get_current_user)):
    aud = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "name": data.name,
        "contacts": [c.model_dump() for c in data.contacts],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.audiences.insert_one(aud)
    aud.pop("_id", None)
    return aud

@api_router.delete("/audiences/{audience_id}")
async def delete_audience(audience_id: str, user=Depends(get_current_user)):
    await db.audiences.delete_one({"id": audience_id, "user_id": user["id"]})
    return {"ok": True}

@api_router.post("/audiences/import-csv")
async def import_csv(file_b64: str = "", csv_text: str = "", audience_name: str = "Imported", user=Depends(get_current_user)):
    """Import contacts from CSV text. Columns: email,name,company,domain. Email is required."""
    import base64
    raw = csv_text
    if not raw and file_b64:
        try:
            raw = base64.b64decode(file_b64).decode("utf-8", errors="replace")
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid base64 file")
    if not raw:
        raise HTTPException(status_code=400, detail="Provide csv_text or file_b64")
    reader = csv.DictReader(io.StringIO(raw))
    contacts = []
    for row in reader:
        # Case-insensitive column lookup
        row_lc = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        email = row_lc.get("email") or row_lc.get("e-mail") or ""
        if not email or "@" not in email:
            continue
        name = row_lc.get("name") or row_lc.get("first_name") or ""
        company = row_lc.get("company") or ""
        domain = email.split("@", 1)[1].lower()
        if not company:
            company = domain.split(".")[0].title()
        contacts.append({"email": email.lower(), "name": name, "company": company, "domain": domain})
    if not contacts:
        raise HTTPException(status_code=400, detail="No valid rows (need an 'email' column)")
    aud = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "name": audience_name,
        "contacts": contacts,
        "imported": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.audiences.insert_one(aud)
    aud.pop("_id", None)
    return {"audience": aud, "count": len(contacts)}


# ---------- Campaign helpers ----------
async def _last_contact_dates(user_id: str, emails: list) -> dict:
    """Return {email: latest_outbound_iso} for given list of contact emails."""
    if not emails:
        return {}
    pipeline = [
        {"$match": {"user_id": user_id, "direction": "outbox", "to_addr": {"$in": list(emails)}}},
        {"$group": {"_id": "$to_addr", "last": {"$max": "$sent_at"}}},
    ]
    out = {}
    async for row in db.emails.aggregate(pipeline):
        out[row["_id"]] = row["last"]
    return out


def _personalize(text: str, contact: dict) -> str:
    email = contact.get("email", "")
    name = contact.get("name", "") or email.split("@")[0]
    first = name.split(" ")[0] if name else email.split("@")[0]
    company = contact.get("company", "") or contact.get("domain", "").split(".")[0].title()
    return (text or "") \
        .replace("{{first_name}}", first) \
        .replace("{{name}}", name) \
        .replace("{{company}}", company) \
        .replace("{{email}}", email)


async def _generate_campaign_draft_body(user, contact: dict, campaign: dict) -> tuple:
    """Generate one campaign draft body for one contact. Returns (subject, body, language)."""
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    style = u.get("style_profile") if campaign.get("use_user_style", True) else None
    user_yandex = (u.get("yandex_email") or "").lower()
    user_name = u.get("display_name") or user_yandex.split("@")[0]

    # Determine language: auto = use latest thread language with this contact; default en
    contact_email = contact["email"].lower()
    lang_mode = campaign.get("language_mode", "auto")
    if lang_mode == "en":
        lang = "en"
    elif lang_mode == "ru":
        lang = "ru"
    else:
        t = await db.threads.find_one(
            {"user_id": user["id"], "other_party_addr": contact_email},
            {"_id": 0, "language": 1},
            sort=[("last_at", -1)],
        )
        lang = (t or {}).get("language") or "en"

    # Pull recent threads with this contact + same-domain context for facts
    domain = contact.get("domain") or (contact_email.split("@")[1] if "@" in contact_email else "")
    person_threads = await db.threads.find(
        {"user_id": user["id"], "other_party_addr": contact_email},
        {"_id": 0},
    ).sort("last_at", -1).limit(5).to_list(5)
    person_threads = [await _enrich_thread_with_bodies(user["id"], t) for t in person_threads]
    domain_threads = []
    if domain:
        domain_threads = await db.threads.find(
            {
                "user_id": user["id"],
                "$and": [
                    {"other_party_addr": {"$regex": f"@{re.escape(domain)}$"}},
                    {"other_party_addr": {"$ne": contact_email}},
                ],
            },
            {"_id": 0},
        ).sort("last_at", -1).limit(5).to_list(5)
        domain_threads = [await _enrich_thread_with_bodies(user["id"], t) for t in domain_threads]

    person_dump = "\n\n".join(_dump_thread_full(t, user_yandex, max_msgs=10, body_cap=900) for t in person_threads) or "(no prior history with this contact)"
    domain_dump = "\n\n".join(_dump_thread_full(t, user_yandex, max_msgs=6, body_cap=700) for t in domain_threads) or "(no other contacts at this company yet)"

    import json as _json
    style_json = _json.dumps(style or {}, ensure_ascii=False)[:3000] if style else "(no style profile yet — use a professional yet warm tone)"

    personalized_subject = _personalize(campaign["subject"], contact)
    # For personal-domain contacts, don't bake a fake "company" into placeholders — fall back to first name
    is_personal = (contact.get("company", "") or "").lower().startswith("personal") or not (contact.get("company") or "").strip()
    contact_for_personalize = dict(contact)
    if is_personal:
        # Empty out company so {{company}} doesn't render as "Personal (gmail.com)" inside the body
        contact_for_personalize["company"] = ""
    personalized_brief = _personalize(campaign["brief"], contact_for_personalize)

    prompt = f"""=== YOUR IDENTITY ===
You are writing AS: **{user_name}** <{user_yandex}>. Never sign with another name.

=== RECIPIENT ===
Name: {contact.get('name','') or '(unknown)'}
Email: {contact_email}
{"Company: " + contact.get('company','') if not is_personal else "Type: personal contact (no business affiliation)"}

=== USER WRITING STYLE PROFILE ===
{style_json}

=== RECENT CONVERSATIONS WITH THIS RECIPIENT ===
{person_dump}

{"=== OTHER CONTACTS AT " + domain + " ===" if not is_personal else ""}
{domain_dump if not is_personal else ""}

=== CAMPAIGN BRIEF (these are INSTRUCTIONS for what the email should accomplish — they are NOT the email itself) ===
{personalized_brief}

=== STRICT OUTPUT RULES — READ CAREFULLY ===
1. The brief above is a SET OF INSTRUCTIONS, not text to copy. Translate the instructions into a natural-sounding email — do NOT paste the brief verbatim, do NOT echo instruction words like "quirky", "warm", "formal", "direct", "tone", "CTA", "pitch", "mention", etc.
2. Do NOT write the recipient's email address anywhere in the body. Do NOT write the literal company string in the body unless the brief explicitly tells you to use the company name.
3. Do NOT label or include section headers like "Subject:", "Body:", "Tone:", "[Your name]", "[Signature]". Output ONLY the email body content.
4. Do NOT mention any metadata about the campaign (tone, language, audience type, "personal contact", "gmail.com" etc.).
5. Write in {lang}. Match {user_name}'s writing style above (greeting style, sign-off, length, formality, punctuation).
6. Use ONLY facts from the brief and the conversations above. Do NOT invent prices, deadlines, numbers, or commitments not present in the brief.
7. Open with a natural greeting (e.g. "Hi {contact.get('name','').split(' ')[0] or 'there'},"). Close with {user_name}'s typical sign-off from the style profile.
8. If the brief contains placeholder text (curly braces) that wasn't substituted, IGNORE that placeholder — do not include the braces in the output.
9. Output ONLY plain text. No markdown, no preamble, no quoted text, no signature placeholders.

Now write a natural, well-crafted email that achieves the goals in the brief, written in {user_name}'s voice."""

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"campaign-{campaign['id']}-{contact_email}-{uuid.uuid4()}",
        system_message=(
            f"You are an expert email-marketing copywriter writing on behalf of {user_name} <{user_yandex}>. "
            f"You write ONE personalized email per recipient. "
            f"You write natural human emails — you NEVER echo instruction words, metadata, tones, labels, the recipient's email address, or section headers into the email body. "
            f"The brief is INSTRUCTIONS, not text to paste. "
            f"You are factually grounded — never invent details. "
            f"Match the user's writing style and reply in the specified language. "
            f"Output ONLY the email body in plain text."
        ),
    ).with_model("openai", "gpt-5.2")

    try:
        body = await chat.send_message(UserMessage(text=prompt))
    except Exception as ex:
        raise HTTPException(status_code=500, detail=f"LLM failed for {contact_email}: {ex}")

    return personalized_subject, (body or "").strip(), lang


# ---------- Campaigns ----------
@api_router.post("/campaigns/preflight")
async def campaigns_preflight(data: CampaignCreateIn, user=Depends(get_current_user)):
    """Check contacts: how many are 'recently contacted' (within exclude_recent_days)."""
    emails = [c.email.lower() for c in data.contacts]
    if not emails:
        return {"total": 0, "recently_contacted": [], "ok_to_send": [], "daily_limit_warning": False}
    last = await _last_contact_dates(user["id"], emails)
    cutoff = datetime.now(timezone.utc) - timedelta(days=int(data.exclude_recent_days or 0))
    recent = []
    ok = []
    for c in data.contacts:
        em = c.email.lower()
        last_iso = last.get(em)
        if last_iso:
            try:
                dt = datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
                if dt > cutoff:
                    recent.append({"email": em, "last_contacted": last_iso})
                    continue
            except Exception:
                pass
        ok.append(em)
    return {
        "total": len(emails),
        "recently_contacted": recent,
        "ok_to_send": ok,
        "daily_limit_warning": len(ok) > 150,
        "daily_limit_count": len(ok),
    }


@api_router.post("/campaigns")
async def create_campaign(data: CampaignCreateIn, user=Depends(get_current_user)):
    """Create campaign + generate one draft per contact (after applying recency filter)."""
    if not data.contacts:
        raise HTTPException(status_code=400, detail="Pick at least one contact")

    # Apply recency filter (skip recently contacted)
    emails = [c.email.lower() for c in data.contacts]
    last_map = await _last_contact_dates(user["id"], emails)
    cutoff = datetime.now(timezone.utc) - timedelta(days=int(data.exclude_recent_days or 0))
    filtered = []
    skipped = []
    for c in data.contacts:
        em = c.email.lower()
        last_iso = last_map.get(em)
        if last_iso and data.exclude_recent_days > 0:
            try:
                dt = datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
                if dt > cutoff:
                    skipped.append(em)
                    continue
            except Exception:
                pass
        filtered.append(c)

    if not filtered:
        raise HTTPException(status_code=400, detail=f"All {len(data.contacts)} contacts were emailed in the last {data.exclude_recent_days} days. Adjust the recency filter.")

    campaign_id = str(uuid.uuid4())
    campaign_doc = {
        "id": campaign_id,
        "user_id": user["id"],
        "name": data.name,
        "subject": data.subject,
        "brief": data.brief,
        "tone": data.tone or "warm",
        "language_mode": data.language_mode or "auto",
        "use_user_style": data.use_user_style,
        "exclude_recent_days": data.exclude_recent_days,
        "contacts_skipped": skipped,
        "drafts": [],
        "stats": {"total": 0, "pushed_to_yandex": 0, "sent": 0, "replied": 0, "bounced": 0},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    # Generate drafts (sequential to avoid Yandex/LLM bursts; small N expected per campaign)
    drafts = []
    for c in filtered:
        contact = c.model_dump()
        try:
            subject, body, lang = await _generate_campaign_draft_body(user, contact, campaign_doc)
        except HTTPException as he:
            logger.warning(f"campaign draft failed for {contact['email']}: {he.detail}")
            continue
        draft_id = str(uuid.uuid4())
        draft = {
            "id": draft_id,
            "user_id": user["id"],
            "campaign_id": campaign_id,
            "to_addr": contact["email"].lower(),
            "to_name": contact.get("name", ""),
            "company": contact.get("company", ""),
            "domain": contact.get("domain", ""),
            "subject": subject,
            "body": body,
            "language": lang,
            "saved_to_yandex": False,
            "yandex_message_id": "",
            "status": "pending",
            "sent_at": None,
            "replied_at": None,
            "bounced_at": None,
            "original_subject": "",
            "original_snippet": "",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.drafts.insert_one(draft)
        drafts.append({k: v for k, v in draft.items() if k != "_id"})

    campaign_doc["drafts"] = [d["id"] for d in drafts]
    campaign_doc["stats"]["total"] = len(drafts)
    await db.campaigns.insert_one(campaign_doc)

    # Save audience if requested
    if data.save_audience_as:
        await db.audiences.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": user["id"],
            "name": data.save_audience_as,
            "contacts": [c.model_dump() for c in data.contacts],
            "created_at": datetime.now(timezone.utc).isoformat(),
        })

    campaign_doc.pop("_id", None)
    return {"campaign": campaign_doc, "drafts": drafts, "skipped": skipped}


@api_router.get("/campaigns")
async def list_campaigns(user=Depends(get_current_user)):
    return await db.campaigns.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)


@api_router.get("/campaigns/{campaign_id}")
async def get_campaign(campaign_id: str, user=Depends(get_current_user)):
    c = await db.campaigns.find_one({"id": campaign_id, "user_id": user["id"]}, {"_id": 0})
    if not c:
        raise HTTPException(status_code=404, detail="Not found")
    drafts = await db.drafts.find({"campaign_id": campaign_id, "user_id": user["id"]}, {"_id": 0}).to_list(1000)
    return {"campaign": c, "drafts": drafts}


@api_router.put("/campaigns/{campaign_id}/drafts/{draft_id}")
async def edit_campaign_draft(campaign_id: str, draft_id: str, data: CampaignDraftEditIn, user=Depends(get_current_user)):
    update = {k: v for k, v in data.model_dump(exclude_none=True).items()}
    if update:
        await db.drafts.update_one(
            {"id": draft_id, "user_id": user["id"], "campaign_id": campaign_id},
            {"$set": update},
        )
    return await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})


@api_router.post("/campaigns/{campaign_id}/drafts/{draft_id}/regenerate")
async def regenerate_campaign_draft(campaign_id: str, draft_id: str, data: CampaignRegenerateIn, user=Depends(get_current_user)):
    c = await db.campaigns.find_one({"id": campaign_id, "user_id": user["id"]}, {"_id": 0})
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    d = await db.drafts.find_one({"id": draft_id, "user_id": user["id"], "campaign_id": campaign_id}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Draft not found")
    contact = {"email": d["to_addr"], "name": d.get("to_name", ""), "company": d.get("company", ""), "domain": d.get("domain", "")}
    # Apply per-draft instruction override on top of campaign brief
    if data.instructions:
        c = {**c, "brief": (c.get("brief", "") + "\n\nADDITIONAL INSTRUCTION FROM USER: " + data.instructions)}
    subject, body, lang = await _generate_campaign_draft_body(user, contact, c)
    await db.drafts.update_one(
        {"id": draft_id, "user_id": user["id"]},
        {"$set": {"subject": subject, "body": body, "language": lang, "status": "edited"}},
    )
    return await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})


@api_router.delete("/campaigns/{campaign_id}/drafts/{draft_id}")
async def delete_campaign_draft(campaign_id: str, draft_id: str, user=Depends(get_current_user)):
    await db.drafts.delete_one({"id": draft_id, "user_id": user["id"], "campaign_id": campaign_id})
    await db.campaigns.update_one(
        {"id": campaign_id, "user_id": user["id"]},
        {"$pull": {"drafts": draft_id}, "$inc": {"stats.total": -1}},
    )
    return {"ok": True}


@api_router.post("/campaigns/{campaign_id}/push-all")
async def push_campaign_to_yandex(campaign_id: str, user=Depends(get_current_user)):
    c = await db.campaigns.find_one({"id": campaign_id, "user_id": user["id"]}, {"_id": 0})
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if not user.get("yandex_password_enc"):
        raise HTTPException(status_code=400, detail="Yandex not connected. Sign in again.")
    drafts = await db.drafts.find(
        {"campaign_id": campaign_id, "user_id": user["id"], "saved_to_yandex": {"$ne": True}},
        {"_id": 0},
    ).to_list(1000)
    if not drafts:
        return {"pushed": 0, "failed": 0}

    password = fernet.decrypt(user["yandex_password_enc"].encode()).decode()
    pushed, failed, errors = 0, 0, []

    def _push_all():
        nonlocal pushed, failed
        imap = _connect_imap(user["yandex_email"], password)
        try:
            for d in drafts:
                ok, err = save_draft_to_yandex(
                    imap,
                    from_addr=user["yandex_email"], from_name=user.get("display_name") or "",
                    to_addr=d["to_addr"], to_name=d.get("to_name", ""),
                    subject=d["subject"], body=d["body"],
                )
                if ok:
                    pushed += 1
                else:
                    failed += 1
                    errors.append({"to": d["to_addr"], "error": err})
        finally:
            try: imap.logout()
            except Exception: pass

    await asyncio.get_event_loop().run_in_executor(None, _push_all)

    # Mark pushed drafts
    if pushed:
        await db.drafts.update_many(
            {"campaign_id": campaign_id, "user_id": user["id"], "saved_to_yandex": {"$ne": True}},
            {"$set": {"saved_to_yandex": True, "status": "pushed", "saved_at": datetime.now(timezone.utc).isoformat()}},
        )
        await db.campaigns.update_one(
            {"id": campaign_id, "user_id": user["id"]},
            {"$inc": {"stats.pushed_to_yandex": pushed}},
        )
    return {"pushed": pushed, "failed": failed, "errors": errors[:10]}


async def _refresh_campaign_stats(user_id: str, campaign_id: Optional[str] = None):
    """Detect sent / replied / bounced based on synced data."""
    query = {"user_id": user_id}
    if campaign_id:
        query["id"] = campaign_id
    campaigns = await db.campaigns.find(query, {"_id": 0}).to_list(500)
    for c in campaigns:
        drafts = await db.drafts.find({"campaign_id": c["id"], "user_id": user_id}, {"_id": 0}).to_list(1000)
        stats = {"total": len(drafts), "pushed_to_yandex": 0, "sent": 0, "replied": 0, "bounced": 0}
        for d in drafts:
            if d.get("saved_to_yandex"):
                stats["pushed_to_yandex"] += 1
            to_addr = (d.get("to_addr") or "").lower()
            campaign_dt = c.get("created_at", "")
            # SENT: outbound email to this contact after campaign created
            sent_msg = await db.emails.find_one(
                {"user_id": user_id, "direction": "outbox", "to_addr": to_addr, "sent_at": {"$gt": campaign_dt}},
                {"_id": 0, "sent_at": 1, "subject": 1},
                sort=[("sent_at", 1)],
            )
            # REPLIED: inbound from this contact after campaign created
            reply_msg = await db.emails.find_one(
                {"user_id": user_id, "direction": "inbox", "from_addr": to_addr, "sent_at": {"$gt": campaign_dt}},
                {"_id": 0, "sent_at": 1},
                sort=[("sent_at", 1)],
            )
            # BOUNCED: any inbound from mailer-daemon mentioning this address after campaign
            bounce_msg = await db.emails.find_one(
                {
                    "user_id": user_id,
                    "direction": "inbox",
                    "sent_at": {"$gt": campaign_dt},
                    "$and": [
                        {"$or": [
                            {"from_addr": {"$regex": "mailer-daemon|postmaster", "$options": "i"}},
                            {"subject": {"$regex": "delivery (status|failure)|undeliverable|returned mail|mail delivery failed", "$options": "i"}},
                        ]},
                        {"$or": [
                            {"body": {"$regex": re.escape(to_addr), "$options": "i"}},
                            {"snippet": {"$regex": re.escape(to_addr), "$options": "i"}},
                        ]},
                    ],
                },
                {"_id": 0, "sent_at": 1},
            )
            status = d.get("status", "pending")
            updates = {}
            if bounce_msg:
                stats["bounced"] += 1
                updates["status"] = "bounced"
                updates["bounced_at"] = bounce_msg["sent_at"]
            elif reply_msg:
                stats["replied"] += 1
                updates["status"] = "replied"
                updates["replied_at"] = reply_msg["sent_at"]
                if sent_msg:
                    updates["sent_at"] = sent_msg["sent_at"]
            elif sent_msg:
                stats["sent"] += 1
                if status != "sent":
                    updates["status"] = "sent"
                    updates["sent_at"] = sent_msg["sent_at"]
            if updates:
                await db.drafts.update_one({"id": d["id"], "user_id": user_id}, {"$set": updates})
        await db.campaigns.update_one(
            {"id": c["id"], "user_id": user_id},
            {"$set": {"stats": stats, "stats_refreshed_at": datetime.now(timezone.utc).isoformat()}},
        )


@api_router.post("/campaigns/{campaign_id}/refresh-stats")
async def refresh_campaign_stats(campaign_id: str, user=Depends(get_current_user)):
    await _refresh_campaign_stats(user["id"], campaign_id)
    c = await db.campaigns.find_one({"id": campaign_id, "user_id": user["id"]}, {"_id": 0})
    return c


@api_router.delete("/campaigns/{campaign_id}")
async def delete_campaign(campaign_id: str, user=Depends(get_current_user)):
    await db.drafts.delete_many({"campaign_id": campaign_id, "user_id": user["id"]})
    await db.campaigns.delete_one({"id": campaign_id, "user_id": user["id"]})
    return {"ok": True}


app.include_router(api_router)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()


@app.on_event("startup")
async def create_indexes():
    try:
        await db.emails.create_index([("user_id", 1), ("sent_at", -1)])
        await db.emails.create_index([("user_id", 1), ("direction", 1), ("sent_at", -1)])
        await db.emails.create_index([("user_id", 1), ("to_addr", 1)])
        await db.emails.create_index([("user_id", 1), ("from_addr", 1)])
        await db.emails.create_index([("user_id", 1), ("message_id", 1)])
        await db.threads.create_index([("user_id", 1), ("last_at", -1)])
        await db.threads.create_index([("user_id", 1), ("other_party_addr", 1)])
        await db.threads.create_index([("user_id", 1), ("id", 1)])
        await db.drafts.create_index([("user_id", 1), ("created_at", -1)])
        await db.drafts.create_index([("user_id", 1), ("campaign_id", 1)])
        await db.drafts.create_index([("user_id", 1), ("id", 1)])
        await db.campaigns.create_index([("user_id", 1), ("created_at", -1)])
        await db.companies.create_index([("user_id", 1), ("email_count", -1)])
        await db.sync_jobs.create_index([("user_id", 1), ("started_at", -1)])
        await db.sync_jobs.create_index([("id", 1)], unique=True)
        # Reset orphaned sync jobs from any previous backend restart
        await db.sync_jobs.update_many(
            {"state": {"$in": ["queued", "running"]}},
            {"$set": {
                "state": "error",
                "error": "Backend restarted before sync finished",
                "ended_at": datetime.now(timezone.utc).isoformat(),
            }},
        )
        # Clean up legacy null yandex_email rows then create non-unique index
        await db.users.delete_many({"yandex_email": None})
        await db.users.create_index([("yandex_email", 1)])
        logger.info("MongoDB indexes ready")
    except Exception as e:
        logger.warning(f"index creation: {e}")
