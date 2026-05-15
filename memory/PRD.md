# MAILSENSE — Yandex Mail AI Dashboard

## Original Problem Statement
Build a complete dashboard that:
1. Parses entire Yandex mailbox (inbox + outbox)
2. Understands mail context and learns user's writing style
3. Generates draft replies on demand
4. Stores companies extracted from emails (CSV downloadable)
5. Never sends — only writes drafts for proofreading, after full mailbox + style analysis
6. Drafts in the same language as the incoming mail / ongoing conversation
7. Button for every action on the dashboard

## User Choices (locked-in)
- **Mail provider access**: Yandex IMAP/SMTP with App Password
- **LLM**: OpenAI GPT-5.2 via Emergent Universal LLM Key
- **Sync scope**: last 250 inbox + 250 sent = 500 emails
- **Auth model**: Multi-user JWT (email + password)
- **Draft destination**: saved back to Yandex "Drafts" folder via IMAP APPEND

## Architecture
- **Backend**: FastAPI + MongoDB (motor), JWT auth, bcrypt passwords, Fernet-encrypted IMAP creds, `imaplib` for Yandex IMAP, `emergentintegrations.LlmChat` for GPT-5.2, `langdetect` for language pre-detection.
- **Frontend**: React 19 + React Router 7 + Tailwind (Swiss/High-Contrast design), shadcn primitives, sonner toasts, lucide icons. Routes: `/login`, `/register`, `/`, `/inbox`, `/drafts`, `/companies`, `/settings`.

## What's Been Implemented — 2026-02
- ✅ Auth: register/login/me with JWT, bcrypt hashing
- ✅ IMAP connect/disconnect with encrypted password storage
- ✅ `POST /api/mailbox/sync` — parses INBOX + Sent (last 500), language detection, company extraction by domain
- ✅ `POST /api/style/analyze` — GPT-5.2 produces JSON style profile (tone, formality, greeting/signoff, common phrases, etc.)
- ✅ `POST /api/drafts/generate` — generates reply in same language using user's learned style
- ✅ Draft CRUD: list, get, update, delete
- ✅ `POST /api/drafts/{id}/save-to-yandex` — IMAP APPEND to Drafts folder with `\Draft` flag
- ✅ Companies: list + CSV export (`/api/companies/export.csv?token=…`)
- ✅ Stats endpoint with language distribution
- ✅ Frontend: Swiss-design dashboard with KPIs, master-detail inbox, draft proofreading view, companies table, settings/IMAP card
- ✅ 26/26 backend tests passing

## Prioritized Backlog
### P1
- Incremental sync (UPSERT by message_id instead of delete+reinsert)
- Localized Drafts folder detection (use `\Drafts` flag via LIST)
- Pagination & virtualised email list for very large mailboxes

### P2
- Modularise `server.py` into `auth.py`, `mailbox.py`, `drafts.py`, `companies.py`
- Rate-limit LLM endpoints; cache style profile age
- Migrate to FastAPI `lifespan` handler
- Short-lived signed URL for CSV export instead of JWT-in-query
- Refresh-token / token revocation
- Send emails (currently disabled by design — keep as toggle?)
- Folder picker (Archive, custom labels)

## Next Action Items
- User connects their real Yandex account (Settings → Yandex App Password) and runs first sync
- Tune style-analysis prompt based on user feedback after first drafts
