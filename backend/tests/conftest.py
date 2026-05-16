"""Shared pytest config for backend tests.

Motor's AsyncIOMotorClient (created in server.py at import time) binds lazily
to the first event loop it sees. Once bound, calls from any other loop raise
"attached to a different loop". To allow multiple test modules to call into
Motor-backed coroutines, we pre-create a single session-wide loop, install it
as the current loop, and monkey-patch asyncio.new_event_loop so test code that
calls `asyncio.new_event_loop()` (test_sync_jobs.py does this) gets the same
loop back instead of creating a fresh one.
"""
import asyncio

_SHARED_LOOP = asyncio.new_event_loop()
asyncio.set_event_loop(_SHARED_LOOP)


def _patched_new_event_loop():  # noqa: D401
    return _SHARED_LOOP


asyncio.new_event_loop = _patched_new_event_loop
