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
import bcrypt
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
class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    name: str

class LoginIn(BaseModel):
    email: EmailStr
    password: str

class UserOut(BaseModel):
    id: str
    email: str
    name: str
    imap_connected: bool = False
    yandex_email: Optional[str] = None

class ImapConnectIn(BaseModel):
    yandex_email: EmailStr
    app_password: str

class GenerateDraftIn(BaseModel):
    email_id: str
    instructions: Optional[str] = None

class DraftUpdateIn(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None


# ---------- Auth helpers ----------
def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()

def verify_password(pw: str, hashed: str) -> bool:
    return bcrypt.checkpw(pw.encode(), hashed.encode())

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
@api_router.post("/auth/register")
async def register(data: RegisterIn):
    existing = await db.users.find_one({"email": data.email.lower()})
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    user_id = str(uuid.uuid4())
    user_doc = {
        "id": user_id,
        "email": data.email.lower(),
        "name": data.name,
        "password_hash": hash_password(data.password),
        "imap_connected": False,
        "yandex_email": None,
        "yandex_password_enc": None,
        "style_profile": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.users.insert_one(user_doc)
    return {"token": make_token(user_id), "user": UserOut(id=user_id, email=data.email.lower(), name=data.name).model_dump()}

@api_router.post("/auth/login")
async def login(data: LoginIn):
    user = await db.users.find_one({"email": data.email.lower()}, {"_id": 0})
    if not user or not verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return {
        "token": make_token(user["id"]),
        "user": UserOut(
            id=user["id"], email=user["email"], name=user["name"],
            imap_connected=user.get("imap_connected", False),
            yandex_email=user.get("yandex_email"),
        ).model_dump(),
    }

@api_router.get("/auth/me", response_model=UserOut)
async def me(user=Depends(get_current_user)):
    return UserOut(
        id=user["id"], email=user["email"], name=user["name"],
        imap_connected=user.get("imap_connected", False),
        yandex_email=user.get("yandex_email"),
    )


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
            if ctype == "text/plain" and "attachment" not in cdispo:
                try:
                    payload = part.get_payload(decode=True)
                    charset = part.get_content_charset() or "utf-8"
                    body = payload.decode(charset, errors="replace")
                    break
                except Exception:
                    continue
        if not body:
            for part in msg.walk():
                if part.get_content_type() == "text/html":
                    try:
                        payload = part.get_payload(decode=True)
                        charset = part.get_content_charset() or "utf-8"
                        html = payload.decode(charset, errors="replace")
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
    return body[:50000]

def _connect_imap(email_addr: str, password: str) -> imaplib.IMAP4_SSL:
    ctx = ssl.create_default_context()
    imap = imaplib.IMAP4_SSL(YANDEX_IMAP_HOST, YANDEX_IMAP_PORT, ssl_context=ctx)
    imap.login(email_addr, password)
    return imap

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


def fetch_folder_emails(imap: imaplib.IMAP4_SSL, folder: str, limit: int) -> list:
    """Synchronous IMAP fetch; runs inside thread pool."""
    results = []
    try:
        status_, _ = imap.select(f'"{folder}"', readonly=True)
        if status_ != "OK":
            return results
        status_, data = imap.search(None, "ALL")
        if status_ != "OK" or not data or not data[0]:
            return results
        ids = data[0].split()
        ids = ids[-limit:] if len(ids) > limit else ids
        for uid in reversed(ids):
            try:
                status_, msg_data = imap.fetch(uid, "(RFC822)")
                if status_ != "OK" or not msg_data or not msg_data[0]:
                    continue
                raw = msg_data[0][1]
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
                results.append({
                    "message_id": msg.get("Message-ID", str(uid)),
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
                })
            except Exception as e:
                logger.warning(f"fetch error uid={uid}: {e}")
                continue
    except Exception as e:
        logger.warning(f"folder {folder} error: {e}")
    return results


def save_draft_to_yandex(imap: imaplib.IMAP4_SSL, from_addr: str, to_addr: str, subject: str, body: str) -> bool:
    try:
        msg = EmailMessage()
        msg["From"] = from_addr
        msg["To"] = to_addr
        msg["Subject"] = subject
        msg["Date"] = email_lib.utils.formatdate(localtime=True)
        msg.set_content(body)
        # Yandex drafts folder is "Drafts"
        imap.append("Drafts", "\\Draft", imaplib.Time2Internaldate(datetime.now()), msg.as_bytes())
        return True
    except Exception as e:
        logger.error(f"save_draft_to_yandex failed: {e}")
        return False


# ---------- IMAP routes ----------
@api_router.post("/imap/connect")
async def imap_connect(data: ImapConnectIn, user=Depends(get_current_user)):
    def _test():
        imap = _connect_imap(data.yandex_email, data.app_password)
        imap.logout()
    try:
        await asyncio.get_event_loop().run_in_executor(None, _test)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"IMAP login failed: {e}")
    enc = fernet.encrypt(data.app_password.encode()).decode()
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"yandex_email": data.yandex_email.lower(), "yandex_password_enc": enc, "imap_connected": True}},
    )
    return {"ok": True, "yandex_email": data.yandex_email.lower()}


@api_router.post("/imap/disconnect")
async def imap_disconnect(user=Depends(get_current_user)):
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"yandex_email": None, "yandex_password_enc": None, "imap_connected": False}},
    )
    return {"ok": True}


# ---------- Mailbox Sync ----------
@api_router.post("/mailbox/sync")
async def mailbox_sync(user=Depends(get_current_user)):
    if not user.get("imap_connected"):
        raise HTTPException(status_code=400, detail="IMAP not connected")
    yandex_email = user["yandex_email"]
    password = fernet.decrypt(user["yandex_password_enc"].encode()).decode()

    def _sync():
        imap = _connect_imap(yandex_email, password)
        try:
            inbox = fetch_folder_emails(imap, "INBOX", 250)
            sent = fetch_folder_emails(imap, "Sent", 250)
        finally:
            try: imap.logout()
            except Exception: pass
        return inbox, sent

    try:
        inbox, sent = await asyncio.get_event_loop().run_in_executor(None, _sync)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Sync failed: {e}")

    # Clear and insert
    await db.emails.delete_many({"user_id": user["id"]})
    await db.companies.delete_many({"user_id": user["id"]})

    companies_map = {}
    docs = []
    for e in inbox + sent:
        e_id = str(uuid.uuid4())
        direction = "inbox" if e["folder"] == "INBOX" else "outbox"
        docs.append({**e, "id": e_id, "user_id": user["id"], "direction": direction})
        # company extraction from "other side" (inbox: from_addr; outbox: to_addr)
        other_addr = e["from_addr"] if direction == "inbox" else e["to_addr"]
        other_name = e["from_name"] if direction == "inbox" else e["to_name"]
        c = extract_company_from_email(other_addr, other_name)
        if c:
            key = c["domain"]
            if key not in companies_map:
                companies_map[key] = {
                    "id": str(uuid.uuid4()),
                    "user_id": user["id"],
                    "domain": c["domain"],
                    "company": c["company"],
                    "contacts": set(),
                    "email_count": 0,
                    "last_seen": e["sent_at"],
                }
            companies_map[key]["contacts"].add(f"{other_name or ''}|{other_addr}")
            companies_map[key]["email_count"] += 1
            if e["sent_at"] > companies_map[key]["last_seen"]:
                companies_map[key]["last_seen"] = e["sent_at"]

    if docs:
        await db.emails.insert_many(docs)

    company_docs = []
    for c in companies_map.values():
        contacts = []
        for s in c["contacts"]:
            nm, ad = s.split("|", 1)
            contacts.append({"name": nm, "email": ad})
        company_docs.append({
            "id": c["id"], "user_id": user["id"], "domain": c["domain"],
            "company": c["company"], "contacts": contacts,
            "email_count": c["email_count"], "last_seen": c["last_seen"],
        })
    if company_docs:
        await db.companies.insert_many(company_docs)

    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"last_synced_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"inbox": len(inbox), "outbox": len(sent), "companies": len(company_docs)}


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
    ).limit(40).to_list(40)
    if not sent:
        return {"summary": "No sent emails available to learn from.", "samples": 0, "languages": []}
    samples = "\n\n---\n\n".join([f"Subject: {e.get('subject','')}\n\n{e.get('body','')[:1500]}" for e in sent[:20]])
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
Return ONLY valid JSON.

EMAILS:
{samples[:18000]}
"""
    try:
        resp = await chat.send_message(UserMessage(text=prompt))
        import json as _json
        text = resp.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
        profile = _json.loads(text)
    except Exception as e:
        logger.error(f"style parse fail: {e}")
        profile = {"tone": "neutral", "raw": str(resp) if 'resp' in locals() else "", "error": str(e)}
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
@api_router.post("/drafts/generate")
async def generate_draft(data: GenerateDraftIn, user=Depends(get_current_user)):
    e = await db.emails.find_one({"id": data.email_id, "user_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(status_code=404, detail="Email not found")

    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    style = u.get("style_profile")
    if not style:
        style = await analyze_writing_style(user["id"])

    lang = e.get("language", "en")
    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"draft-{data.email_id}-{uuid.uuid4()}",
        system_message=(
            "You are an email-drafting assistant. You MUST reply in the SAME language as the incoming email. "
            "Match the user's writing style precisely. Output ONLY the email reply body in plain text, "
            "no subject line, no preamble, no markdown."
        ),
    ).with_model("openai", "gpt-5.2")

    import json as _json
    style_json = _json.dumps(style, ensure_ascii=False)[:4000]
    prompt = f"""USER WRITING STYLE PROFILE:
{style_json}

INCOMING EMAIL (language: {lang}):
From: {e.get('from_name','')} <{e.get('from_addr','')}>
Subject: {e.get('subject','')}

{e.get('body','')[:8000]}

ADDITIONAL INSTRUCTIONS FROM USER (optional):
{data.instructions or "(none)"}

Now write a reply email body in the same language ({lang}) using the user's style profile. Do NOT include subject line. Plain text only."""
    try:
        reply_body = await chat.send_message(UserMessage(text=prompt))
    except Exception as ex:
        raise HTTPException(status_code=500, detail=f"LLM failed: {ex}")

    reply_subject = e.get("subject", "")
    if reply_subject and not re.match(r"^re:\s*", reply_subject, re.IGNORECASE):
        reply_subject = "Re: " + reply_subject

    draft_id = str(uuid.uuid4())
    draft = {
        "id": draft_id,
        "user_id": user["id"],
        "email_id": data.email_id,
        "to_addr": e.get("from_addr", ""),
        "to_name": e.get("from_name", ""),
        "subject": reply_subject,
        "body": reply_body,
        "language": lang,
        "saved_to_yandex": False,
        "original_subject": e.get("subject", ""),
        "original_snippet": e.get("snippet", ""),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.drafts.insert_one(draft)
    draft.pop("_id", None)
    return draft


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

@api_router.post("/drafts/{draft_id}/save-to-yandex")
async def save_draft(draft_id: str, user=Depends(get_current_user)):
    d = await db.drafts.find_one({"id": draft_id, "user_id": user["id"]}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Not found")
    if not user.get("imap_connected"):
        raise HTTPException(status_code=400, detail="IMAP not connected")
    password = fernet.decrypt(user["yandex_password_enc"].encode()).decode()

    def _save():
        imap = _connect_imap(user["yandex_email"], password)
        try:
            ok = save_draft_to_yandex(imap, user["yandex_email"], d["to_addr"], d["subject"], d["body"])
        finally:
            try: imap.logout()
            except Exception: pass
        return ok

    ok = await asyncio.get_event_loop().run_in_executor(None, _save)
    if not ok:
        raise HTTPException(status_code=500, detail="Could not save draft to Yandex")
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
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=companies.csv"},
    )


# ---------- Stats ----------
@api_router.get("/stats")
async def stats(user=Depends(get_current_user)):
    uid = user["id"]
    total_emails = await db.emails.count_documents({"user_id": uid})
    inbox = await db.emails.count_documents({"user_id": uid, "direction": "inbox"})
    outbox = await db.emails.count_documents({"user_id": uid, "direction": "outbox"})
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
    return {
        "total_emails": total_emails,
        "inbox": inbox,
        "outbox": outbox,
        "drafts": drafts,
        "companies": companies,
        "languages": langs,
        "last_synced_at": u.get("last_synced_at") if u else None,
    }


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
