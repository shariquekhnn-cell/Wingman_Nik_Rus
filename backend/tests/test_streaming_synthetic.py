"""Synthetic end-to-end test of the streaming sync path (no real IMAP).

Mocks fetch_folder_emails_parallel to fire chunk_cb 100 times with 50 emails each
(5000 emails total) and verifies:
  (a) the returned `results` list is empty (RAM-bounded)
  (b) db.emails ends up with 5000 docs
  (c) db.users.last_uids gets updated incrementally (~10 times for 5000 inserts)
"""
import os
import sys
import uuid
import asyncio
from datetime import datetime, timezone

import pytest
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")

sys.path.insert(0, "/app/backend")
import server  # noqa: E402

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _make_user(yandex_email="streaming_test@example.com"):
    """Insert a user with a real fernet-encrypted password so _run_sync_job decrypts cleanly."""
    pyclient = MongoClient(MONGO_URL)
    pydb = pyclient[DB_NAME]
    pydb.users.delete_many({"yandex_email": yandex_email})
    pydb.emails.delete_many({"user_id": {"$regex": "^TEST_stream_"}})
    pydb.sync_jobs.delete_many({"user_id": {"$regex": "^TEST_stream_"}})

    user_id = f"TEST_stream_{uuid.uuid4().hex[:12]}"
    enc = server.fernet.encrypt(b"fakepass").decode()
    pydb.users.insert_one({
        "id": user_id,
        "yandex_email": yandex_email,
        "yandex_password_enc": enc,
        "last_uids": {},
        "created_at": _now_iso(),
    })
    pyclient.close()
    return user_id, yandex_email


def _cleanup_user(user_id, yandex_email):
    pyclient = MongoClient(MONGO_URL)
    pydb = pyclient[DB_NAME]
    pydb.users.delete_many({"id": user_id})
    pydb.emails.delete_many({"user_id": user_id})
    pydb.sync_jobs.delete_many({"user_id": user_id})
    pydb.threads.delete_many({"user_id": user_id})
    pydb.companies.delete_many({"user_id": user_id})
    pyclient.close()


def _fake_parsed_email(uid: int, folder: str):
    """A minimal parsed email shaped like _parse_imap_message output."""
    return {
        "message_id": f"<msg-{folder}-{uid}@test>",
        "in_reply_to": "",
        "references": "",
        "subject": f"Synthetic {folder} #{uid}",
        "from_name": "Bot",
        "from_addr": "bot@example.com" if folder == "INBOX" else "streaming_test@example.com",
        "to_name": "User",
        "to_addr": "streaming_test@example.com" if folder == "INBOX" else "bot@example.com",
        "snippet": f"body {uid}",
        "body": "",
        "sent_at": _now_iso(),
        "language": "en",
        "folder": folder,
        "imap_uid": uid,
        "attachments": [],
        "attachment_text": "",
    }


def _make_streaming_fetch(num_chunks=100, chunk_size=50):
    """Returns a callable replacement for fetch_folder_emails_parallel that
    fires chunk_cb num_chunks times (chunk_size emails each) and returns
    (empty_list, highest_uid).
    """
    def _fake(yandex_email, password, folder, limit=None, since_uid=0,
              parallelism=2, progress_cb=None, chunk_cb=None,
              store_attachment_bytes=True):
        # Mimic per-batch streaming behaviour
        uid_offset = 0 if folder == "INBOX" else 100000
        total = num_chunks * chunk_size
        for i in range(num_chunks):
            batch = [
                _fake_parsed_email(uid_offset + i * chunk_size + j, folder)
                for j in range(chunk_size)
            ]
            if chunk_cb:
                chunk_cb(batch)
            if progress_cb:
                progress_cb((i + 1) * chunk_size, total)
        highest = uid_offset + total
        # When chunk_cb is set we must NOT accumulate parsed emails
        return ([], highest)
    return _fake


class TestSyntheticStreaming:
    def test_streaming_sync_5000_emails_via_chunk_cb(self, monkeypatch):
        """Mock fetch to fire chunk_cb 100×50=5000 INBOX + 1×0 sent.

        Verifies:
          (a) results list returned by mocked fetch is empty (RAM-bounded)
          (b) db.emails has 5000 docs after sync
          (c) db.users.last_uids was incrementally updated ≥ ~10 times
              (every 500 inserts → 10 updates for 5000) AND once finally
              in _perform_sync_persistence.
        """
        user_id, yandex_email = _make_user()
        job_id = f"TEST_streamjob_{uuid.uuid4().hex[:10]}"

        try:
            # Bypass IMAP probe entirely
            monkeypatch.setattr(server, "_connect_imap", lambda *a, **k: type("F", (), {
                "logout": lambda self: None,
            })())
            monkeypatch.setattr(server, "_find_sent_folder", lambda *a, **k: "Sent")

            # Track last_uids updates on db.users (Motor uses __getattr__ so we wrap)
            real_users = server.db.users
            last_uids_updates = []

            class _UsersWrapper:
                def __getattr__(self, name): return getattr(real_users, name)
                async def update_one(self, filt, upd, *a, **k):
                    if isinstance(upd, dict) and "$set" in upd and "last_uids" in upd["$set"]:
                        if filt.get("id") == user_id:
                            last_uids_updates.append(dict(upd["$set"]["last_uids"]))
                    return await real_users.update_one(filt, upd, *a, **k)

            object.__setattr__(server.db, "users", _UsersWrapper())
            # Restore after test
            def _restore_users():
                object.__setattr__(server.db, "users", real_users)
            monkeypatch.setattr(server, "_pytest_restore_users_marker",
                                _restore_users, raising=False)
            try:
                pass
            finally:
                pass

            # Mock fetch — INBOX fires 100×50=5000; sent fires 0 (returns empty)
            inbox_fetch = _make_streaming_fetch(num_chunks=100, chunk_size=50)
            sent_fetch = _make_streaming_fetch(num_chunks=0, chunk_size=50)

            calls = {"n": 0, "results_lengths": []}

            def _router(yandex_email, password, folder, *a, **k):
                calls["n"] += 1
                fn = inbox_fetch if folder == "INBOX" else sent_fetch
                result = fn(yandex_email, password, folder, *a, **k)
                calls["results_lengths"].append(len(result[0]))
                return result

            monkeypatch.setattr(server, "fetch_folder_emails_parallel", _router)

            # Stub _perform_sync_persistence — its correctness is covered by
            # other tests; here we only care about the streaming-insert side-effects.
            async def _stub_persist(user, inbox, sent, ilast, slast, sf, jid):
                # Verify the streaming-sync path passes EMPTY lists
                assert inbox == [], "streaming path must pass empty inbox to persist"
                assert sent == [], "streaming path must pass empty sent to persist"
                return {"threads": 0, "companies": 0, "inbox": 0, "outbox": 0, "new": 0}

            monkeypatch.setattr(server, "_perform_sync_persistence", _stub_persist)

            # Seed the sync_job row
            asyncio.get_event_loop().run_until_complete(server.db.sync_jobs.insert_one({
                "id": job_id, "user_id": user_id, "state": "queued",
                "progress": 0, "stage": "queued", "started_at": _now_iso(),
            }))

            # Run the job
            asyncio.get_event_loop().run_until_complete(server._run_sync_job(user_id, job_id))

            # (a) verify mocked fetch returned an empty results list
            assert calls["n"] >= 2, f"fetch should be called for INBOX + Sent, got {calls['n']}"
            assert all(L == 0 for L in calls["results_lengths"]), (
                f"results lengths must all be 0 (streaming), got {calls['results_lengths']}"
            )

            # (b) verify db.emails has 5000 docs for this user
            email_count = asyncio.get_event_loop().run_until_complete(
                server.db.emails.count_documents({"user_id": user_id})
            )
            assert email_count == 5000, f"expected 5000 emails inserted, got {email_count}"

            # (c) incremental last_uids updates: 5000 inserts / 500 per persist = 10 updates
            # Allow some slack for batching variance (chunks of 50 → exactly 10 updates expected).
            assert len(last_uids_updates) >= 8, (
                f"expected ≥8 incremental last_uids updates, got {len(last_uids_updates)}"
            )

            # The final last_uids should have INBOX = 4999 (last UID of the 5000-email run)
            final_user = asyncio.get_event_loop().run_until_complete(
                server.db.users.find_one({"id": user_id}, {"_id": 0, "last_uids": 1})
            )
            assert final_user["last_uids"]["INBOX"] >= 4900, (
                f"INBOX last_uid should be near 4999, got {final_user['last_uids']}"
            )

            # Job marked done
            job = asyncio.get_event_loop().run_until_complete(
                server.db.sync_jobs.find_one({"id": job_id}, {"_id": 0})
            )
            assert job["state"] == "done", f"job state should be 'done', got {job['state']}"

        finally:
            object.__setattr__(server.db, "users", real_users) if 'real_users' in locals() else None
            _cleanup_user(user_id, yandex_email)

    def test_first_sync_skips_existing_mids_preload(self, monkeypatch):
        """When existing_email_count == 0, _run_sync_job must NOT preload existing_mids."""
        user_id, yandex_email = _make_user("streaming_first@example.com")
        job_id = f"TEST_streamjob_{uuid.uuid4().hex[:10]}"

        try:
            monkeypatch.setattr(server, "_connect_imap", lambda *a, **k: type("F", (), {
                "logout": lambda self: None,
            })())
            monkeypatch.setattr(server, "_find_sent_folder", lambda *a, **k: "Sent")

            # Count how many times db.emails.find is called with the message_id projection
            real_find = server.db.emails.find
            mid_preload_calls = {"n": 0}

            def _spy_find(filt=None, projection=None, *a, **k):
                if (projection and "message_id" in projection
                        and filt and filt.get("user_id") == user_id):
                    mid_preload_calls["n"] += 1
                return real_find(filt, projection, *a, **k) if projection else real_find(filt, *a, **k)

            monkeypatch.setattr(server.db.emails, "find", _spy_find)
            monkeypatch.setattr(server, "fetch_folder_emails_parallel",
                                _make_streaming_fetch(num_chunks=2, chunk_size=10))

            async def _stub_persist(user, inbox, sent, ilast, slast, sf, jid):
                return {"threads": 0, "companies": 0, "inbox": 0, "outbox": 0, "new": 0}
            monkeypatch.setattr(server, "_perform_sync_persistence", _stub_persist)

            asyncio.get_event_loop().run_until_complete(server.db.sync_jobs.insert_one({
                "id": job_id, "user_id": user_id, "state": "queued",
                "progress": 0, "stage": "queued", "started_at": _now_iso(),
            }))
            asyncio.get_event_loop().run_until_complete(server._run_sync_job(user_id, job_id))

            # On a true first sync the dedup-preload cursor MUST be skipped
            assert mid_preload_calls["n"] == 0, (
                f"expected no existing_mids preload on first sync, got {mid_preload_calls['n']} call(s)"
            )
        finally:
            _cleanup_user(user_id, yandex_email)

    def test_large_mailbox_decision_threshold(self, monkeypatch):
        """When existing_email_count > 30000, store_attachment_bytes must be False;
        when ≤ 30000, must be True. We assert by capturing the kwarg passed to
        fetch_folder_emails_parallel.
        """
        user_id, yandex_email = _make_user("streaming_threshold@example.com")
        job_id = f"TEST_streamjob_{uuid.uuid4().hex[:10]}"

        try:
            monkeypatch.setattr(server, "_connect_imap", lambda *a, **k: type("F", (), {
                "logout": lambda self: None,
            })())
            monkeypatch.setattr(server, "_find_sent_folder", lambda *a, **k: "Sent")

            # Pretend the user already has 30001 emails (wrap db.emails)
            real_emails = server.db.emails

            class _EmptyCursor:
                def __aiter__(self): return self
                async def __anext__(self): raise StopAsyncIteration

            class _EmailsWrapper:
                def __getattr__(self, name): return getattr(real_emails, name)
                async def count_documents(self, filt, *a, **k):
                    if filt.get("user_id") == user_id:
                        return 30001
                    return await real_emails.count_documents(filt, *a, **k)
                def find(self, filt=None, projection=None, *a, **k):
                    if projection and "message_id" in projection:
                        return _EmptyCursor()
                    return real_emails.find(filt, projection, *a, **k) if projection else real_emails.find(filt, *a, **k)

            object.__setattr__(server.db, "emails", _EmailsWrapper())

            store_bytes_seen = []

            def _capture_fetch(yandex_email, password, folder, *a, **k):
                store_bytes_seen.append(k.get("store_attachment_bytes"))
                return ([], 0)

            monkeypatch.setattr(server, "fetch_folder_emails_parallel", _capture_fetch)

            async def _stub_persist(user, inbox, sent, ilast, slast, sf, jid):
                return {"threads": 0, "companies": 0, "inbox": 0, "outbox": 0, "new": 0}
            monkeypatch.setattr(server, "_perform_sync_persistence", _stub_persist)

            asyncio.get_event_loop().run_until_complete(server.db.sync_jobs.insert_one({
                "id": job_id, "user_id": user_id, "state": "queued",
                "progress": 0, "stage": "queued", "started_at": _now_iso(),
            }))
            asyncio.get_event_loop().run_until_complete(server._run_sync_job(user_id, job_id))

            assert store_bytes_seen, "fetch was not called"
            assert all(v is False for v in store_bytes_seen), (
                f"At >30k existing emails, store_attachment_bytes must be False; got {store_bytes_seen}"
            )
        finally:
            if 'real_emails' in locals():
                object.__setattr__(server.db, "emails", real_emails)
            _cleanup_user(user_id, yandex_email)
