# Receivables — Phase 1

Upload receipt photos → an AI agent reads them → you review → weekly (Sunday–Saturday)
spend reports by category. Two roles: **User** (uploads, reviews, sees own reports) and
**Admin** (creates accounts, sees any user's weekly totals — read-only, no receipts).

## Architecture (strict n-tier)

```
frontend/ (React + TypeScript + Material UI)
  pages → components → api/client.ts (only HTTP caller) → api/types.ts
                         │  /api (Vite proxy in dev)
backend/
  routers/        HTTP only: parse request, call a service, shape response
  services/       use cases & business rules (raise domain errors, know nothing of HTTP)
    users.py            sign-in, password change, admin user management
    receipt_workflow.py upload → agent → review → confirm / retry / delete
    receipts.py         receipt state changes (shared by workflow AND agent nodes)
    reports.py          weekly report assembly
  repositories/   the ONLY place SQLAlchemy queries run
  agents/         LangGraph pipeline: extract → validate → categorize → [pause for review] → save
  llm/            provider-agnostic model factory + prompts (+ offline mock)
  models.py, db.py      ORM tables + one shared engine  → PostgreSQL (pg8000 driver)
  storage.py            receipt images on disk (swap for S3 later)
  security.py, money.py, config.py, errors.py   cross-cutting
```

**Timesheets** (separate tab): users log hours per day for a Sunday–Saturday week. Hours beyond
40 in the week are overtime (`app/hours.py`; `TIMESHEET_WEEKLY_REGULAR_HOURS`). An optional daily
limit (`TIMESHEET_DAILY_REGULAR_HOURS`) exists for states that have one; leave it empty otherwise.

*Pay rates* are requested by the user and **approved by the admin** (Approvals tab). Only approved
rates are used for pay, and a user can't submit hours until they have one.

*Submitting:* a week can be submitted in batches (e.g. Mon–Wed, then Thu–Fri). Each submission
takes the days logged since the last one plus screenshots of the approved timesheet, locks those
days and **freezes hours, rates and pay** — the admin approves that exact amount and it never
changes afterwards. A later batch's overtime counts the hours already submitted that week. Within a
week the admin decides submissions oldest first; sending one back also sends back the later ones
still waiting in that week (their overtime depended on it). Admins see weekly totals for everything,
but never daily entries or notes.

**Receipt reading:** photos are shrunk (1600px) before the AI reads them; the original is stored.
One AI call reads the receipt *and* categorises each item (a second call happens only for items it
left uncategorised). Uploads join a queue and are read one at a time, in order; if the server
restarts, unfinished receipts resume automatically.

**Sign-in security:** changing your password signs you out on your other devices (this one stays
signed in); an admin password reset or disabling an account signs that user out everywhere at once.
Five wrong passwords for one account within 15 minutes block that account for the rest of the window
(even the right password is refused); twenty failures from one IP block that IP. Unknown emails are
counted the same way, so the lock never reveals which accounts exist. Failed attempts store the
email only as a hash. Limits are in `.env` (`LOGIN_*`); behind Cloudflare Tunnel set
`TRUST_CF_CONNECTING_IP=true` so the limit applies per visitor rather than to the tunnel.

**Activity log** (admin → Activity): who signed in and what they did, per day — stored in the
app's own database, counts only (no passwords or receipt content).

**Submitting receipts:** until a week is submitted, the user can edit, delete and re-upload its
receipts. "Submit week" on the weekly report sends the confirmed receipts to the admin and locks
them; the admin can open submitted receipts (photo + details) read-only, never unsubmitted ones.

**Database changes (Alembic):** the app runs `alembic upgrade head` on every start, so the schema
always matches `app/models.py`. A database created before Alembic is detected and adopted
automatically the first time (one log line). To change the schema:
```powershell
cd backend; .venv\Scripts\activate
# 1. edit app/models.py   2. draft a migration and READ it before using it:
alembic revision --autogenerate -m "add xyz"
alembic upgrade head        # or just restart the app
alembic current             # which version the database is at
alembic downgrade -1        # undo the last migration
```
Upgrading to this version moves each user's existing (self-entered) pay rates to *requested*: the
admin approves them once under Approvals. Already-submitted timesheets keep their frozen pay.

Design rules: AI only reads images and picks categories; **all arithmetic is deterministic code**.
Money is integer cents. Tax/tip are folded into each item's category proportionally, so
category totals equal what was paid. Only **confirmed** receipts count in reports.

## One-time setup (Windows)

### 1. PostgreSQL database
Create an **empty** database just for this app (pgAdmin, or psql: `CREATE DATABASE "ReportingDB";`).
Don't reuse a database that already has `users`/`receipts`/`line_items` tables.
Tables are created automatically on first start (Alembic migrations).

### 2. Backend
```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```
Edit `backend\.env`: set `JWT_SECRET` (generate with
`python -c "import secrets; print(secrets.token_urlsafe(48))"`), `ADMIN_EMAIL`,
`ADMIN_PASSWORD`, and the `POSTGRES_*` lines. The password is written as-is
(no URL encoding); wrap it in single quotes if it contains `#` or spaces.
On startup the log prints `Database: postgresql+pg8000://user:***@host:port/db` — check it.

> **Snapdragon / ARM laptop note:** if `pip install` fails building a package, install the
> **x64 build of Python 3.12** from python.org (runs under Windows' emulation) and retry —
> every package then has a prebuilt wheel.

### 3. AI model (pick one)
- **Free, local:** install Ollama from ollama.com, then `ollama pull qwen2.5vl:7b`
  (or `qwen2.5vl:3b` — faster, less accurate). Keep `LLM_PROVIDER=ollama`.
- **Free tier, cloud:** `LLM_PROVIDER=google_genai`, `LLM_MODEL=<a Gemini Flash model id>`,
  `GOOGLE_API_KEY=...`. Note: free-tier data may be used by Google.
- **No AI (try the app first):** `LLM_PROVIDER=mock` returns a sample receipt.

### 4. Frontend
```powershell
cd frontend
npm install
```

## Run
Two terminals:
```powershell
# terminal 1
cd backend; .venv\Scripts\activate; uvicorn app.main:app --reload --port 8000
# terminal 2
cd frontend; npm run dev
```
Open http://localhost:5173 → sign in as the admin → **Create user** → sign out → sign in as
that user (you'll be asked to set a new password) → **Upload**.

API docs: http://localhost:8000/docs

## Tests
```powershell
cd backend
pytest                       # fast, throwaway SQLite, mock AI
$env:TEST_DATABASE_URL="postgresql+pg8000://postgres:PASS@localhost:5432/receipts_test"; pytest
```
The PostgreSQL run **drops and recreates tables** — always point it at a separate `receipts_test` database.

## Switching AI providers later
Change `LLM_PROVIDER` / `LLM_MODEL` in `.env` and install that provider's package
(listed, commented, in `requirements.txt`). No code changes. Before switching, measure:
```powershell
python -m scripts.eval_providers --images C:\path\to\receipts --labels C:\path\to\labels.json
```

## Known Phase 1 limits (planned for Phase 2)
- Runs on your PC only; cloud deployment + HTTPS for access from anywhere is Phase 2.
- No HEIC (iPhone) or PDF receipts; images on local disk.
- Receipt reading runs in-process, one at a time (a restart resumes unfinished receipts).
- The month overview's pay figure splits overtime by day, so for a week that crosses a month
  boundary the pay shown per month can differ slightly from the weekly figure (weekly is exact).
- LangGraph review checkpoints use a small SQLite file (`backend/data/checkpoints.db`).
