# MAILSENSE — Yandex Mail AI Dashboard

A local-first dashboard that parses your Yandex mailbox, learns your writing style, and drafts replies in your voice (in the same language as the incoming email). **Drafts are saved to your Yandex Drafts folder — emails are never sent automatically. You send them from Yandex Mail when you're ready.**

---

## What this app does

1. **Sign in** with your Yandex email + an App Password.
2. **Sync mailbox** → fetches your last 250 inbox + 250 sent emails, groups them into **threads** (one row per conversation).
3. **Analyze style** → reads your last 60 sent emails and learns your tone, formality, greetings, sign-offs, common phrases.
4. **Generate draft** on any thread → AI writes a reply in the same language as the incoming email, using your style, with full thread context + recent conversations with the same person and same company.
5. **Proofread, edit, regenerate** the draft in the app. Tell the AI to "make it shorter", "more formal", "add a question about pricing" — it'll rewrite.
6. **Save to Yandex Drafts** → uploads the final version to your real Yandex Drafts folder via IMAP. You then send it from Yandex Mail manually.
7. **Companies extracted** automatically from email domains. Download as CSV.

Nothing leaves your computer except: (a) IMAP traffic to Yandex (same as any mail client), and (b) email content sent to OpenAI GPT-5.2 — *only* when you click "Analyze style" or "Generate / Regenerate draft".

---

# Part 1 — Installing everything (one-time setup)

Choose your section below. Skip the other one.

## 🪟 Windows setup

### Step 1. Install Git
1. Open https://git-scm.com/download/win in your browser.
2. Click **"64-bit Git for Windows Setup"** — it downloads.
3. Open the downloaded `.exe` file. Click **Next** on every screen (default options are fine). Click **Install**.
4. When done, click **Finish**.

### Step 2. Install Python 3.11
1. Open https://www.python.org/downloads/windows/
2. Click the big yellow **"Download Python 3.11.x"** button (any 3.11 version).
3. Open the downloaded `.exe` file.
4. **⚠️ IMPORTANT**: On the first screen, check the box **"Add python.exe to PATH"** at the bottom. Then click **"Install Now"**.
5. When done, click **Close**.
6. To verify: press `Win + R`, type `cmd`, press Enter. In the black window type `python --version` and press Enter. You should see `Python 3.11.x`.

### Step 3. Install Node.js (includes npm)
1. Open https://nodejs.org/en/download
2. Click **"Windows Installer (.msi)"** — choose **64-bit**.
3. Open the `.msi` file. Click **Next** on every screen. Click **Install**.
4. When done, click **Finish**.
5. Verify: open a new `cmd` window (close the old one first). Type `node --version` — should show `v20.x` or higher.

### Step 4. Install Yarn (the package manager we use)
1. In `cmd` type: `npm install --global yarn` and press Enter.
2. Verify: `yarn --version` — should show `1.22.x`.

### Step 5. Install MongoDB Community
1. Open https://www.mongodb.com/try/download/community
2. Make sure: **Version = latest current**, **Platform = Windows x64**, **Package = msi**. Click **Download**.
3. Open the `.msi`. Click **Next**, accept the license, click **Next**.
4. Choose **"Complete"** setup type.
5. Leave **"Run service as Network Service user"** checked. Click **Next**.
6. Leave **"Install MongoDB Compass"** checked (it's a nice GUI to view your data — optional but recommended). Click **Next**.
7. Click **Install**. Wait. Click **Finish**.
8. MongoDB now runs automatically in the background every time your computer starts. No need to start it manually.

### Step 6. Install VS Code (a code editor — to view/edit files easily)
1. Open https://code.visualstudio.com/download
2. Click **"Windows"** to download.
3. Open the installer. Click Next on every screen. Click Install. Finish.

---

## 🍎 Mac setup

### Step 1. Install Homebrew (the easiest way to install dev tools on Mac)
1. Open **Terminal** (press `Cmd + Space`, type "Terminal", press Enter).
2. Paste this and press Enter:
   ```
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```
3. You may be asked for your Mac password — type it (the password won't show as you type, that's normal). Press Enter.
4. Wait until you see "Installation successful!". Follow any "Next steps" instructions it prints (usually 2 lines of commands to copy and paste).

### Step 2. Install everything else with one command
In Terminal, paste this and press Enter:
```
brew install git python@3.11 node yarn mongodb-community
```
Wait until it finishes (a few minutes).

### Step 3. Start MongoDB
```
brew services start mongodb-community
```
This makes MongoDB run automatically every time you log in to your Mac.

### Step 4. Install VS Code (optional code editor)
```
brew install --cask visual-studio-code
```

---

# Part 2 — Getting the project on your computer

### Step 1. Pick a folder for your projects
- **Windows**: open `File Explorer`, go to your `Documents` folder, right-click in empty space → **New** → **Folder** → name it `projects`.
- **Mac**: open `Finder`, go to `Documents`, right-click → **New Folder** → name it `projects`.

### Step 2. Open a terminal inside that folder
- **Windows**: open the `projects` folder. Click in the address bar at the top, delete what's there, type `cmd`, press Enter. A black command window opens already inside the folder.
- **Mac**: open Terminal. Type `cd ~/Documents/projects` and press Enter.

### Step 3. Clone the project (or copy the files manually)
If you have a Git repo URL:
```
git clone <YOUR_REPO_URL> mailsense
cd mailsense
```
If you don't have a Git repo, just **copy the entire `app` folder** (with `backend` and `frontend` subfolders inside) into your `projects` folder and rename it to `mailsense`. Then in the terminal:
- **Windows**: `cd mailsense`
- **Mac**: `cd mailsense`

---

# Part 3 — First-time configuration

You only do this once.

### Step 1. Backend setup (terminal stays in the project folder)

**Windows:**
```
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
pip install emergentintegrations --extra-index-url https://d33sy5i8bnduwe.cloudfront.net/simple/
```

**Mac:**
```
cd backend
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install emergentintegrations --extra-index-url https://d33sy5i8bnduwe.cloudfront.net/simple/
```

Wait until you see all packages installed.

### Step 2. Check the backend `.env` file
1. Inside the `backend` folder there's a file called `.env`. Open it with VS Code (or Notepad / TextEdit).
2. It should look like this:
   ```
   MONGO_URL="mongodb://localhost:27017"
   DB_NAME="mailsense"
   CORS_ORIGINS="http://localhost:3000"
   EMERGENT_LLM_KEY=sk-emergent-350F23a2a0e3dE76e2
   JWT_SECRET=<some-random-string>
   FERNET_KEY=<some-base64-string>
   ```
3. If `MONGO_URL` says `mongodb://localhost:27017` and `DB_NAME` says anything (e.g. `mailsense` or `test_database`), you're fine. Save and close.
   - **⚠️ DO NOT change `FERNET_KEY` after you've signed in once** — it's used to decrypt your saved Yandex password. Changing it would lock you out and you'd have to sign in again.

### Step 3. Frontend setup
Open a **second** terminal window (keep the first one open for the backend).
- **Windows**: same way as before — open the project folder in File Explorer, type `cmd` in the address bar.
- **Mac**: `Cmd + N` in Terminal for a new window. Type `cd ~/Documents/projects/mailsense`.

Then:
```
cd frontend
yarn install
```
Wait a few minutes — this installs everything the React frontend needs.

### Step 4. Check the frontend `.env` file
1. Inside `frontend` folder, open `.env`.
2. Change the URL to point to your local backend:
   ```
   REACT_APP_BACKEND_URL=http://localhost:8001
   ```
3. Save and close.

---

# Part 4 — Running the app every day

You'll always have **two terminal windows open** while using the app — one for backend, one for frontend.

### Terminal 1 — start the backend
**Windows:**
```
cd <path>\mailsense\backend
venv\Scripts\activate
uvicorn server:app --reload --host 0.0.0.0 --port 8001
```

**Mac:**
```
cd ~/Documents/projects/mailsense/backend
source venv/bin/activate
uvicorn server:app --reload --host 0.0.0.0 --port 8001
```

You should see:
```
INFO:     Uvicorn running on http://0.0.0.0:8001
INFO:     Application startup complete.
```
Leave this window open.

### Terminal 2 — start the frontend
**Windows:**
```
cd <path>\mailsense\frontend
yarn start
```

**Mac:**
```
cd ~/Documents/projects/mailsense/frontend
yarn start
```

Wait about 30 seconds. Your browser will automatically open `http://localhost:3000`. If it doesn't, open that URL manually.

**That's it. The app is running.**

When you're done for the day: in each terminal press `Ctrl + C` to stop. MongoDB keeps running in the background, that's fine.

---

# Part 5 — Generating your Yandex App Password

You can't sign in with your regular Yandex password if you have 2-step verification on. You need an **App Password**.

1. Open https://id.yandex.com/security/app-passwords in a browser. Log in to your Yandex account if asked.
2. Click **"Add app password"** (or "Create new password").
3. From the dropdown, pick **"Mail"** as the service.
4. Give it a name like `MAILSENSE` so you remember.
5. Click **"Create"**.
6. Yandex shows you a 16-character password like `abcd efgh ijkl mnop`. **Copy it now — it shows only once.**
7. Paste it (without spaces, or with spaces — both work) into the MAILSENSE login page.

> If sign-in fails: also check that IMAP is **enabled** in Yandex Mail settings → "Mail clients" → tick "From the imap.yandex.com server via IMAP".

---

# Part 6 — Using the dashboard (every button explained)

### The sign-in page
- Two fields: **Yandex email** (e.g. `you@yandex.com`) + **App password**.
- Click **"Sign in"**.
- If wrong → red error appears. Recheck your app password.
- If right → you're taken to the Dashboard.

### Dashboard (the home page)
- **5 boxes at top** show: Total emails | Threads | Inbox | Outbox | Drafts.
- **Top-right buttons:**
  - **🔄 Sync mailbox** — click this **first**. Downloads your last 250 inbox + 250 sent emails. Takes 30 seconds to 2 minutes depending on email size. You'll see a green success message when done.
  - **✨ Analyze style** — click this **after sync**. Sends your last 60 sent emails to GPT-5.2 to learn how you write. Takes about 10–15 seconds.
- Below: **Writing style card** (shows what the AI learned) + **Language distribution chart**.

### Mailbox page (left-sidebar icon: Inbox)
- **Two tabs at top: Inbox / Outbox**.
- Search box.
- Left side: list of **threads** (each row = one conversation, not one email).
- Click a thread → right side shows all messages in chronological order. Click each message to expand its full body.
- **Top-right button: ✨ Generate draft**. Disabled on outbox threads (nothing to reply to).
- Click it → goes to the Drafts page with the new draft selected.

### Drafts page (left-sidebar icon: pencil-square)
- Left: list of all generated drafts.
- Right: the editable draft.
  - **To** (read-only).
  - **Subject** — editable.
  - **Body** — editable. Edit anything you want.
  - **Tell AI what to change** (optional) — type things like *"make it shorter"*, *"more formal"*, *"in Russian"*, *"ask about delivery date"*.
- **Bottom buttons:**
  - **🔄 Regenerate** — runs the AI again. Uses your typed feedback (if any) + current body. Replaces the body with a new version. You can regenerate as many times as you want.
  - **💾 Save edits** — saves your manual edits inside the app only (so you can come back to it).
  - **☁️ Save to Yandex Drafts** — uploads your current draft to your real Yandex Drafts folder. Use this when you're happy with the draft. Open Yandex Mail in any browser → Drafts folder → it's there. Click Send in Yandex when you're ready to actually send it.
  - **🗑 Delete** — deletes the draft from the app (doesn't affect Yandex).

### Companies page (left-sidebar icon: building)
- Big table of every company / domain it found in your mailbox.
- Columns: Company name, Domain, Contacts (names + emails), Email count, Last seen.
- Search box.
- **Top-right button: ⬇ Export CSV** — instant download.

### Settings page (left-sidebar icon: gear)
- Shows what Yandex account you're signed in as.
- Sign out button.
- Link to manage your Yandex app passwords.

### Bottom-left sidebar (always visible)
- **🗑 Reset all data** button — wipes all synced emails, threads, drafts, companies, and the learned style. Useful when testing with different accounts or starting fresh. Has a checkbox: *"Also forget Yandex credentials"* (full wipe + auto sign-out).
- Below: your Yandex email + **logout** icon.

### Typical day-to-day flow
1. Open the app (`localhost:3000`) → sign in.
2. Click **Sync mailbox** (only if you want fresh emails).
3. Open **Mailbox** → click a thread → click **Generate draft**.
4. On the Drafts page → proofread → tweak text directly or type a regenerate hint → click **Regenerate** if needed.
5. Click **Save to Yandex Drafts**.
6. Open Yandex Mail in any browser → Drafts folder → review → Send.

---

# Part 7 — Troubleshooting

### "Invalid Yandex email or app password"
- Triple-check the app password (use the one from id.yandex.com/security/app-passwords, **not** your regular Yandex password).
- Check that IMAP is enabled in Yandex Mail settings.
- If you have 2-step verification, you **must** use an app password.

### Backend terminal shows red errors / won't start
- Make sure MongoDB is running.
  - **Windows**: open Task Manager → Services tab → find `MongoDB`. It should say "Running".
  - **Mac**: in terminal type `brew services list` → MongoDB should say "started".
- Make sure you activated the virtualenv (`venv\Scripts\activate` or `source venv/bin/activate`) before running uvicorn.
- Check the `.env` file exists in `backend/` and has all the lines listed in Part 3 Step 2.

### Frontend says "Network Error" when I click Sync
- Backend terminal must show `Application startup complete` — if not, restart it.
- Frontend's `REACT_APP_BACKEND_URL` must be `http://localhost:8001` (Part 3 Step 4).
- After changing `.env`, you must stop the frontend (`Ctrl + C`) and run `yarn start` again.

### "Sync failed" with an IMAP error
- Yandex sometimes rate-limits if you sync too often. Wait 5 minutes and try again.
- Re-check IMAP is enabled.

### "Draft regenerate / generate" takes long
- GPT-5.2 takes ~5–15 seconds per draft. The button shows a spinner. Be patient.

### Want to start fresh
- Click **Reset all data** in the sidebar (with the checkbox checked) → logs you out and clears everything.

### Want to delete the whole database
- **Windows**: open MongoDB Compass, find the `mailsense` (or `test_database`) database, click trash icon.
- **Mac**: in terminal: `mongosh` → `use mailsense` → `db.dropDatabase()` → `exit`.

---

## Project structure
```
mailsense/
├── backend/
│   ├── server.py          ← all the API code
│   ├── requirements.txt   ← Python packages
│   └── .env               ← secrets & config (don't share this file)
├── frontend/
│   ├── src/               ← React code
│   ├── package.json       ← Node packages
│   └── .env               ← frontend config
└── README.md              ← this file
```

## API endpoints (reference)
All endpoints are prefixed with `/api`:
- `POST /api/auth/yandex-login` — sign in with Yandex email + app password
- `GET /api/auth/me` — current user
- `POST /api/mailbox/sync` — fetch & parse mailbox
- `GET /api/threads`, `GET /api/threads/{id}` — list / detail
- `POST /api/style/analyze`, `GET /api/style` — style profile
- `POST /api/drafts/generate` — generate from a thread
- `POST /api/drafts/{id}/regenerate` — re-do with feedback
- `PUT /api/drafts/{id}` — save manual edits
- `POST /api/drafts/{id}/save-to-yandex` — upload to Yandex Drafts folder
- `GET /api/companies`, `GET /api/companies/export.csv?token=...`
- `POST /api/reset` — wipe all local data
- `GET /api/stats` — KPIs for dashboard

## License
Personal use. Built with FastAPI + React + MongoDB + OpenAI GPT-5.2.
