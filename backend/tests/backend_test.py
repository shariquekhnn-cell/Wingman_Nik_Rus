"""Backend API tests for Yandex Mail dashboard."""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'https://mail-style-learner.preview.emergentagent.com').rstrip('/')
API = f"{BASE_URL}/api"

TEST_EMAIL = "test@example.com"
TEST_PASSWORD = "testpass123"


@pytest.fixture(scope="session")
def auth_token():
    # Try login first; if fails, register
    r = requests.post(f"{API}/auth/login", json={"email": TEST_EMAIL, "password": TEST_PASSWORD})
    if r.status_code == 200:
        return r.json()["token"]
    r = requests.post(f"{API}/auth/register", json={"email": TEST_EMAIL, "password": TEST_PASSWORD, "name": "Test User"})
    assert r.status_code == 200, f"Register failed: {r.status_code} {r.text}"
    return r.json()["token"]


@pytest.fixture
def auth_headers(auth_token):
    return {"Authorization": f"Bearer {auth_token}"}


# ---------- Auth Tests ----------
class TestAuth:
    def test_register_new_user(self):
        email = f"test_{uuid.uuid4().hex[:8]}@example.com"
        r = requests.post(f"{API}/auth/register", json={"email": email, "password": "Pass1234!", "name": "Tmp User"})
        assert r.status_code == 200, r.text
        data = r.json()
        assert "token" in data and isinstance(data["token"], str) and len(data["token"]) > 10
        assert data["user"]["email"] == email.lower()
        assert data["user"]["name"] == "Tmp User"
        assert data["user"]["imap_connected"] is False

    def test_register_duplicate_returns_400(self, auth_token):
        # Existing test user
        r = requests.post(f"{API}/auth/register", json={"email": TEST_EMAIL, "password": TEST_PASSWORD, "name": "x"})
        assert r.status_code == 400

    def test_login_success(self, auth_token):
        r = requests.post(f"{API}/auth/login", json={"email": TEST_EMAIL, "password": TEST_PASSWORD})
        assert r.status_code == 200
        data = r.json()
        assert "token" in data
        assert data["user"]["email"] == TEST_EMAIL

    def test_login_bad_password(self):
        r = requests.post(f"{API}/auth/login", json={"email": TEST_EMAIL, "password": "wrong"})
        assert r.status_code == 401

    def test_me_requires_token(self):
        r = requests.get(f"{API}/auth/me")
        assert r.status_code in (401, 403)

    def test_me_with_token(self, auth_headers):
        r = requests.get(f"{API}/auth/me", headers=auth_headers)
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == TEST_EMAIL
        assert "id" in data

    def test_me_with_bad_token(self):
        r = requests.get(f"{API}/auth/me", headers={"Authorization": "Bearer invalid.token.here"})
        assert r.status_code == 401


# ---------- Protected Endpoints No Token ----------
class TestProtected:
    @pytest.mark.parametrize("endpoint,method", [
        ("/stats", "GET"),
        ("/emails", "GET"),
        ("/drafts", "GET"),
        ("/companies", "GET"),
        ("/style", "GET"),
        ("/style/analyze", "POST"),
        ("/mailbox/sync", "POST"),
        ("/imap/connect", "POST"),
    ])
    def test_no_token_returns_401(self, endpoint, method):
        r = requests.request(method, f"{API}{endpoint}", json={})
        assert r.status_code in (401, 403), f"{endpoint} returned {r.status_code}"


# ---------- IMAP Connect ----------
class TestImapConnect:
    def test_imap_connect_fake_creds(self, auth_headers):
        r = requests.post(f"{API}/imap/connect", headers=auth_headers,
                          json={"yandex_email": "fake_user_doesnotexist@yandex.com", "app_password": "wrongpasswordfake"})
        assert r.status_code == 400
        detail = r.json().get("detail", "")
        assert "IMAP login failed" in detail


# ---------- Stats, Emails, Drafts, Companies ----------
class TestReadEndpoints:
    def test_stats_returns_counts(self, auth_headers):
        r = requests.get(f"{API}/stats", headers=auth_headers)
        assert r.status_code == 200
        data = r.json()
        for k in ["total_emails", "inbox", "outbox", "drafts", "companies", "languages"]:
            assert k in data
        assert isinstance(data["languages"], list)

    def test_emails_list(self, auth_headers):
        r = requests.get(f"{API}/emails", headers=auth_headers)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_drafts_list(self, auth_headers):
        r = requests.get(f"{API}/drafts", headers=auth_headers)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_companies_list(self, auth_headers):
        r = requests.get(f"{API}/companies", headers=auth_headers)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_companies_csv_export(self, auth_token):
        r = requests.get(f"{API}/companies/export.csv", params={"token": auth_token})
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        text = r.text
        # header row
        assert "Company" in text and "Domain" in text and "Email Count" in text

    def test_companies_csv_bad_token(self):
        r = requests.get(f"{API}/companies/export.csv", params={"token": "bad"})
        assert r.status_code == 401

    def test_style_get(self, auth_headers):
        r = requests.get(f"{API}/style", headers=auth_headers)
        assert r.status_code == 200
        assert isinstance(r.json(), dict)


# ---------- Drafts generate (404 since no synced emails) ----------
class TestDraftGenerate:
    def test_generate_draft_404_for_missing_email(self, auth_headers):
        r = requests.post(f"{API}/drafts/generate", headers=auth_headers,
                          json={"email_id": "nonexistent-id-12345"})
        assert r.status_code == 404

    def test_get_email_404(self, auth_headers):
        r = requests.get(f"{API}/emails/nonexistent-id", headers=auth_headers)
        assert r.status_code == 404


# ---------- Style analyze (may have 0 samples) ----------
class TestStyleAnalyze:
    def test_style_analyze_zero_samples(self, auth_headers):
        # User has no synced sent emails, should return reasonable response
        r = requests.post(f"{API}/style/analyze", headers=auth_headers)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)
        # Should include samples key
        assert "samples" in data
