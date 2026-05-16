"""Tests for new background sync-job + polling pattern.

Covers:
- POST /api/mailbox/sync (queue job, idempotent, 400 when not connected)
- GET /api/mailbox/sync/status/{job_id} (200 / 404)
- GET /api/mailbox/sync/active (latest active or {})
- Backend startup: orphaned queued/running jobs reset to 'error'
"""
import os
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
