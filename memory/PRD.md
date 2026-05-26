# MAILSENSE — Yandex Mail AI Dashboard

## Original Problem Statement
Build a complete dashboard that:
1. Parses entire Yandex mailbox (inbox + outbox)
2. Understands mail context, learns user's writing style
3. Generates draft replies
4. Stores companies extracted from emails (CSV downloadable)
5. Never sends — only writes drafts for proofreading
6. Drafts in the same language as incoming mail / ongoing conversation
7. Button for every action

## User Choices
- IMAP/SMTP with Yandex App Password
- GPT-5.2 via Emergent Universal LLM Key
- 250 inbox + 250 sent (then grouped into threads)
- **Single-step Yandex login** (no register/account page)
- Save drafts to Yandex "Drafts" folder via IMAP APPEND
- Thread grouping with 3-level AI context (current thread + same person + same company/domain)
- Style learning from 60 sent emails
- Regenerate button with user feedback
- Reset-all-data button (optional credential wipe)
- Local-first: README + step-by-step Windows/Mac setup, no Docker

## Architecture
- **Backend**: FastAPI + MongoDB (motor) + JWT session token + Fernet-encrypted Yandex password + `imaplib` for Yandex IMAP + `langdetect` + `emergentintegrations.LlmChat` (GPT-5.2)
- **Frontend**: React 19 + React Router 7 + Tailwind (Swiss design) + sonner + lucide

## What's Implemented (current state)
- ✅ `POST /api/auth/yandex-login` — single-step IMAP auth, upserts user, returns JWT
- ✅ `GET /api/auth/me`
- ✅ `POST /api/reset` (with optional credential wipe)
- ✅ `POST /api/mailbox/sync` — 250+250, with thread grouping by (normalized subject + other party)
- ✅ `GET /api/threads`, `GET /api/threads/{id}` — thread list & detail (chronological messages)
- ✅ `POST /api/style/analyze` — 60-sample style learning via GPT-5.2
- ✅ `POST /api/drafts/generate` — full thread context + recent person threads + recent company-domain threads
- ✅ `POST /api/drafts/{id}/regenerate` — accepts user feedback + current body, replaces draft
- ✅ `PUT /api/drafts/{id}` — manual edits
- ✅ `POST /api/drafts/{id}/save-to-yandex` — UTF-8 / RFC 2047 headers, In-Reply-To, References, Date with localtime, Message-ID
- ✅ `GET /api/companies` + CSV export (JWT-in-query)
- ✅ `GET /api/stats` (includes thread count)
- ✅ Frontend: Login (Yandex-only), Dashboard with KPIs + welcome banner, Mailbox (threads list + master-detail with collapsible messages), Drafts (proofread + regenerate + save-to-yandex), Companies (search + CSV), Settings (signed-in status + sign out), Sidebar with Reset modal + logout
- ✅ Local times across UI (browser-local via `Date.toLocaleString`)
- ✅ README.md — full Windows + Mac beginner step-by-step
- ✅ 28/28 backend tests passing (iteration 2)
- ✅ **2026-02 — Background sync job + polling** — `/api/mailbox/sync` no longer blocks the HTTP connection; it queues an async task and returns a `job_id` immediately. New endpoints `GET /api/mailbox/sync/status/{job_id}` and `GET /api/mailbox/sync/active` let the frontend poll every 3s. Dashboard shows a live progress card with percentage + stage message + counts. On page refresh, polling auto-resumes. Backend startup resets orphaned `queued/running` jobs to `error`. **Resolves the 3m48s gateway timeout for 15k+ email mailboxes.** All 41/41 tests pass (13 new + 28 regression).
- ✅ **2026-02 — Streaming inserts + chunk-level progress** — `fetch_folder_emails_parallel` now accepts `progress_cb(done,total)` and `chunk_cb(parsed_chunk)`. The sync job streams each parallel-fetch chunk directly into `db.emails` via `asyncio.run_coroutine_threadsafe`, and updates job progress after every chunk (e.g. "Fetching inbox · 2400/15000"). **Fixes progress bar freezing at 15% for 5-10 min on large mailboxes.** If the worker dies mid-sync, already-fetched emails are persisted (resume via `last_uids` dedup). 43/43 tests pass.
- ✅ **2026-02 — Fine-grained IMAP fetch + hang protection (v2 of streaming fix)** — User reported sync STILL stuck at "Fetching inbox · 0/10016". Root cause: parallel chunks were ~2500 UIDs each, so each worker had to fetch 2500 emails before reporting back. Refactored to use **many small chunks of 200 UIDs**, with progress emitted **every 50 emails** from inside `_bulk_fetch_uids`. Also added **IMAP socket timeout (90s)** to detect hung connections, **reduced parallelism 4 → 2** (Yandex throttles aggressive concurrency), **throttled DB progress writes** to ~1.5s, made progress callbacks **fire-and-forget** (no longer block IMAP threads). Frontend now polls `/stats` every 6s so KPI tiles tick up live, and handles 404 polling gracefully (after backend restart).
- ✅ **2026-02 — Attachment reading (PDF / DOCX / XLSX / TXT / images via OCR)** — incoming attachments (≤5MB each, ≤12MB aggregate per email) are stored on IMAP fetch as base64 inside `db.emails.attachments`. Text extraction is **on-demand** (lazy, at draft-generation time) and **cached** in `db.emails.attachment_text` so subsequent drafts reuse it. Extractors: `pypdf` (PDF), `python-docx` (DOCX), `openpyxl` (XLSX), built-in decoders (TXT/CSV/MD), `pytesseract` with `eng+rus` (images). CPU-bound extraction runs in `asyncio.to_thread` to keep the event loop free. Extracted text is **silently fed to GPT-5.2** via `_dump_thread_full` (no UI changes). 64/64 tests pass (21 new attachment tests).
- ✅ **2026-02 — Login page redesign** — removed "Control Room"/tagline; added subtle CSS-only animations (staggered logo fade-up + bobbing dot, Ken Burns image, cursor spotlight, focus underlines, button nudge, animated grid + brand-blue blobs to prevent left-pane emptiness). Respects `prefers-reduced-motion`. Zero JS deps added.
- ✅ **2026-02 — Unlimited email sync + RAM-bounded streaming** — User reported the 20k cap was blocking 50k+ mailboxes AND backend was being OOM-killed mid-sync. Lifted the cap (`limit=20000` → `limit=None`) and made the pipeline RAM-bounded: (1) `fetch_folder_emails_parallel` no longer accumulates the `results` list when `chunk_cb` is supplied (saves ~1GB on 50k mailbox), (2) `_perform_sync_persistence` now streams emails via async cursor with field projection (no `body`/`attachments` loaded), heartbeat every 5000 emails, (3) **incremental `last_uids` persistence** every ~500 inserts so backend restarts resume from the exact point, (4) skip `existing_mids` preload on true first sync, (5) **option b for attachments**: when `existing_email_count > 30000`, extract text inline at parse time and discard raw bytes (`store_attachment_bytes=False`) — keeps MongoDB storage bounded for 100k+ mailboxes. All AI/draft functionality unchanged. **78/78 tests pass** (11 new in `test_unlimited_sync.py` + 3 new in `test_streaming_synthetic.py`).
- ✅ **2026-02 — Dead IMAP socket recovery + final last_uids flush** — User reported sync stuck mid-fetch with backend restarting (`bulk fetch error: cannot read from timed out object` spam, then MongoDB connection drop, 502/404). Root cause: when Yandex IMAP times out a long-running session, the local socket dies but `imaplib.uid("FETCH", ...)` keeps returning errors instead of failing fast — burning CPU and eventually killing Mongo. Fix: `_bulk_fetch_uids` now raises `ConnectionError` on socket-dead errors (`timed out`, `EOF`, `abort`, `closed`, `broken pipe`, `reset by peer`), and `_fetch_uid_chunk_isolated` catches it, reconnects up to 3 times with backoff, and retries the same batch. Also added a **final `last_uids` flush** before `_perform_sync_persistence` so the tail of inserts (last 1–499 emails after the previous persist threshold) gets persisted — ensures resume points are exact even on tail-end crashes.
- ✅ **2026-02 — Mongo disk overflow + Cancel Sync** — User reported sync stuck at 23% with 500 errors. Root cause: preview Mongo crashed with "No space left on device" because the 30,000-email attachment-bytes threshold was way too high; even ~2,600 attachment-heavy emails ballooned `db.emails` to 8.4GB and exhausted the container's `/data/db` disk quota. **Fix**: (1) reset preview Mongo, (2) lowered `ATTACHMENT_BYTES_KEEP_THRESHOLD` from 30000 → **500** (configurable via env var), so any meaningful mailbox stores attachment TEXT only (full AI quality, zero bloat), (3) added a **Cancel Sync** flow: new `POST /api/mailbox/sync/cancel/{job_id}` endpoint marks job as `cancelling`, the in-flight progress callback detects it via DB poll and raises `CancelledSync`, the outer handler drains pending inserts + final `last_uids` flush + marks state as `cancelled`. Frontend Dashboard now shows a `Cancel sync` button next to `Sync mailbox` while syncing. Cancellation always preserves already-fetched emails; clicking Sync afterwards resumes from the exact UID.

## Backlog (deferred)
### P1
- Server-side CSV import for Audiences with duplicate prevention (currently client-side only)
- Incremental upsert on sync (by Message-ID) instead of delete+reinsert — preserves thread IDs across syncs
- Cancel-sync button in the progress card UI
- Rate-limit /style/analyze and /drafts/generate

### P2
- Split server.py (~1950 lines) into modules (auth, mailbox, sync_service, drafts, threads, style, companies)
- Heartbeat-based reaper for stale sync jobs (instead of one-shot startup cleanup)
- More frequent _update_job calls inside _perform_sync_persistence to keep polling smooth on huge mailboxes
- Short-lived signed URL for CSV export
- HTTPBearer(auto_error=False) so missing token returns 401 (not 403)
- Migrate to FastAPI lifespan handler
- Encrypted-at-rest body of emails
- Multi-account support (already in DB schema via per-user threading)

## Next Action Items
- User to test the new background sync against their real 15k+ mailbox.
- Then proceed with P1 server-side Audience CSV import.
