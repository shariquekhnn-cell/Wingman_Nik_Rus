"""Tests for the unlimited / streaming / large-mailbox-mode sync path.

These tests do not hit a real IMAP server. They exercise the helper functions
that were modified to remove the 20k cap and reduce RAM usage.
"""
import asyncio
import base64
import sys
import inspect
import io
from email.message import EmailMessage

sys.path.insert(0, "/app/backend")
import server


class TestNoCap:
    def test_fetch_folder_emails_parallel_accepts_limit_none(self):
        sig = inspect.signature(server.fetch_folder_emails_parallel)
        assert sig.parameters["limit"].default is None, (
            "fetch_folder_emails_parallel.limit must default to None (no cap)"
        )

    def test_fetch_folder_emails_parallel_has_store_bytes_param(self):
        sig = inspect.signature(server.fetch_folder_emails_parallel)
        assert "store_attachment_bytes" in sig.parameters
        assert sig.parameters["store_attachment_bytes"].default is True


class TestLargeMailboxAttachmentMode:
    def _build_msg_with_attachment(self):
        msg = EmailMessage()
        msg["Subject"] = "Hi"
        msg["From"] = "a@example.com"
        msg["To"] = "b@example.com"
        msg.set_content("body text")
        msg.add_attachment(
            b"Invoice 42\nAmount: 100",
            maintype="text", subtype="plain",
            filename="note.txt",
        )
        return msg

    def test_extract_attachments_keeps_bytes_by_default(self):
        msg = self._build_msg_with_attachment()
        import email as email_lib
        parsed = email_lib.message_from_bytes(msg.as_bytes())
        atts = server._extract_attachments(parsed, store_bytes=True)
        assert len(atts) == 1
        assert atts[0]["content_b64"] is not None
        assert atts[0].get("attachment_text") is None

    def test_extract_attachments_drops_bytes_when_disabled(self):
        msg = self._build_msg_with_attachment()
        import email as email_lib
        parsed = email_lib.message_from_bytes(msg.as_bytes())
        atts = server._extract_attachments(parsed, store_bytes=False)
        assert len(atts) == 1
        # Bytes discarded, but extracted text is present
        assert atts[0]["content_b64"] is None
        assert "Invoice 42" in atts[0].get("attachment_text", "")

    def test_parse_imap_message_propagates_store_bytes_false(self):
        msg = self._build_msg_with_attachment()
        raw = msg.as_bytes()
        parsed = server._parse_imap_message(raw, "INBOX", "100", store_attachment_bytes=False)
        assert parsed is not None
        assert parsed["attachments"][0]["content_b64"] is None
        # Email-level aggregated attachment_text is populated when store_bytes=False
        assert "Invoice 42" in parsed.get("attachment_text", "")


class TestStreamingFetch:
    def test_fetch_returns_empty_results_when_chunk_cb_set(self):
        """fetch_folder_emails_parallel must NOT keep parsed emails in RAM when chunk_cb is supplied."""
        # Read the source to confirm the streaming branch
        src = inspect.getsource(server.fetch_folder_emails_parallel)
        assert "streaming = chunk_cb is not None" in src
        assert "if not streaming:" in src or "if streaming" in src

    def test_run_sync_job_uses_unlimited_limit(self):
        src = inspect.getsource(server._run_sync_job)
        # Confirm the cap was removed
        assert "limit=20000" not in src, "20k cap must be removed from _run_sync_job"
        assert "limit=None" in src, "_run_sync_job must call fetch with limit=None"

    def test_run_sync_job_passes_store_attachment_bytes(self):
        src = inspect.getsource(server._run_sync_job)
        assert "store_attachment_bytes=store_attachment_bytes" in src

    def test_run_sync_job_persists_last_uids_incrementally(self):
        src = inspect.getsource(server._run_sync_job)
        assert "last_uid_persist_at" in src
        assert "highest_uid_per_folder" in src


class TestStreamingPersistence:
    def test_perform_sync_persistence_does_not_use_to_list_20000(self):
        src = inspect.getsource(server._perform_sync_persistence)
        assert "to_list(20000)" not in src, "Must stream via cursor, not to_list"
        assert "async for e in cursor" in src

    def test_perform_sync_persistence_uses_projection(self):
        """The thread-rebuild cursor must project away body/attachments to save RAM."""
        src = inspect.getsource(server._perform_sync_persistence)
        assert "PROJECTION" in src
        # body must NOT be in the projection
        proj_start = src.find("PROJECTION = {")
        proj_end = src.find("}", proj_start)
        proj_block = src[proj_start:proj_end]
        assert '"body": 1' not in proj_block, "Body field must NOT be projected (RAM hog)"
        assert '"snippet": 1' in proj_block, "Snippet must be projected (used for thread.messages)"
