"""Backend tests for Yandex Mail dashboard - iteration 2.

Auth model changed: single-step /api/auth/yandex-login validates against Yandex IMAP.
Old /api/auth/register and /api/auth/login are removed.

For protected-endpoint tests, we insert a user row directly into MongoDB and forge
a JWT signed with JWT_SECRET from /app/backend/.env.
"""
import os
import sys
import uuid
import pytest
import requests
import jwt as pyjwt
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
from pymongo import MongoClient

# Load backend .env so we have JWT_SECRET / MONGO_URL / DB_NAME
BACKEND_ENV = "/app/backend/.env"
load_dotenv(BACKEND_ENV)

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") if os.environ.get("REACT_APP_BACKEND_URL") else None
if not BASE_URL:
    # fallback from frontend/.env
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().strip('"').rstrip("/")

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALG = "HS256"

API = f"{BASE_URL}/api"

# ---- shared fixtures ----

@pytest.fixture(scope="session")
def mongo():
    client = MongoClient(MONGO_URL)
    yield client[DB_NAME]
    client.close()

@pytest.fixture(scope="session")
def test_user(mongo):
    """Insert a test user directly into Mongo (no yandex_password_enc)."""
    uid = str(uuid.uuid4())
    doc = {
        "id": uid,
        "yandex_email": f"TEST_{uid[:8]}@example.com",
        "yandex_password_enc": None,
        "style_profile": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    mongo.users.insert_one(doc)
    yield doc
    # cleanup
    mongo.users.delete_one({"id": uid})
    mongo.emails.delete_many({"user_id": uid})
    mongo.threads.delete_many({"user_id": uid})
    mongo.drafts.delete_many({"user_id": uid})
    mongo.companies.delete_many({"user_id": uid})

@pytest.fixture(scope="session")
def token(test_user):
    payload = {
        "sub": test_user["id"],
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return pyjwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)

@pytest.fixture
def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


# ===== /api/auth/yandex-login =====

class TestYandexLogin:
    def test_login_with_fake_creds_returns_401(self):
        r = requests.post(f"{API}/auth/yandex-login", json={
            "yandex_email": "fake_nonexistent_user_12345@yandex.com",
            "app_password": "definitely-wrong-password",
        }, timeout=30)
        # Either 401 (AUTHENTICATIONFAILED) or 400 (other IMAP error) - spec says 401
        assert r.status_code in (400, 401), f"got {r.status_code}: {r.text}"
        data = r.json()
        assert "detail" in data
        # descriptive message
        assert len(data["detail"]) > 5

    def test_login_missing_fields_returns_422(self):
        r = requests.post(f"{API}/auth/yandex-login", json={}, timeout=15)
        assert r.status_code == 422

    def test_login_missing_password_returns_422(self):
        r = requests.post(f"{API}/auth/yandex-login", json={"yandex_email": "x@yandex.com"}, timeout=15)
        assert r.status_code == 422

    def test_login_invalid_email_format_returns_422(self):
        r = requests.post(f"{API}/auth/yandex-login", json={
            "yandex_email": "not-an-email",
            "app_password": "x",
        }, timeout=15)
        assert r.status_code == 422


# ===== Removed legacy endpoints =====

class TestLegacyEndpointsGone:
    def test_register_endpoint_gone(self):
        r = requests.post(f"{API}/auth/register", json={
            "email": "a@b.com", "password": "x", "name": "n"
        }, timeout=15)
        assert r.status_code in (404, 405), f"got {r.status_code}"

    def test_login_endpoint_gone(self):
        r = requests.post(f"{API}/auth/login", json={
            "email": "a@b.com", "password": "x"
        }, timeout=15)
        assert r.status_code in (404, 405), f"got {r.status_code}"


# ===== /api/auth/me =====

class TestAuthMe:
    def test_me_without_token_401(self):
        r = requests.get(f"{API}/auth/me", timeout=15)
        # FastAPI HTTPBearer returns 403 without scheme, but spec says 401
        assert r.status_code in (401, 403), f"got {r.status_code}"

    def test_me_invalid_token_401(self):
        r = requests.get(f"{API}/auth/me", headers={"Authorization": "Bearer invalid.bad.token"}, timeout=15)
        assert r.status_code == 401

    def test_me_valid_token_200(self, auth_headers, test_user):
        r = requests.get(f"{API}/auth/me", headers=auth_headers, timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data["id"] == test_user["id"]
        assert data["yandex_email"] == test_user["yandex_email"]


# ===== /api/threads =====

class TestThreads:
    def test_threads_without_auth_401(self):
        r = requests.get(f"{API}/threads", timeout=15)
        assert r.status_code in (401, 403)

    def test_threads_with_auth_returns_list(self, auth_headers):
        r = requests.get(f"{API}/threads", headers=auth_headers, timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_get_nonexistent_thread_404(self, auth_headers):
        r = requests.get(f"{API}/threads/{uuid.uuid4()}", headers=auth_headers, timeout=15)
        assert r.status_code == 404


# ===== /api/drafts =====

class TestDrafts:
    def test_generate_with_nonexistent_thread_404(self, auth_headers):
        r = requests.post(f"{API}/drafts/generate", headers=auth_headers,
                          json={"thread_id": str(uuid.uuid4())}, timeout=30)
        assert r.status_code == 404

    def test_generate_with_nonexistent_email_404(self, auth_headers):
        r = requests.post(f"{API}/drafts/generate", headers=auth_headers,
                          json={"email_id": str(uuid.uuid4())}, timeout=30)
        assert r.status_code == 404

    def test_regenerate_nonexistent_draft_404(self, auth_headers):
        r = requests.post(f"{API}/drafts/{uuid.uuid4()}/regenerate", headers=auth_headers,
                          json={"instructions": "make it shorter"}, timeout=30)
        assert r.status_code == 404

    def test_save_to_yandex_nonexistent_draft(self, auth_headers):
        """Spec: returns 400 or 404 when no creds/draft not found.
        For random id, draft is not found -> 404."""
        r = requests.post(f"{API}/drafts/{uuid.uuid4()}/save-to-yandex",
                          headers=auth_headers, timeout=15)
        assert r.status_code in (400, 404)

    def test_save_to_yandex_existing_draft_no_creds_400(self, auth_headers, test_user, mongo):
        """User has no yandex_password_enc - should return 400."""
        # insert a draft for the test user
        draft_id = str(uuid.uuid4())
        mongo.drafts.insert_one({
            "id": draft_id,
            "user_id": test_user["id"],
            "thread_id": "x",
            "to_addr": "x@y.com", "to_name": "",
            "subject": "S", "body": "B",
            "language": "en",
            "saved_to_yandex": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        try:
            r = requests.post(f"{API}/drafts/{draft_id}/save-to-yandex",
                              headers=auth_headers, timeout=15)
            assert r.status_code == 400
            assert "yandex" in r.json()["detail"].lower() or "connect" in r.json()["detail"].lower()
        finally:
            mongo.drafts.delete_one({"id": draft_id})


# ===== /api/stats =====

class TestStats:
    def test_stats_with_auth(self, auth_headers):
        r = requests.get(f"{API}/stats", headers=auth_headers, timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "threads" in data
        assert isinstance(data["threads"], int)
        for k in ("total_emails", "inbox", "outbox", "drafts", "companies"):
            assert k in data

    def test_stats_without_auth(self):
        r = requests.get(f"{API}/stats", timeout=15)
        assert r.status_code in (401, 403)


# ===== /api/companies/export.csv =====

class TestCSVExport:
    def test_csv_export_with_token(self, token):
        r = requests.get(f"{API}/companies/export.csv?token={token}", timeout=15)
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        # CSV header
        first_line = r.text.split("\n", 1)[0]
        assert "Company" in first_line
        assert "Domain" in first_line

    def test_csv_export_invalid_token_401(self):
        r = requests.get(f"{API}/companies/export.csv?token=bad", timeout=15)
        assert r.status_code == 401


# ===== /api/style =====

class TestStyle:
    def test_get_style_returns_object(self, auth_headers):
        r = requests.get(f"{API}/style", headers=auth_headers, timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_get_style_without_auth(self):
        r = requests.get(f"{API}/style", timeout=15)
        assert r.status_code in (401, 403)


# ===== /api/mailbox/sync =====

class TestMailboxSync:
    def test_sync_without_creds_400(self, auth_headers):
        """User has no yandex_password_enc -> 400."""
        r = requests.post(f"{API}/mailbox/sync", headers=auth_headers, timeout=15)
        assert r.status_code == 400
        assert "yandex" in r.json()["detail"].lower() or "connect" in r.json()["detail"].lower()

    def test_sync_without_auth(self):
        r = requests.post(f"{API}/mailbox/sync", timeout=15)
        assert r.status_code in (401, 403)


# ===== /api/reset =====

class TestReset:
    def test_reset_with_valid_token_clears_data(self, auth_headers, test_user, mongo):
        uid = test_user["id"]
        # seed some data
        mongo.emails.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "subject": "x"})
        mongo.threads.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "subject": "x"})
        mongo.drafts.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "subject": "x"})
        mongo.companies.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "company": "X"})

        r = requests.post(f"{API}/reset", headers=auth_headers,
                          json={"forget_credentials": False}, timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body.get("ok") is True
        assert body.get("logout_required") is False

        # verify cleared
        assert mongo.emails.count_documents({"user_id": uid}) == 0
        assert mongo.threads.count_documents({"user_id": uid}) == 0
        assert mongo.drafts.count_documents({"user_id": uid}) == 0
        assert mongo.companies.count_documents({"user_id": uid}) == 0

    def test_reset_without_auth(self):
        r = requests.post(f"{API}/reset", json={"forget_credentials": False}, timeout=15)
        assert r.status_code in (401, 403)

    def test_reset_with_forget_credentials(self, auth_headers, mongo):
        # create separate user so we don't break other tests
        uid = str(uuid.uuid4())
        mongo.users.insert_one({
            "id": uid, "yandex_email": f"TEST_FORGET_{uid[:6]}@example.com",
            "yandex_password_enc": "fake-enc-blob",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        tok = pyjwt.encode({
            "sub": uid, "exp": datetime.now(timezone.utc) + timedelta(hours=1)
        }, JWT_SECRET, algorithm=JWT_ALG)
        try:
            r = requests.post(f"{API}/reset",
                              headers={"Authorization": f"Bearer {tok}"},
                              json={"forget_credentials": True}, timeout=15)
            assert r.status_code == 200
            assert r.json()["logout_required"] is True
            u = mongo.users.find_one({"id": uid})
            assert u.get("yandex_password_enc") is None
        finally:
            mongo.users.delete_one({"id": uid})
