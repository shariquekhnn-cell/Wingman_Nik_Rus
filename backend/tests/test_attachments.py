"""Backend tests for attachment extraction feature.

Covers:
  - _extract_attachments: parses multipart RFC822, returns attachment dicts; flags too_big
    when single attachment > 5MB or aggregate > 12MB.
  - _extract_text_from_attachment: extracts from PDF, DOCX, XLSX, TXT, CSV, and image OCR.
  - _ensure_attachment_text: caches result in db.emails.attachment_text; idempotent;
    caches "" for emails with no attachments.
  - _parse_imap_message: now populates 'attachments' field.
  - _dump_thread_full: includes "[Attachments — extracted text]" block in the prompt.
  - MongoDB doc-size safety: 12MB aggregate cap.
"""
import asyncio
import base64
import io
import os
import sys
import uuid
import pytest
from datetime import datetime, timezone
from dotenv import load_dotenv
from email.message import EmailMessage

# Make /app/backend importable
sys.path.insert(0, "/app/backend")

load_dotenv("/app/backend/.env")

# Import after env is loaded
import server  # noqa: E402


# ---------- helpers ----------

_SHARED_LOOP = None  # populated on first _loop() call


def _loop():
    """Reuse the same loop across all tests so Motor stays bound to one loop.

    pytest doesn't manage event loops by default. We create one persistent loop
    at first call and reuse it for every coroutine. We also install it via
    asyncio.set_event_loop so that other test modules calling
    asyncio.new_event_loop / get_event_loop pick up the same one (Motor binds
    lazily on first await and any later call from a different loop will raise
    "attached to a different loop").
    """
    global _SHARED_LOOP
    if _SHARED_LOOP is None or _SHARED_LOOP.is_closed():
        _SHARED_LOOP = asyncio.new_event_loop()
        asyncio.set_event_loop(_SHARED_LOOP)
    return _SHARED_LOOP


def _run(coro):
    return _loop().run_until_complete(coro)


def _build_msg_with_attachments(attachments):
    """Build a multipart RFC822 message. attachments: list of (filename, mime, payload_bytes)."""
    msg = EmailMessage()
    msg["From"] = "alice@acme.com"
    msg["To"] = "bob@example.com"
    msg["Subject"] = "Test message"
    msg.set_content("Hello — see attachments.")
    for filename, mime, payload in attachments:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(payload, maintype=maintype, subtype=subtype, filename=filename)
    return msg


# ---------- _extract_attachments ----------

class TestExtractAttachments:
    def test_no_attachments_returns_empty_list(self):
        msg = EmailMessage()
        msg["Subject"] = "plain"
        msg.set_content("nothing here")
        out = server._extract_attachments(msg)
        assert out == []

    def test_single_attachment_parses_correctly(self):
        payload = b"hello world, this is plain text"
        msg = _build_msg_with_attachments([("note.txt", "text/plain", payload)])
        out = server._extract_attachments(msg)
        assert len(out) == 1
        att = out[0]
        assert att["filename"] == "note.txt"
        assert att["mime_type"].startswith("text/plain")
        assert att["size"] == len(payload)
        assert att["too_big"] is False
        assert att["content_b64"] is not None
        # round-trip verify
        decoded = base64.b64decode(att["content_b64"])
        assert decoded == payload

    def test_too_big_single_attachment(self):
        # > 5MB single file
        payload = b"x" * (5 * 1024 * 1024 + 100)
        msg = _build_msg_with_attachments([("big.bin", "application/octet-stream", payload)])
        out = server._extract_attachments(msg)
        assert len(out) == 1
        assert out[0]["too_big"] is True
        assert out[0]["content_b64"] is None
        assert out[0]["size"] == len(payload)

    def test_aggregate_cap_marks_later_attachments_too_big(self):
        # 3 files of ~4.5MB each => first two fit (9MB), third pushes past 12MB aggregate.
        big = b"a" * (int(4.5 * 1024 * 1024))
        attachments = [
            (f"f{i}.bin", "application/octet-stream", big) for i in range(3)
        ]
        msg = _build_msg_with_attachments(attachments)
        out = server._extract_attachments(msg)
        assert len(out) == 3
        # first two should fit
        assert out[0]["too_big"] is False
        assert out[1]["too_big"] is False
        # third should be flagged as too_big due to aggregate cap
        assert out[2]["too_big"] is True
        assert out[2]["content_b64"] is None


# ---------- _extract_text_from_attachment ----------

class TestExtractTextFromAttachment:
    def _to_att(self, filename, mime, payload):
        return {
            "filename": filename,
            "mime_type": mime,
            "size": len(payload),
            "content_b64": base64.b64encode(payload).decode("ascii"),
            "too_big": False,
        }

    def test_txt(self):
        payload = b"Hello attachment text body line.\nSecond line here."
        att = self._to_att("hello.txt", "text/plain", payload)
        text = server._extract_text_from_attachment(att)
        assert "Hello attachment text body" in text

    def test_csv(self):
        payload = b"col1,col2\n1,2\n3,4\n"
        att = self._to_att("data.csv", "text/csv", payload)
        text = server._extract_text_from_attachment(att)
        assert "col1" in text and "col2" in text

    def test_pdf(self):
        # Generate a real PDF with reportlab
        try:
            from reportlab.pdfgen import canvas
        except Exception:
            pytest.skip("reportlab not installed; cannot synthesize PDF")
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(100, 750, "PDFContentMarker hello world")
        c.showPage()
        c.save()
        payload = buf.getvalue()
        att = self._to_att("doc.pdf", "application/pdf", payload)
        text = server._extract_text_from_attachment(att)
        assert "PDFContentMarker" in text

    def test_docx(self):
        from docx import Document
        d = Document()
        d.add_paragraph("DocxMarker — Quick brown fox jumps.")
        d.add_paragraph("Second paragraph alpha bravo.")
        buf = io.BytesIO()
        d.save(buf)
        payload = buf.getvalue()
        att = self._to_att(
            "doc.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            payload,
        )
        text = server._extract_text_from_attachment(att)
        assert "DocxMarker" in text
        assert "alpha bravo" in text

    def test_xlsx(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws.append(["name", "value"])
        ws.append(["XlsxMarker", 42])
        buf = io.BytesIO()
        wb.save(buf)
        payload = buf.getvalue()
        att = self._to_att(
            "report.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            payload,
        )
        text = server._extract_text_from_attachment(att)
        assert "XlsxMarker" in text
        assert "42" in text
        assert "Sheet1" in text

    def test_image_ocr_non_empty(self):
        # Generate a PNG with large readable text and verify OCR returns non-empty.
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new("RGB", (600, 200), color="white")
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 60)
        except Exception:
            font = ImageFont.load_default()
        draw.text((20, 60), "HELLO WORLD", fill="black", font=font)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        payload = buf.getvalue()
        att = self._to_att("scan.png", "image/png", payload)
        text = server._extract_text_from_attachment(att)
        # Tesseract may be imperfect — accept any non-empty result.
        assert text.strip() != "", f"OCR returned empty; got: {text!r}"

    def test_too_big_returns_empty(self):
        att = {
            "filename": "huge.pdf",
            "mime_type": "application/pdf",
            "size": 10_000_000,
            "content_b64": None,
            "too_big": True,
        }
        assert server._extract_text_from_attachment(att) == ""

    def test_truncation_cap(self):
        big = ("ABCDEFGHIJ" * 2000).encode("utf-8")  # 20k bytes
        att = self._to_att("big.txt", "text/plain", big)
        text = server._extract_text_from_attachment(att)
        # Hard cap is 8000 + truncation suffix
        assert len(text) <= server.ATTACHMENT_EXTRACT_CHAR_CAP + 50
        assert "truncated" in text


# ---------- _ensure_attachment_text ----------

@pytest.fixture
def seeded_user_email():
    """Insert a user + one email doc (with one TXT attachment) into Mongo and clean up after."""
    from pymongo import MongoClient
    client = MongoClient(os.environ["MONGO_URL"])
    dbname = os.environ["DB_NAME"]
    sync = client[dbname]
    uid = str(uuid.uuid4())
    eid = str(uuid.uuid4())
    sync.users.insert_one({
        "id": uid,
        "yandex_email": f"TEST_{uid[:8]}@example.com",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    payload = "AttachMarker — content body for cache test.".encode("utf-8")
    att = {
        "filename": "n.txt",
        "mime_type": "text/plain",
        "size": len(payload),
        "content_b64": base64.b64encode(payload).decode("ascii"),
        "too_big": False,
    }
    sync.emails.insert_one({
        "id": eid,
        "user_id": uid,
        "message_id": "<m1@x>",
        "subject": "with attachment",
        "from_addr": "a@b.com",
        "to_addr": "c@d.com",
        "body": "hello",
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "folder": "INBOX",
        "language": "en",
        "attachments": [att],
        # NB: no attachment_text field yet
    })
    # also insert an email with no attachments
    eid_empty = str(uuid.uuid4())
    sync.emails.insert_one({
        "id": eid_empty,
        "user_id": uid,
        "message_id": "<m2@x>",
        "subject": "no att",
        "from_addr": "a@b.com",
        "to_addr": "c@d.com",
        "body": "hi",
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "folder": "INBOX",
        "language": "en",
        "attachments": [],
    })
    yield {"user_id": uid, "email_id": eid, "email_id_empty": eid_empty, "sync": sync}
    sync.users.delete_one({"id": uid})
    sync.emails.delete_many({"user_id": uid})
    client.close()


class TestEnsureAttachmentText:
    def test_first_call_extracts_and_caches(self, seeded_user_email):
        info = seeded_user_email
        text = _run(server._ensure_attachment_text(info["email_id"], info["user_id"]))
        assert "AttachMarker" in text
        # Verify it was persisted in db.emails.attachment_text
        row = info["sync"].emails.find_one({"id": info["email_id"]})
        assert "attachment_text" in row
        assert "AttachMarker" in row["attachment_text"]

    def test_second_call_uses_cache_and_is_idempotent(self, seeded_user_email):
        info = seeded_user_email
        # warm the cache
        first = _run(server._ensure_attachment_text(info["email_id"], info["user_id"]))
        # Now replace the attachment payload with junk; if we re-extract, we'd get "junk".
        info["sync"].emails.update_one(
            {"id": info["email_id"]},
            {"$set": {"attachments": [{
                "filename": "different.txt",
                "mime_type": "text/plain",
                "size": 5,
                "content_b64": base64.b64encode(b"JUNKX").decode("ascii"),
                "too_big": False,
            }]}},
        )
        second = _run(server._ensure_attachment_text(info["email_id"], info["user_id"]))
        assert second == first, "second call must return cached value, not re-extract"
        assert "JUNKX" not in second

    def test_no_attachments_caches_empty_string(self, seeded_user_email):
        info = seeded_user_email
        text = _run(server._ensure_attachment_text(info["email_id_empty"], info["user_id"]))
        assert text == ""
        row = info["sync"].emails.find_one({"id": info["email_id_empty"]})
        assert row.get("attachment_text") == ""

    def test_missing_email_returns_empty(self):
        text = _run(server._ensure_attachment_text("nonexistent-id", "nonexistent-user"))
        assert text == ""


# ---------- _parse_imap_message ----------

class TestParseImapMessage:
    def test_populates_attachments_field(self):
        msg = _build_msg_with_attachments([("hi.txt", "text/plain", b"hello there")])
        raw = msg.as_bytes()
        parsed = server._parse_imap_message(raw, folder="INBOX", uid_str="42")
        assert parsed is not None
        assert "attachments" in parsed
        assert isinstance(parsed["attachments"], list)
        assert len(parsed["attachments"]) == 1
        assert parsed["attachments"][0]["filename"] == "hi.txt"

    def test_empty_attachments_for_plain_msg(self):
        msg = EmailMessage()
        msg["From"] = "a@b.com"
        msg["To"] = "c@d.com"
        msg["Subject"] = "plain"
        msg["Date"] = "Mon, 01 Jan 2024 12:00:00 +0000"
        msg.set_content("plain text body")
        parsed = server._parse_imap_message(msg.as_bytes(), folder="INBOX", uid_str="1")
        assert parsed is not None
        assert parsed["attachments"] == []


# ---------- _dump_thread_full feeds attachment text to GPT prompt ----------

class TestDumpThreadIncludesAttachmentText:
    def test_attachment_text_appears_in_prompt(self):
        thread = {
            "id": "t1",
            "subject": "Quote request",
            "other_party_name": "Alice",
            "other_party_addr": "alice@acme.com",
            "messages": [
                {
                    "email_id": "e1",
                    "from_addr": "alice@acme.com",
                    "from_name": "Alice",
                    "direction": "inbox",
                    "sent_at": "2025-01-01T10:00:00+00:00",
                    "language": "en",
                    "body": "Please see attached spec.",
                    "attachment_text": "[Attachment: spec.pdf]\nThe widget shall support up to 42 concurrent users.",
                }
            ],
        }
        dump = server._dump_thread_full(thread, user_yandex="me@yandex.ru", max_msgs=10, body_cap=2000)
        assert "[Attachments — extracted text]" in dump
        assert "42 concurrent users" in dump
        assert "Please see attached spec" in dump

    def test_no_attachment_text_omits_block(self):
        thread = {
            "id": "t2",
            "subject": "no att",
            "other_party_addr": "x@y.com",
            "messages": [
                {
                    "email_id": "e1",
                    "from_addr": "x@y.com",
                    "direction": "inbox",
                    "sent_at": "2025-01-01T10:00:00+00:00",
                    "body": "no attachments here",
                    "attachment_text": "",
                }
            ],
        }
        dump = server._dump_thread_full(thread, user_yandex="me@yandex.ru")
        assert "[Attachments — extracted text]" not in dump


# ---------- End-to-end: enrich_thread_with_bodies triggers extraction lazily ----------

class TestEnrichThreadWithBodiesAttachmentLazy:
    def test_enrich_extracts_and_caches_attachment_text(self, seeded_user_email):
        info = seeded_user_email
        thread = {
            "id": "t-test",
            "subject": "x",
            "other_party_addr": "a@b.com",
            "messages": [
                {"email_id": info["email_id"], "from_addr": "a@b.com", "direction": "inbox",
                 "sent_at": "2025-01-01T10:00:00+00:00"}
            ],
        }
        enriched = _run(server._enrich_thread_with_bodies(info["user_id"], thread))
        msg = enriched["messages"][0]
        assert "attachment_text" in msg
        assert "AttachMarker" in msg["attachment_text"]
        # cache should be persisted
        row = info["sync"].emails.find_one({"id": info["email_id"]})
        assert "AttachMarker" in (row.get("attachment_text") or "")
