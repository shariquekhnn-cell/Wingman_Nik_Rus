"""Tests for new background sync-job + polling pattern.

Covers:
- POST /api/mailbox/sync (queue job, idempotent, 400 when not connected)
- GET /api/mailbox/sync/status/{job_id} (200 / 404)
- GET /api/mailbox/sync/active (latest active or {})
- Backend startup: orphaned queued/running jobs reset to 'error'
"""
import os
import sys
import uuid
import time
import subprocess
import pytest
import requests
import jwt as pyjwt
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") if os.environ.get("REACT_APP_BACKEND_URL") else None
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().strip('"').rstrip("/")

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
JWT_SECRET = os.environ["JWT_SECRET"]
API = f"{BASE_URL}/api"


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _jwt(uid):
    return pyjwt.encode(
        {"sub": uid, "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        JWT_SECRET, algorithm="HS256",
    )


@pytest.fixture(scope="module")
def mongo():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


@pytest.fixture
def user_no_creds(mongo):
    """User WITHOUT yandex_password_enc -> POST /mailbox/sync should return 400."""
    uid = str(uuid.uuid4())
    mongo.users.insert_one({
        "id": uid,
        "yandex_email": f"TEST_NC_{uid[:6]}@example.com",
        "yandex_password_enc": None,
        "created_at": _now_iso(),
    })
    yield {"id": uid, "token": _jwt(uid)}
    mongo.users.delete_one({"id": uid})
    mongo.sync_jobs.delete_many({"user_id": uid})


@pytest.fixture
def user_with_creds(mongo):
    """User WITH a fake yandex_password_enc blob so POST /mailbox/sync doesn't 400.

    We rely on inserting an ACTIVE sync_job document *before* posting, so the
    endpoint short-circuits via the idempotency check and never actually tries IMAP.
    """
    uid = str(uuid.uuid4())
    mongo.users.insert_one({
        "id": uid,
        "yandex_email": f"TEST_WC_{uid[:6]}@example.com",
        "yandex_password_enc": "fake-encrypted-blob",
        "created_at": _now_iso(),
    })
    yield {"id": uid, "token": _jwt(uid)}
    mongo.users.delete_one({"id": uid})
    mongo.sync_jobs.delete_many({"user_id": uid})
    mongo.emails.delete_many({"user_id": uid})
    mongo.threads.delete_many({"user_id": uid})


# ----------- POST /api/mailbox/sync contract -----------

class TestSyncPost:
    def test_post_sync_without_creds_returns_400(self, user_no_creds):
        r = requests.post(f"{API}/mailbox/sync",
                          headers={"Authorization": f"Bearer {user_no_creds['token']}"},
                          timeout=15)
        assert r.status_code == 400
        body = r.json()
        assert "yandex" in body["detail"].lower() or "connect" in body["detail"].lower()

    def test_post_sync_without_auth(self):
        r = requests.post(f"{API}/mailbox/sync", timeout=15)
        assert r.status_code in (401, 403)

    def test_post_sync_idempotent_when_active_job_exists(self, mongo, user_with_creds):
        """Pre-insert a running job; POST should return SAME job (no parallel sync)."""
        uid = user_with_creds["id"]
        job_id = str(uuid.uuid4())
        mongo.sync_jobs.insert_one({
            "id": job_id, "user_id": uid,
            "state": "running", "progress": 35,
            "stage": "fetching_inbox", "message": "Fetching inbox…",
            "counts": {"inbox_fetched": 100},
            "error": None,
            "started_at": _now_iso(),
            "updated_at": _now_iso(),
            "ended_at": None,
        })
        h = {"Authorization": f"Bearer {user_with_creds['token']}"}
        # First POST returns the active job
        r1 = requests.post(f"{API}/mailbox/sync", headers=h, timeout=15)
        assert r1.status_code == 200, r1.text
        b1 = r1.json()
        assert b1["id"] == job_id
        assert b1["state"] in ("queued", "running")
        # Second POST also returns the same job (idempotent)
        r2 = requests.post(f"{API}/mailbox/sync", headers=h, timeout=15)
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["id"] == job_id, "Idempotency broken: second POST returned a different job id"

    def test_post_sync_returns_job_doc_shape(self, mongo, user_with_creds):
        """Shape check: id, user_id, state, progress, stage, counts, started_at/updated_at."""
        uid = user_with_creds["id"]
        job_id = str(uuid.uuid4())
        mongo.sync_jobs.insert_one({
            "id": job_id, "user_id": uid,
            "state": "queued", "progress": 0,
            "stage": "queued", "message": "Queued…",
            "counts": {}, "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(),
            "ended_at": None,
        })
        r = requests.post(f"{API}/mailbox/sync",
                          headers={"Authorization": f"Bearer {user_with_creds['token']}"},
                          timeout=15)
        assert r.status_code == 200
        body = r.json()
        for k in ("id", "user_id", "state", "progress", "stage", "message",
                  "counts", "error", "started_at", "updated_at", "ended_at"):
            assert k in body, f"missing field {k} in response {body}"
        # mongodb _id must NOT leak
        assert "_id" not in body


# ----------- GET /api/mailbox/sync/status/{job_id} -----------

class TestSyncStatus:
    def test_status_unknown_uuid_returns_404(self, user_no_creds):
        r = requests.get(f"{API}/mailbox/sync/status/{uuid.uuid4()}",
                         headers={"Authorization": f"Bearer {user_no_creds['token']}"},
                         timeout=15)
        assert r.status_code == 404

    def test_status_returns_live_job(self, mongo, user_with_creds):
        uid = user_with_creds["id"]
        job_id = str(uuid.uuid4())
        doc = {
            "id": job_id, "user_id": uid,
            "state": "running", "progress": 50,
            "stage": "indexing", "message": "Indexing…",
            "counts": {"inbox_fetched": 250, "outbox_fetched": 250},
            "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(),
            "ended_at": None,
        }
        mongo.sync_jobs.insert_one(doc)
        r = requests.get(f"{API}/mailbox/sync/status/{job_id}",
                         headers={"Authorization": f"Bearer {user_with_creds['token']}"},
                         timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == job_id
        assert body["state"] == "running"
        assert body["progress"] == 50
        assert body["stage"] == "indexing"
        assert body["counts"]["inbox_fetched"] == 250
        assert "_id" not in body

    def test_status_returns_done_with_counts(self, mongo, user_with_creds):
        uid = user_with_creds["id"]
        job_id = str(uuid.uuid4())
        mongo.sync_jobs.insert_one({
            "id": job_id, "user_id": uid,
            "state": "done", "progress": 100,
            "stage": "done", "message": "Done",
            "counts": {"inbox": 120, "outbox": 80, "new": 25, "threads": 60, "companies": 14},
            "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(),
            "ended_at": _now_iso(),
        })
        r = requests.get(f"{API}/mailbox/sync/status/{job_id}",
                         headers={"Authorization": f"Bearer {user_with_creds['token']}"},
                         timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body["state"] == "done"
        assert body["progress"] == 100
        for k in ("inbox", "outbox", "new", "threads", "companies"):
            assert k in body["counts"]

    def test_status_other_users_job_returns_404(self, mongo, user_with_creds, user_no_creds):
        """Job belongs to another user → 404 (not 200) when accessed by user_no_creds."""
        owner_id = user_with_creds["id"]
        job_id = str(uuid.uuid4())
        mongo.sync_jobs.insert_one({
            "id": job_id, "user_id": owner_id,
            "state": "running", "progress": 10,
            "stage": "connecting", "message": "…",
            "counts": {}, "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(),
            "ended_at": None,
        })
        # Other user tries to fetch it
        r = requests.get(f"{API}/mailbox/sync/status/{job_id}",
                         headers={"Authorization": f"Bearer {user_no_creds['token']}"},
                         timeout=15)
        assert r.status_code == 404


# ----------- GET /api/mailbox/sync/active -----------

class TestSyncActive:
    def test_active_returns_empty_when_no_jobs(self, user_no_creds):
        r = requests.get(f"{API}/mailbox/sync/active",
                         headers={"Authorization": f"Bearer {user_no_creds['token']}"},
                         timeout=15)
        assert r.status_code == 200
        assert r.json() == {}

    def test_active_returns_running_job(self, mongo, user_with_creds):
        uid = user_with_creds["id"]
        job_id = str(uuid.uuid4())
        mongo.sync_jobs.insert_one({
            "id": job_id, "user_id": uid,
            "state": "running", "progress": 22,
            "stage": "fetching_inbox", "message": "Fetching inbox…",
            "counts": {"inbox_fetched": 60},
            "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(),
            "ended_at": None,
        })
        r = requests.get(f"{API}/mailbox/sync/active",
                         headers={"Authorization": f"Bearer {user_with_creds['token']}"},
                         timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == job_id
        assert body["state"] == "running"

    def test_active_ignores_done_jobs(self, mongo, user_with_creds):
        uid = user_with_creds["id"]
        # Only a completed job exists
        mongo.sync_jobs.insert_one({
            "id": str(uuid.uuid4()), "user_id": uid,
            "state": "done", "progress": 100,
            "stage": "done", "message": "Done",
            "counts": {"inbox": 1, "outbox": 1, "new": 0, "threads": 1, "companies": 1},
            "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(),
            "ended_at": _now_iso(),
        })
        r = requests.get(f"{API}/mailbox/sync/active",
                         headers={"Authorization": f"Bearer {user_with_creds['token']}"},
                         timeout=15)
        assert r.status_code == 200
        assert r.json() == {}

    def test_active_without_auth(self):
        r = requests.get(f"{API}/mailbox/sync/active", timeout=15)
        assert r.status_code in (401, 403)


# ----------- Streaming-insert regression: threads/companies/campaigns/style read from db.emails -----------

class TestStreamingInsertRegression:
    """The new sync path streams emails into db.emails chunk-by-chunk, then calls
    _perform_sync_persistence with empty inbox/sent. Verify the downstream read
    APIs (threads/companies/stats/style) still work correctly when emails are
    already present in db.emails."""

    def _seed_emails(self, mongo, uid, user_email):
        """Seed 4 emails (2 inbox + 2 outbox) across 2 conversations from 1 company."""
        now = datetime.now(timezone.utc)
        docs = [
            {
                "id": str(uuid.uuid4()), "user_id": uid,
                "message_id": f"<msg1-{uid}@acme.com>",
                "folder": "INBOX", "direction": "inbox",
                "from_addr": "alice@acme.com", "from_name": "Alice A",
                "to_addr": user_email, "to_name": "Me",
                "subject": "Project kickoff", "snippet": "Hi, can we…",
                "body_text": "Hi, can we sync on the kickoff?", "body_html": "",
                "sent_at": (now - timedelta(hours=3)).isoformat(),
                "language": "en", "in_reply_to": "", "references": "",
            },
            {
                "id": str(uuid.uuid4()), "user_id": uid,
                "message_id": f"<msg2-{uid}@acme.com>",
                "folder": "Sent", "direction": "outbox",
                "from_addr": user_email, "from_name": "Test User",
                "to_addr": "alice@acme.com", "to_name": "Alice A",
                "subject": "Re: Project kickoff", "snippet": "Sure!",
                "body_text": "Sure, let's meet Tue.", "body_html": "",
                "sent_at": (now - timedelta(hours=2)).isoformat(),
                "language": "en",
                "in_reply_to": f"<msg1-{uid}@acme.com>", "references": "",
            },
            {
                "id": str(uuid.uuid4()), "user_id": uid,
                "message_id": f"<msg3-{uid}@acme.com>",
                "folder": "INBOX", "direction": "inbox",
                "from_addr": "bob@acme.com", "from_name": "Bob B",
                "to_addr": user_email, "to_name": "Me",
                "subject": "Invoice #42", "snippet": "PFA…",
                "body_text": "PFA the invoice.", "body_html": "",
                "sent_at": (now - timedelta(hours=1)).isoformat(),
                "language": "en", "in_reply_to": "", "references": "",
            },
            {
                "id": str(uuid.uuid4()), "user_id": uid,
                "message_id": f"<msg4-{uid}@acme.com>",
                "folder": "Sent", "direction": "outbox",
                "from_addr": user_email, "from_name": "Test User",
                "to_addr": "bob@acme.com", "to_name": "Bob B",
                "subject": "Re: Invoice #42", "snippet": "Thanks!",
                "body_text": "Thanks, paid.", "body_html": "",
                "sent_at": now.isoformat(),
                "language": "en",
                "in_reply_to": f"<msg3-{uid}@acme.com>", "references": "",
            },
        ]
        mongo.emails.insert_many(docs)

    def test_streaming_path_rebuilds_threads_companies_and_api_reflects(self, mongo, user_with_creds):
        """Consolidated test: call _perform_sync_persistence(inbox=[], sent=[]) on a
        pre-seeded db.emails collection, then verify the read APIs see the rebuilt
        threads/companies/stats. Uses a single event loop because Motor's
        AsyncIOMotorClient (created on server import) binds to the first loop."""
        import asyncio as _asyncio
        sys.path.insert(0, "/app/backend")
        from server import _perform_sync_persistence  # noqa: E402

        uid = user_with_creds["id"]
        user_email = f"TEST_WC_{uid[:6]}@example.com"
        self._seed_emails(mongo, uid, user_email)

        user_doc = mongo.users.find_one({"id": uid})

        stub_job_id = str(uuid.uuid4())
        mongo.sync_jobs.insert_one({
            "id": stub_job_id, "user_id": uid,
            "state": "running", "progress": 70, "stage": "rebuilding_threads",
            "message": "test", "counts": {}, "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(), "ended_at": None,
        })

        loop = _asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                _perform_sync_persistence(user_doc, [], [], 0, 0, "Sent", stub_job_id)
            )
        finally:
            # Don't close loop yet - Motor client is bound to it; close only at process end.
            pass

        # 2 threads (one per subject/contact), 1 company (acme.com)
        assert result["threads"] == 2, f"expected 2 threads, got {result['threads']}"
        assert result["companies"] == 1, f"expected 1 company, got {result['companies']}"
        # inbox/outbox/new are computed from passed-in lists (which are empty) — that's fine,
        # the streaming path overrides them in _run_sync_job using counters.
        assert result["inbox"] == 0
        assert result["outbox"] == 0
        assert result["new"] == 0

        # Threads correctly persisted in mongo
        threads = list(mongo.threads.find({"user_id": uid}, {"_id": 0}))
        assert len(threads) == 2
        subjects = sorted(t["subject"] for t in threads)
        assert subjects == ["Invoice #42", "Project kickoff"]
        # Each thread has 2 messages with has_inbound and has_outbound true
        for t in threads:
            assert t["message_count"] == 2
            assert t["has_inbound"] is True
            assert t["has_outbound"] is True

        # Company persisted, contains 2 contacts
        companies = list(mongo.companies.find({"user_id": uid}, {"_id": 0}))
        assert len(companies) == 1
        c = companies[0]
        assert c["domain"] == "acme.com"
        contact_emails = sorted(ct["email"] for ct in c["contacts"])
        assert contact_emails == ["alice@acme.com", "bob@acme.com"]
        assert c["email_count"] == 4  # 4 emails contribute

        # user.display_name was updated from outbox emails (we set from_name='Test User')
        u = mongo.users.find_one({"id": uid})
        assert u.get("display_name") == "Test User"

        # --- Now exercise the read APIs (the regression surface) ---
        h = {"Authorization": f"Bearer {user_with_creds['token']}"}

        # /api/threads
        r = requests.get(f"{API}/threads", headers=h, timeout=15)
        assert r.status_code == 200
        api_threads = r.json()
        assert isinstance(api_threads, list)
        assert len(api_threads) == 2

        # /api/companies
        r2 = requests.get(f"{API}/companies", headers=h, timeout=15)
        assert r2.status_code == 200
        api_comps = r2.json()
        assert isinstance(api_comps, list)
        assert any(c.get("domain") == "acme.com" for c in api_comps)

        # /api/stats reflects 4 emails: 2 inbox + 2 outbox + 2 threads
        r3 = requests.get(f"{API}/stats", headers=h, timeout=15)
        assert r3.status_code == 200
        stats = r3.json()
        assert stats["total_emails"] == 4
        assert stats["inbox"] == 2
        assert stats["outbox"] == 2
        assert stats["threads"] == 2

        # /api/style still returns an object (uses db.emails outbox)
        r4 = requests.get(f"{API}/style", headers=h, timeout=15)
        assert r4.status_code == 200
        assert isinstance(r4.json(), dict)

        # /api/drafts/generate: the thread is found (no 404). LLM may or may not succeed.
        a_thread = api_threads[0]
        r5 = requests.post(f"{API}/drafts/generate", headers=h,
                           json={"thread_id": a_thread["id"]}, timeout=60)
        assert r5.status_code != 404, \
            f"thread lookup broken: got 404 for valid thread, body={r5.text[:200]}"

    def test_threads_api_returns_rebuilt_threads(self, mongo, user_with_creds):
        """Smoke: /api/threads works after seed -> manual rebuild via direct mongo writes.
        We rebuild threads directly in mongo (avoiding asyncio.run on Motor) and confirm
        the read endpoint returns them."""
        uid = user_with_creds["id"]
        # Insert a thread directly
        tid = str(uuid.uuid4())
        mongo.threads.insert_one({
            "id": tid, "user_id": uid,
            "subject": "Smoke thread", "other_party_addr": "x@acme.com",
            "other_party_name": "X", "messages": [],
            "last_at": _now_iso(), "language": "en",
            "has_inbound": True, "has_outbound": False,
            "message_count": 0, "last_snippet": "", "last_direction": "inbox",
        })
        r = requests.get(f"{API}/threads",
                         headers={"Authorization": f"Bearer {user_with_creds['token']}"},
                         timeout=15)
        assert r.status_code == 200
        assert any(t["id"] == tid for t in r.json())


# ----------- Startup recovery: orphaned jobs reset to 'error' -----------

class TestStartupRecovery:
    def test_orphaned_jobs_reset_on_backend_restart(self, mongo, user_with_creds):
        """Insert a job stuck in 'running', restart backend, verify it becomes 'error'."""
        uid = user_with_creds["id"]
        job_id = str(uuid.uuid4())
        mongo.sync_jobs.insert_one({
            "id": job_id, "user_id": uid,
            "state": "running", "progress": 42,
            "stage": "indexing", "message": "Pretend the pod just got killed…",
            "counts": {}, "error": None,
            "started_at": _now_iso(), "updated_at": _now_iso(),
            "ended_at": None,
        })
        # Restart backend supervisor service
        subprocess.run(["sudo", "supervisorctl", "restart", "backend"],
                       check=False, capture_output=True, timeout=30)
        # Wait for backend to come back up
        for _ in range(30):
            try:
                r = requests.get(f"{API}/auth/me",
                                 headers={"Authorization": f"Bearer {user_with_creds['token']}"},
                                 timeout=5)
                if r.status_code in (200, 401, 403):
                    break
            except Exception:
                pass
            time.sleep(1)
        # Give the startup index hook a moment to run
        time.sleep(2)
        doc = mongo.sync_jobs.find_one({"id": job_id})
        assert doc is not None
        assert doc["state"] == "error", f"Orphaned job not reset, state={doc['state']}"
        assert doc.get("ended_at") is not None
        assert "restart" in (doc.get("error") or "").lower()
