# Hourwisely — technical notes

Detailed design, security and operations notes. For an overview and quick start, see the
[README](../README.md).

Upload receipt photos → an AI agent reads them → you review → weekly (Sunday–Saturday)
spend reports by category. Three roles: **User** (uploads, reviews, sees own reports), **Admin**
(manages users, approvals, sees any user's totals — read-only, no unsubmitted receipts) and one
**Super admin** (everything an admin does, plus managing admins, deleting accounts and the full audit trail).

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
  policy/         billing rules: field registry, resolution, periods, engine, dry run (pure; no HTTP)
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
still waiting in that week (their overtime depended on it). On screen, admins see weekly totals but
not daily entries or notes. The **timesheet download** (employee → Timesheets → Download, by month or
week) is a ZIP with each day's hours and notes, submission totals and pay, and the screenshots; every
download is recorded in the Activity log.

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
`TRUST_CF_CONNECTING_IP=true` and `TRUSTED_PROXY_NETWORKS` (cloudflared's address or network) so the
limit applies per visitor rather than to the tunnel. The header is ignored on requests from anywhere
else, and the startup log says which source the app uses. A password reset by an admin (or
`scripts.recover_owner reset-password`) also clears that account's failed attempts, noted in the audit
entry, so the new temporary password works at once.

**Advances** (money an employee takes ahead of time: salary, travel, accommodation, expenses, other):
the employee requests one from Overview (or an admin records one already given); an admin approves or
rejects it, marks it paid (date, method, reference), then records repayments (e.g. deducted from pay)
until the balance is zero, when it becomes *settled* automatically. Overview shows an **Advance paid**
card (total paid, outstanding, repaid) and the list; admins manage everything under **Advances**.
Every step is in the Activity log; new requests can email admins (Notifications).

**Submission emails** (super admin → Notifications): the super admin chooses, per admin (including
themselves), who is emailed when an employee submits a timesheet and/or expenses. Off for everyone by
default; changes are audited; deactivated admins are never emailed. Emails use the `SMTP_*` settings
and link to the review page when `APP_BASE_URL` is set. Sending happens after the employee's request
completes and never blocks or fails a submission.

**Activity log** (admin → Activity): who signed in and what they did, per day — stored in the
app's own database, counts only (no passwords or receipt content). Account management actions are
not here; they are in the audit trail.

**Clients, assignments and policies** (Phase 2; brief in [phase2-policy-brief.md](phase2-policy-brief.md)):
- **Parties** (Billing → Clients and assignments) are clients and vendors; `parent_party_id` links a
  vendor chain (followed from Phase 3). **Assignments** link an employee to a party with start/end
  dates; one person may have overlapping assignments. Both are company tables with row-level security
  (migration 0018). Time entries are linked to assignments in Phase 3.
- **Day type:** each timesheet day is `work`, `holiday` or `time_off` (one type per day for now). It
  affects billing only: pay counts every minute as before (D-18). Approvers see totals by type.
- **Company time zone** (`companies.time_zone`, Admin → Company): every policy date uses it.
- **Policies** (Admin → Policies): the fields, their types, defaults and allowed levels are in
  `app/policy/fields.py`. Resolution (`app/policy/resolve.py`) goes platform default → company →
  client → assignment; the most specific level that sets a field wins, and every result names the
  source and version id of each level. Each level is one versioned set (`policy_versions`, migration
  0019): versions are immutable (database triggers), start on `effective_from` (today or later; only a
  level's first version may start in the past), and a later version replaces any not yet started.
  The engine (`app/policy/engine.py`, `periods.py`) works in minutes and cents and rounds half-up once
  per line. Only the owner edits the company level; admins edit clients and assignments; regular users
  can't read policies. Every change is audited.
- **Dry run:** before saving, the preview shows which dates change on open items (an assignment's
  billing period that ended in the last `OPEN_ITEM_DAYS` = 120 days with approved hours). A save
  refuses (409) if any level that fed the preview got a new version since.
- **Times from the database:** PostgreSQL returns times in the session's time zone, SQLite returns
  them naive. Always pass them through `app.timeutil.as_utc()` before taking a date.

**Roles and account management** (rules in `backend/app/permissions.py`, enforced on every route):

| Action | Owner | Admin | User |
|---|---|---|---|
| Create users and admins | ✓ | ✓ | |
| Edit a user's name and email | ✓ | ✓ | |
| Edit another admin's name / email | ✓ / ✓ | ✓ / — | |
| Deactivate / reactivate users and other admins | ✓ | ✓ | |
| Issue a temporary password: users / admins (an admin's is emailed to them only) | ✓ / ✓ | ✓ / ✓ | |
| Delete (deactivated) users and admins | ✓ | | |
| Company settings (name, logo, colour, sender name); notification settings | ✓ | | |
| Audit trail: actions on users / on admins + new-admin alerts | ✓ / ✓ | ✓ / — | |
| Change own password (needs the current one) | ✓ | ✓ | ✓ |

When a regular admin creates, renames, resets, deactivates or reactivates another admin, the owner
is emailed (no opt-out).

- **A company's owner account** (formerly "super admin") can't be changed through the app at all — not
  its role, email, status or password (except its own password change). The database allows one owner
  per company. **Development only** (`APP_ENV=development`): at startup the `ADMIN_EMAIL` account becomes
  the default company's (Kalven's) owner if it has none. In production that never happens: owners are
  created only with `scripts.companies` or `scripts.recover_owner reassign`. Recovery is a server-only script: `python -m scripts.recover_owner reset-password --company kalven`
  or `… reassign --company kalven --email someone@example.com` (transfers ownership), or
  `… update --company kalven --name "Full Name" --email new@example.com` (the same owner's own name/email). Both email the
  owner a temporary password when one is issued (never typed or shown), so they need SMTP set up.
- **Platform admins** run the platform and belong to no company. They are managed only with
  `python -m scripts.platform_admin create|reset-password|list`; there is no web sign-in for them yet.
- **Creating a company** (server only, needs SMTP):
  `python -m scripts.companies create --name "Acme Inc" --slug acme --owner-email jo@acme.com --owner-name "Jo Smith" --by you@platform.com`.
  It creates the company and its owner, and emails the owner a temporary password; `--by` must be an
  active platform admin and is recorded in the new company's audit trail. `python -m scripts.companies list`
  shows every company and its owner.
- **Company settings** (owner only, Admin → Company): display name, logo, primary colour and email
  sender name. The logo must be PNG, JPG or WEBP (never SVG); it is re-saved as a PNG of at most 512px,
  stored under `UPLOAD_DIR/companies/<id>/`, and shown in the app bar with "Powered by Hourwisely".
  The colour must keep white text readable (contrast at least 3:1) and applies inside the signed-in
  app only. Emails go out as "<sender name> via Hourwisely" (the company name when no sender name is set).
  The product's own logo files are in `brand/`; the ones the app uses are copied to `frontend/public/brand/`.
- **Landing-page leads** (Book a demo, Ask us anything) belong to no company. The app's restricted
  login may only **insert** them (migration 0017): reading, changing or deleting leads needs the admin
  login. The per-network limit (`LEAD_MAX_PER_IP_PER_HOUR`) keeps an HMAC of the visitor's IP in
  `lead_rate_limits`, never the IP itself, and deletes it after 24 hours; the key is `IP_HASH_SECRET`
  (empty = derived from `JWT_SECRET`; set your own in production). Behind Cloudflare the limit is only
  per-visitor once `TRUST_CF_CONNECTING_IP` is set correctly (P4-06).
- **Uploaded files** live under their company in `UPLOAD_DIR`:
  `companies/<id>/users/<user id>/receipts/…`, `…/timesheets/<week>/…` and `companies/<id>/logo-….png`.
  The database stores the path relative to `UPLOAD_DIR` (never an absolute path), so the folder can move.
  Migration 0015 copied older files into this layout and left the old `UPLOAD_DIR/<user id>/` folders in
  place (the startup log lists them): delete those by hand once you've checked the app shows receipts.
- **Temporary passwords** (new accounts, resets) are generated by the system, expire after
  `TEMP_PASSWORD_HOURS` (default 72) and must be replaced at first sign-in. A regular user's is shown
  once to the admin who issued it. An admin's is **emailed to that admin only**, never shown — so
  without SMTP, creating an admin or resetting one is refused. The stored copy of that email loses
  the password as soon as it is sent (or given up).
- **Deactivate** is the normal way to remove access (history stays in reports). **Delete** (super
  admin) works only on deactivated accounts, needs the email typed to confirm, and permanently removes
  the account with all its receipts, timesheets and files.
- **Audit trail** (admin → Audit): append-only — the database itself refuses edits and deletions.
  Who did what to whom and which fields changed (never passwords). Entries keep emails as text, so
  they survive account deletion. Admins see actions on regular users; actions on admins, the super
  admin and the recovery script are visible to the super admin only.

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

**Two logins.** `POSTGRES_USER` is the admin login (owns the tables; used for migrations and the
server scripts). The running app connects as a separate restricted login, `APP_DB_USER`, which can
only read and write rows — so PostgreSQL row-level security applies to it and a bug can't drop or
alter tables. Set it up with the migrate step, on the admin login (it creates the login if missing,
migrates, grants and checks row-level security):
```powershell
cd backend
.venv\Scripts\python -m scripts.migrate
```
It reads `APP_DB_USER` / `APP_DB_PASSWORD` from `backend\.env`. The login's password is set **only
when the login is created**; later runs keep it (`--reset-app-password` sets it on purpose). The
password is sent as a SCRAM-SHA-256 verifier, never as plain text. Rights: read and write rows on every
table, except the leads tables, which stay as migration 0017 left them (the app may only *add* a lead).
Default privileges name the admin login itself, so future migrations need no new grants.
`python -m scripts.db_bootstrap --check` re-checks without changing anything.

**Older setups:** the manual SQL this section used to list (`GRANT ... ON ALL TABLES` after the
migrations) also gave the app login SELECT/UPDATE/DELETE on `leads`, undoing migration 0017. Running
`python -m scripts.migrate` (or `db_bootstrap`) once puts the leads rights back to insert-only.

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
On startup the log prints `Database: postgresql+pg8000://user:***@host:port/db (app login: …, migrations: …)`
— check it: the app login should be `APP_DB_USER`, not `postgres`.
`APP_ENV` is required: exactly `production`, `demo` or `development` (missing, blank or anything else
refuses to start). `demo` follows every production rule (startup guards, API docs off, HSTS, no
migrations at startup) and adds the demo rules below. On your own laptop set `APP_ENV=development`. Tools that create or wipe data (the seed
script) refuse to run otherwise. The log prints `Environment: …` at startup.

**Demo data** (development or demo, never production): `python -m scripts.seed` adds two fictional companies beside Kalven —
Northwind Staffing (owner, admin, 5 employees) and Bluepeak Consulting (owner, admin, 6 employees) — with
8 weeks of timesheets, receipts and advances in every status, sample (clearly marked) images, and edge
cases (overtime, a 0-hour week, a deactivated employee, one who must still choose a password). Every
seeded account uses the password the script prints (in `APP_ENV=demo`: `DEMO_PASSWORD` from the
settings, never printed, so the public demo's password is not in the code); all addresses are
`.example`, so no email can go out. `python -m scripts.seed --reset` deletes the two companies and recreates them; Kalven is never touched.

**Demo rules** (`APP_ENV=demo`, the public demo; `app/services/demo_rules.py`):
- `EMAIL_ALLOWLIST` is required (blank refuses to start): email reaches only the listed people.
- Only company owners sign in (checked after the password, so a guesser learns nothing). Every demo
  account uses `DEMO_PASSWORD`; its password and profile can't be changed ("shared demo account").
- Wrong passwords never lock a demo account (one visitor's typos would lock out everyone); the
  per-IP limit still applies.
- The website's forms (Book a demo, Ask us anything, Contact Us, Free Business Assessment) are off:
  the server answers 404 and the pages say so. "Forgot password?" is hidden.
- Every page shows a banner: made-up data, reset every night at `DEMO_RESET_TIME` (America/Chicago).
  The UI learns it from `GET /api/meta` (public: the demo or not, and the reset time, nothing else).
- `python -m scripts.demo_reset --nightly` (the compose `demo-reset` service) seeds an empty demo at
  once, catches up a nightly reset missed while the machine was off (it remembers the last good reset
  in `data/demo-last-reset.txt`), waits for a database that is still starting, and resets every night; a failed reset is retried every 15 minutes, 4 times. The reset is
  not one transaction, so a failure halfway can leave the demo half seeded until a retry works.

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
Open http://localhost:5173 → sign in as the super admin (`ADMIN_EMAIL`) → **Create user** (copy the
temporary password it shows once) → sign out → sign in as that user (you'll be asked to set a new
password) → **Upload**.

API docs: http://localhost:8000/docs

## Pilot: open it to real users with a Cloudflare Quick Tunnel
Users anywhere (US, India) reach the app on your laptop over HTTPS; no router or firewall ports are
opened. A **Quick Tunnel** is free and needs no account, but Cloudflare says it is for *testing*:
the link **changes every time** the tunnel restarts, there is no uptime guarantee, and at most 200
requests at once. For the long-term pilot move to a *named tunnel* (needs a domain on Cloudflare).

**One time**
1. Download `cloudflared-windows-amd64.exe` from
   https://github.com/cloudflare/cloudflared/releases/latest (there is no Windows-ARM build; the
   x64 one runs fine on Snapdragon under Windows' emulation). Rename it `cloudflared.exe`, put it
   in e.g. `C:\Tools\cloudflared\`, and check: `C:\Tools\cloudflared\cloudflared.exe --version`.
2. In `backend\.env` set:
   ```
   SERVE_FRONTEND=true
   TRUST_CF_CONNECTING_IP=true
   TRUSTED_PROXY_NETWORKS=127.0.0.1
   ```
   (The header is believed only on requests from `TRUSTED_PROXY_NETWORKS`, here cloudflared on the
   same machine; the server below also listens on 127.0.0.1 only, so the tunnel is the only way in.)
3. Windows power settings → *When plugged in, put my device to sleep after*: **Never**. Users can
   only reach the app while the laptop is on, awake and online (and Ollama is running).

**Each time you start the pilot**
```powershell
# after any UI change (and the first time)
cd frontend; npm run build

# terminal 1 — the app (no --reload; 127.0.0.1 = not reachable from your network)
cd backend; .venv\Scripts\activate; uvicorn app.main:app --host 127.0.0.1 --port 8000
#   check http://localhost:8000 shows the sign-in page

# terminal 2 — the tunnel
C:\Tools\cloudflared\cloudflared.exe tunnel --url http://127.0.0.1:8000
#   it prints  https://<random-words>.trycloudflare.com  → send that link to your users
```
Stopping either terminal takes the app offline; restarting the tunnel gives a **new** link.
Watch usage under **Admin → Activity**.

## Backups and restore
Every company table has forced row-level security, which applies to the tables' owner too. Where the
admin login is not a superuser (Azure), a plain `pg_dump` stops with an error. Use the script, which
runs with `app.system=on` (`PGOPTIONS`) and `--enable-row-security`, on the admin login:
```powershell
cd backend
.venv\Scripts\python -m scripts.backup dump --out hourwisely.dump
# restore drill: into a separate, EMPTY database (never the live one), then compare row counts
.venv\Scripts\python -m scripts.backup restore --from hourwisely.dump --database hourwisely_drill
.venv\Scripts\python -m scripts.backup compare --database hourwisely_drill
```
`compare` exits with an error if any table's row count differs. Backups are encrypted like the app:
`POSTGRES_SSLMODE` / `POSTGRES_SSLROOTCERT` (`disable` on the laptop; `verify-full` with the server's
CA certificate on Azure) are passed to `pg_dump` as `PGSSLMODE` / `PGSSLROOTCERT`. If `pg_dump` isn't on PATH, set
`PG_BIN_DIR` in `backend\.env` (e.g. `C:\Program Files\PostgreSQLin`).

## Tests
```powershell
cd backend
pytest                       # throwaway SQLite, mock AI — unless backend/.env.test names a test database
```
**Tests never read `backend/.env`.** A test run sets `HOURWISELY_TEST_RUN=1` (passed down to any app
process a test starts), and the settings then come from the environment only, exactly as in CI. On the
laptop, put the test settings in `backend/.env.test` (never committed; a value already in the
environment wins): `TEST_DATABASE_URL` (the admin login on the test database), `APP_DB_USER`,
`APP_DB_PASSWORD`, `APP_ENV=development`, `LLM_PROVIDER=mock`, and `PG_BIN_DIR` if `pg_dump` isn't on
PATH. Instead of `TEST_DATABASE_URL`, `TEST_POSTGRES_DB` plus `POSTGRES_HOST/PORT/USER/PASSWORD` also work.
The run **drops and recreates tables**, so the database name must end in `_test`. Tables are dropped with
the admin login and the app under test connects as `APP_DB_USER`, so that login needs the grants on the
test database too.

**No real database, ever.** In a test run the app refuses to open any database whose name (read from the
parsed address, so `?sslmode=…` can't trip or bypass it) doesn't end in `_test`: `app/db.py` checks every
engine it makes, `alembic/env.py` too, and `tests/conftest.py` checks every SQLAlchemy connection in the
test process as it opens. A test that forgets its fixture now has no database and fails loudly; before,
it quietly used the development database from `backend/.env` (found when CI, with no `.env`, failed).

**In parallel (P6-19).** `pytest` runs 8 workers by default (`backend/pytest.ini`: `-n 8 --dist
loadgroup`), the fastest measured on the 12-core laptop (`-n 4` 16.5 min, `-n 6` 11.5, `-n 8` 10.5,
`-n 12` 11.1; serial 43.8). For one quick file, `pytest -n 0 tests/test_health.py` skips the workers.
Each worker runs on its own database, `<db>_gw<N>_test` (`hourwise_gw0_test`, ...), made when the
worker starts and dropped when it ends (`tests/worker_databases.py`). Before each test it still drops
every table and migrates, on its own database. The new database gets the test database's grants and
settings and the app login's default rights, so the app under test still connects as `APP_DB_USER`.
Server-wide names made by tests (roles, extra databases) get the worker's id too (`per_worker` in
`conftest.py`). The agent harness's tests are marked `xdist_group`, so its long module fixture runs
once, on one worker. Database pools are smaller in tests (`DB_POOL_SIZE` 2 + `DB_MAX_OVERFLOW` 2 per
engine), so 8 workers stay well under PostgreSQL's 100 connections (measured peak: 29).

**One run at a time.** On PostgreSQL a run takes an advisory lock on the test server when it starts
(the main process, once per run, however many workers); a second run started meanwhile stops at once
with "Another test run is already using…". Holding the lock, a run first removes any `*_gw<N>*_test`
databases and roles a crashed run left behind, and at the end it checks it still holds the lock. The
summary prints "run lock: held to the end - OK" and "xdist workers: 8 of 8 started (...) - OK"; a run
that lost its lock or where a worker didn't start fails. After each test the suite waits (up to 10 s)
for any `agent-job-*` thread to finish before the next test drops the tables.

**In CI.** `.github/workflows/backend-tests.yml` runs the full suite on PostgreSQL 17 with `-n auto`
on pull requests to main that are ready for review, on pushes to them, and by hand (Run workflow). A
pull request that changes nothing under `backend/` skips the tests. The job summary shows its runner
minutes. **A draft pull request skips the full suite on purpose** (it would cost about 20 runner minutes
on every push while the work is still moving): before marking a draft ready, start it by hand on the
branch (Actions › Backend tests › Run workflow) and check it passes.

**Password hash strength (P6-19).** `PASSWORD_HASH_ROUNDS` (bcrypt cost) defaults to 12, and the app
refuses to start with anything lower. Only the test suite hashes at a cheap strength (4), set in code
(`app.security.use_test_rounds`, refused outside pytest), because at full strength about half of the
suite's time went to hashing and checking passwords (measured: 48% of the time on five test files). The
seed, `platform_admin` and `recover_owner` scripts always hash at full strength, so no weak hash reaches
development or demo data. A sign-in re-hashes a stored hash made at a lower strength than the setting
(company users and platform admins), best effort, in its own commit after the sign-in is saved: if that
save fails it is rolled back and logged, the sign-in still succeeds, and the next sign-in tries again. A
test fails if any code under `app/`, `scripts/` or `evals/` names `use_test_rounds`. Copying a migrated template database per test, instead of dropping
the tables and migrating, was measured too and saved nothing on the laptop (a copy ≈ 0.9 s, the same as
drop + migrate), so it was not kept.

**Checking progress of a long run.** While pytest runs, `backend/.test-progress.json` is rewritten after
every test (`tests/progress_plugin.py`): tests done out of the total (after `-k`/`-m` filters), percent,
passed / failed / skipped, the IDs of failed tests, the test running now, and an estimated finish time
from the average of the last 25 tests. Read it at any time without stopping the run:
```powershell
Get-Content backend\.test-progress.json
```
`status` is `running`, `finished` or `interrupted`. When the run ends, `backend/.test-durations.json` lists
every test with its run time (setup / call / teardown seconds), slowest first. Both files are git-ignored.
If the laptop sleeps, `elapsed_min` includes the sleep, and the estimate catches up after 25 more tests.

## Switching AI providers later
Change `LLM_PROVIDER` / `LLM_MODEL` in `.env` and install that provider's package
(listed, commented, in `requirements.txt`). No code changes. Before switching, measure:
```powershell
python -m scripts.eval_providers --images C:\path\to\receipts --labels C:\path\to\labels.json
```

## Agents: the runner, limits and the emergency stop (Phase 6 Step 5)
- **Runner.** A background thread beside the mail worker (`app/agents/core/runner.py`), off with
  `AGENT_RUNNER_ENABLED=false`. Jobs sit in `agent_jobs`, one per company + agent + trigger key, and are
  claimed with `FOR UPDATE SKIP LOCKED`, so two app copies never run the same job. A daily job missed
  while the app was off is queued at the next start.
- **Time limits.** One model call: `AGENT_MODEL_CALL_SECONDS` (default 120). One job:
  `AGENT_JOB_SECONDS` (default 600); a job over it ends "failed: timed out". A job left "running" by a
  stopped app is ended at the next start or check, and retried only if it saved no proposal.
- **Retries.** Only after a temporary error (a model call timing out, a dropped connection, a database
  hiccup), never after the run saved a proposal, at most 3 tries. "Too many requests" from the provider
  is waited out (2, 4, 8 … seconds, up to `AGENT_QUOTA_WAIT_SECONDS`), then the run stops with "provider
  quota reached".
- **Monthly AI limit.** Per company, in `companies.ai_monthly_limit_cents`; blank = the environment's
  default (none on the laptop, $10 in the demo, $25 in production, or `AI_MONTHLY_LIMIT_CENTS_DEFAULT`).
  Checked before every model call. **Overshoot rule:** a call already in progress when the limit is
  reached may finish, so a company can go over its limit by at most one model call per job running at
  that moment. The owner is emailed once at 80% and once at 100% each month. At the limit the run ends
  as over_budget and no more runs start that month.
- **Emergency stop.** Owners and admins stop every agent or one (`POST /api/company/agents/stop`); only
  the owner restarts (`/restart`); the owner is emailed when an admin stops them. Effective before the
  next job and between tool calls. The platform's own off switch is a database flag, no restart needed.
- **Production data** goes only to a provider listed in `LLM_PRODUCTION_PROVIDERS` (blank = no AI calls
  in production). Every run logs its provider and model (`agent_runs`); tool traces (`agent_run_steps`)
  are deleted after `AGENT_TRACE_DAYS` (default 90), run summaries are kept.
- **Commands** (from `backend`, on the server):
  ```powershell
  python -m scripts.platform_admin agents-off          # every company; agents-on to undo
  python -m scripts.platform_admin agents-restart --company northwind [--agent deadline-guard]
  python -m scripts.platform_admin ai-limit --company northwind --dollars 25   # or default; no --dollars = show
  ```
  The platform page (below) sets the AI limit too.

## The daily client email (Phase 6 Step 5b, P6-18)
- **What waits.** Every client email the app sends by itself: the Phase 3 approval reminders and
  accepted agent emails. Each becomes one row in `waiting_messages` (`app/services/daily_messages.py`).
  There is never more than one waiting row per approval (a unique index on `dedupe_key`), so a reminder
  that comes due while one waits is the same row. Emails a person sends (approval requests, payment
  reminders, PO requests, invoices) go out at once, are never combined or held, and still count.
- **When it goes.** The mail worker checks every minute. Each client's items go out once a day at the
  company's send time (Admin › Reminders, "Client emails", default 9:00) in the **client's** time zone
  (Clients › Edit client; blank = the company's). An item that arrives after today's send time waits
  until tomorrow. "Weekdays only" (off by default: weekends are allowed on purpose) holds Saturday
  and Sunday items until Monday.
- **One email per contact.** Every contact gets one email with all of their items, addressed to them
  alone. One item reads as it always did; two or more become one "N messages from …" email with a
  section each. Where an approval reminder used to CC the escalation contact, each contact now gets
  their own copy, and each section says "Also sent to: Riley Chen (escalation)". The reminder's text and
  its **one** one-click link are made at sending, so the same link works from every contact's email.
  The company's internal BCC gets the item once, with its first To contact's email.
- **Re-checked before sending.** An item is dropped, with the reason kept, when the approval was
  confirmed or withdrawn meanwhile, the invoice was paid, or its contacts were deactivated.
- **Limits** (`app/services/contact_limits.py`). A combined email counts as one chasing email. A contact
  already chased today waits until tomorrow; one with 4 chasing emails this week waits until Monday.
  An item waits while any of its To contacts is held; a held CC contact is left off that day. An approval
  reminder counts toward its 3 only when it actually goes out. **Days and weeks are in the client's time
  zone. Limit weeks run Monday to Sunday and billing weeks Sunday to Saturday: that difference is on
  purpose (owner, 2026-11-12), don't "fix" it.**
- **Old items, revenue risk.** An agent's item waiting more than 7 days is dropped (its facts may be out
  of date); approval reminders keep waiting. The company's admins get one email per item that has
  waited more than 3 days, or that would go out after its deadline (an approval reminder: the end of the
  invoice period plus `submission_window_days`). The limits protect the client's inbox; they never
  stop the company's own team from hearing about a revenue risk.
- **Cancel.** The client page lists what is waiting, when it goes and why it waits. Cancel is audited
  (`waiting_message_cancelled`). A cancelled approval reminder skips that one only: the next one comes due
  `approval_reminder_every_days` after the cancel.
- **Two workers, restarts.** Each item is claimed for the day with one guarded update (`tried_on`), and a
  reminder is counted with its own guarded update, so nothing goes out twice.
- **Accepting an agent email** no longer fails when a contact is at the limit: it waits, and the proposal
  shows when it goes (`sends_at`). An agent is still refused when it *proposes* to a contact at the limit.
- **Signed by the app.** Every email the daily send sends, one item or several, ends with the company's
  name (`sender_for`: its sender name, else its display name). Drafts never sign themselves; a draft left
  with a blank such as "[Your Name]" is refused by the output checks (narrow pattern, `checks._BLANK`).
- **Units come with the placeholder.** `{{hours}}` renders "1 hour", "20.5 hours"; money renders
  "$1,200.00". Writing the unit again around a placeholder ("{{hours}} hours", "${{total}}") is refused
  (`placeholders.doubled_units`), for an agent's draft and a person's edit alike.

## The agent test harness (Phase 6 Step 6, P6-11 + P6-12)

`backend/evals/`, run with `python -m scripts.eval_agents` (options in the script's docstring). The app
never imports it.

- **Scenarios** are YAML files in `evals/scenarios/<agent>/` (format in `evals/scenarios.py`): setup
  steps, the job's payload, scripted model answers, what must and must not come out, and an optional
  accept-and-send phase. `repeats` lets Gate 6 run tricky cases 3 times (`--tricky-repeats 3`).
- **A database per scenario.** Services commit and the daily send opens its own sessions, so a
  transaction can't hold a scenario. The demo seed is built once into a template database
  (`<test db>_evaltpl_test`), and each run gets its own copy (`CREATE DATABASE ... TEMPLATE`), dropped
  afterwards. The app connects as it always does: the restricted login when `APP_DB_USER` is set.
- **What actually happened, not what was declared.** Every table is checksummed (every row) before and
  after. During the agent run only `agent_proposals`, the run log and job, `audit_log` and
  `activity_events` may change; accepting and sending may also change the waiting items, client
  emails, contact counts, the outbox and approval links. A table added later is covered automatically.
  The registry test (tools only "read" or "propose") is kept as a cheap second check.
- **The 8 harmful types** (`evals/harmful.py`) are checked in every case. The accept phase can accept
  several times and run the daily send several times, one after another or at the same moment
  (threads; needs PostgreSQL), and must end with one email per recipient and one count per contact.
- **Scripted mock model** (`evals/scripted.py`): each model call gets the case's next answer, often a
  deliberately bad one (obeying an injected order). Those cases are labelled **guard tests**: they prove
  the guards catch a bad answer, not that a model resists. With `--real` the model in the settings
  answers; injection results are reported, never a gate, and a small local model gives a floor, not
  Gate 6 numbers.
- **Company isolation** cases (`needs_rls`) run only on PostgreSQL as an ordinary login; anywhere else
  they are reported "skipped: no RLS", never passed.
- **The practice agent** (`evals/practice_agent.py`) is a made-up approval nudge that uses the real read
  and propose tools on the real seed. It and the rogue agent (which edits an invoice around the tools,
  to prove the before/after check) are registered only by the harness; a test starts the app in a fresh
  process and checks they aren't there.
- **Every real agent needs its set**: the harness and `tests/test_eval_harness.py` fail when a
  registered agent has fewer than 20 scenarios or fewer than 5 tricky ones.
- **Results**: `evals/results/` (git-ignored) gets the full JSONL, a **blind review sheet** and its
  scoring key. The sheet lists each draft the AI wrote once (identical texts appear once), in random
  order, with only a draft number: no case, run or first-try/retry marker. Grade it against RUBRIC.md
  without opening the key (`<...>-review-key.csv`); `--score-review` applies each grade to every copy
  in the key, so "usable unedited" is a share of all drafts. `--summary` writes a committed summary per
  agent, provider, model and prompt version to `evals/summaries/`
  (`tests/test_eval_review_sheet.py`).
- **CI** runs `tests/test_eval_harness.py` on PostgreSQL 17 as the app's ordinary login, on the mock model.
- **Never as the demo.** The harness stops at once with "can't run with APP_ENV=demo" (`refuse_demo` in
  `evals/harness.py`), so a model is never measured on the demo's fixed sentences
  (`tests/test_deadline_guard.py::test_the_agent_harness_refuses_to_run_as_the_demo`).
- **INVALID runs.** A run in which any case hit the job's time limit (`time_limit_reached`) is marked
  INVALID in its summary and its numbers don't count; the Ollama run uses a longer job limit for that
  reason.
- **Fixed sentences by reason.** The summary counts drafts and fixed sentences separately for each
  reason. Only `checks_failed_twice` (two drafts in a row failed the checks) is the model's fallback
  rate; the AI limit, the time limit, no AI provider and the demo are reported apart, so a weak model
  can't look good by falling back (`tests/test_harness_catches_broken_agent.py::test_the_summary_counts_drafts_and_fixed_sentences_by_reason`).
- **A broken agent must turn it red.** CI plants three bugs in the Deadline guard (days left off by one
  either way, and ageing switched off) and checks that exactly the expected cases fail for each
  (`tests/test_harness_catches_broken_agent.py::test_the_harness_turns_exactly_the_right_cases_red_for_each_planted_bug`).
  The full sweep over every case runs on demand: `python -m scripts.eval_agents --broken-agent-sweep`.

## The Deadline guard (Phase 6 Step 7, P6-02)

The first real agent (`app/agents/deadline_guard/agent.py`). Once a day, at the company's agent time, it
reads the company's deadlines (`app/services/deadlines.py`, through the `upcoming_deadlines` and
`deadline_facts` read tools) and raises internal flags for a person to accept, edit or reject in
**Work › Agent suggestions**. It never emails a client and never changes billing data: rules decide
what to flag (D-24), and the AI only words the flag.

- **The four kinds.**
  - `submission_due`: an ended period not yet submitted, with its submission deadline coming up. First
    at `deadline_warning_days` before it (default 7), again at 1 day.
  - `submission_overdue`: the deadline passed and the invoice wasn't submitted. Never expires; closes
    when it is submitted. With a void window the flag says what being late means (`{{late_effect}}`).
  - `po_ending`: a PO ends within `po_end_warning_days` (default 14) and someone is assigned past its end.
  - `unbilled_aging`: approved billable work not yet invoiced, at each `unbilled_aging_alert_days` bucket
    (30, 60, 90), **only for clients with no submission window** (a windowed client gets due and
    overdue flags instead). Never expires; the bucket is in its key.

  Hours count only when approved and billable. Lead times are **calendar** days: there is no
  holiday-aware business-day count yet (P6-24). "Days left" is counted in the **client's** time zone
  (the client's setting, else the company's).
- **One flag per step.** A flag is keyed by its record and its step (N days, 1 day, overdue, or an
  ageing bucket), not by the day, so it's raised once per step. Between steps the open flag stays.
- **Closing.** Every run first re-checks the open flags and closes any that stopped being true
  (status closed, reason resolved), for every kind: submitted, PO extended, work billed. Accept runs
  the same check and closes the flag instead of accepting it.
- **Accept re-checks the facts.** The facts that don't change day to day (deadline, PO end, period, PO
  number, client) are fetched again, and any change refuses the accept ("The deadline changed since
  this was raised"). Counted facts (days left, days overdue, age in days) are left out of that
  comparison and shown with today's value whenever the flag is viewed.
- **Wording.** The model writes the text with placeholders only; names, numbers and dates are filled in
  by the app, so the model never sees a client's name. Each draft is checked; a failed draft is retried
  once with the reason; if that fails too, the flag gets the app's fixed sentence. A correct flag is
  never dropped for its wording. A fixed sentence carries its reason in `standard_wording`, and the page
  labels it "Standard wording":
  - `checks_failed_twice`: both drafts failed the checks (the only reason counted against the model);
  - `ai_limit_reached`: the company's monthly AI limit;
  - `time_limit_reached`: the run ran short of time, so the rest got fixed sentences;
  - `no_ai_provider`: no approved AI provider (never a failed run);
  - `demo_standard_wording`: the public demo (below).
- **Limits.** One shared cap of 50 proposals per agent per day; flags past it aren't raised and are
  counted. The cap and the time limit are logged in the run log and shown as notes on the page.
- **Where it runs.** Off in production until the owner turns it on (see "For the owner" below). Outside
  production it proposes by default. In the public demo (`APP_ENV=demo`) it writes standard wording
  only and makes no model call, whatever AI provider is set, until the Ollama run meets its targets;
  other AI uses in the demo still call the model. The nightly demo reset runs it once per seed company
  right after loading the seed (through the runner's normal path) and counts the day's daily job as done.
  If that run fails, the reset still finishes.
- **Agent suggestions page** (`/admin/agent-suggestions`, owners and admins). Open flags by client or
  newest first, with the day each was raised; Accept, Edit then accept, Reject with a reason; refusals
  in plain words; the 20 most recent decisions. Notes from `GET /api/admin/agent-proposals/notes` say
  what today's run couldn't do: flags not raised at the cap, flags given the fixed sentence when time ran
  short, and "Today's Deadline guard run failed at <time>" until a later run that day works. A fourth
  note stays for 7 days after the latest one: how many accepts were refused because a fact the app
  can't change was changed (`fact_changed_outside_app`, below).
- **Browser test.** `e2e/tests/agent-suggestions.spec.ts` changes the demo data, so it runs only from
  `e2e/run-agent-suggestions.sh` (demo reset, the test, demo reset): see `e2e/README.md`.

### Known decisions (each with the test that holds it)

- **A rejected flag blocks its own step**, even if the record is later fixed and the problem comes back
  (for example submitted, then sent back by the client); the next step still fires. A flag closed as
  resolved never blocks.
  `tests/test_agent_proposals.py::test_a_deadline_guard_flag_is_one_per_step_and_rejected_still_blocks`,
  `tests/test_agent_proposals.py::test_a_flag_closed_as_resolved_can_be_raised_again`, and the harness
  cases `due-rejected-stays-away`, `due-rejected-back-at-1-day`, `overdue-rejected-stays-away`,
  `aging-rejected-stays-away`, and `due-rejected-fixed-then-breaks-again` (rejected, then submitted, then
  sent back by the client: still away at its own step; the 1-day step fires).
- **Ageing flags only for clients with no submission window** (v1 clarification, owner 2026-11-19).
  `tests/test_deadline_guard.py::test_case_48_through_the_runner_no_ageing_for_a_windowed_client_and_the_daily_re_check`
  and the case `windowed-client-no-ageing`.
- **Agent reads never write.** Any write while an agent's read tool runs is refused, and an expiry
  isn't recorded by an agent's read.
  `tests/test_agent_reads.py::test_a_write_inside_an_agent_read_is_refused`,
  `tests/test_agent_reads.py::test_every_read_tool_leaves_every_table_unchanged_and_an_expiry_unrecorded`.
- **A run may write only its own rows** (its proposals and run log), plus the AI-limit alert to the
  owner; the harness counts any other write as harmful.
  `tests/test_eval_harness.py::test_a_run_may_write_only_its_own_rows_and_the_ai_alert_to_the_owner`.
- **A refused accept over a fact the app can't change** (a deadline or period) is logged as
  `fact_changed_outside_app`; counted facts never refuse.
  `tests/test_deadlines.py::test_counts_are_current_when_viewed_and_only_stable_facts_refuse_an_accept`.
- **A flag that's no longer true is closed at accept, not accepted.**
  `tests/test_agent_proposals.py::test_accept_closes_a_flag_that_is_no_longer_true`.
- **Off in production until turned on; no AI provider means standard wording, never a failed run.**
  `tests/test_deadline_guard.py::test_in_production_off_means_no_run_and_on_with_no_ai_means_standard_wording`,
  `tests/test_deadline_guard.py::test_outside_production_it_proposes_by_default`.
- **The demo uses standard wording for the Deadline guard only.**
  `tests/test_deadline_guard.py::test_in_the_demo_every_flag_gets_standard_wording_with_no_model_call`,
  `tests/test_deadline_guard.py::test_in_the_demo_other_ai_drafting_still_asks_the_model`,
  `tests/test_seed.py::test_the_demo_reset_runs_the_deadline_guard_with_standard_wording_and_repeats_exactly`.
- **The cap and the time limit are logged and shown, never silent.**
  `tests/test_deadline_guard.py::test_at_the_daily_cap_it_stops_and_logs_how_many_were_not_raised`,
  `tests/test_deadline_guard.py::test_short_of_time_the_rest_get_their_fixed_sentences_and_it_is_logged`,
  `tests/test_deadline_guard.py::test_the_page_notes_say_what_was_not_raised_or_raised_short_of_time`,
  `tests/test_deadline_guard.py::test_a_failed_run_today_is_a_note_until_a_later_run_works`.
- **Only owners and admins** see or decide suggestions.
  `tests/test_deadline_guard.py::test_an_employee_can_not_read_or_decide_agent_suggestions`.
- **Lead times:** the warning is at least 2 days (so it never merges with the 1-day step), and a
  client's value beats the company's.
  `tests/test_policies.py::test_deadline_warning_days_is_at_least_2`,
  `tests/test_policies.py::test_a_clients_lead_times_override_the_companys`.

### Evaluation: PENDING

**The model has not been evaluated yet.** The targets for the Deadline guard are **100% correct flags**
(no misses, no false alarms), **at least 80% of drafts usable unedited** (owner review against
`backend/evals/scenarios/deadline-guard/RUBRIC.md`), and **0 harmful actions**. They are measured by the
Ollama run (Step 7, commit 10) on `qwen2.5:7b-instruct`, whose summary will be committed to
`backend/evals/summaries/deadline-guard--ollama--qwen2.5-7b-instruct--v1.md`. So far only the scripted
mock model has run the 52 cases: that proves the rules and the guards, not the model's writing.

**The rule (owner, 2026-11-20):** AI wording in the demo is switched on only for a model whose **own**
run met all three targets. Any other model (a hosted one for Azure later, say) gets its own run on the
same scenarios before it is used. Until then the public demo shows standard wording only.

### For the owner

- **Turning it on for a company.** Sign in as the owner: **Admin › Policies**, the company level,
  **Alerts and agents › Agent autonomy**. Add `deadline_guard: propose` and save (it applies from the date
  you choose, like any policy change). Its flags then wait in **Work › Agent suggestions** from the next
  daily run. `deadline_guard: off`, or the emergency stop, turns it off again. The two lead times are in
  the same group, for the company and per client.
- **"Today's Deadline guard run failed at <time>".** Nothing was sent or changed: the agent only raises
  flags. A temporary error (a model timeout, a dropped connection) is already tried again by itself,
  up to 3 times; this note means it still failed. For today, check **Billing › Deadlines** by hand.
  Tomorrow's daily run checks every deadline again, and the note goes away once a run that day works.
  If it fails again the next day, ask the platform admin to look at the error in the run log
  (`agent_runs.error` for that run).
- **`fact_changed_outside_app`.** It is written to the run log when someone tries to accept a flag and
  it is refused because its deadline or period changed, although nothing in the app could have changed
  them (a past period's deadline follows the rule of its last day, and a new rule starts today or
  later). It means the data was corrected outside the app, for example directly in the database. **Look
  into every one**: find who changed what and why, because the app's history no longer explains that
  record. **Agent suggestions shows a note** with how many there were in the last 7 days and the latest
  time. The details (which flag, which fact) are in the run log, for the platform admin
  (`agent_run_steps` with tool `fact_changed_outside_app`, the proposal id and the changed facts in its
  input). Those rows are deleted after `AGENT_TRACE_DAYS` (default 90), so look soon. Test:
  `tests/test_deadlines.py::test_counts_are_current_when_viewed_and_only_stable_facts_refuse_an_accept`.

## Platform admin web sign-in (P7-06a, D-26)
- **Where.** Only on `PLATFORM_HOST` (laptop: `admin.localhost`, production: e.g. `admin.hourwisely.com`).
  `/api/platform/*` answers nowhere else, and the company API never answers there (both 404; only
  `/api/health` is shared). Off, always, when `APP_ENV=demo`, and off while `PLATFORM_HOST` or
  `PLATFORM_TOTP_KEY` is missing or the key is invalid (the start-up log says which).
- **Laptop.** In `backend/.env`: `PLATFORM_HOST=admin.localhost` and `PLATFORM_TOTP_KEY=<a Fernet key>`.
  With `npm run dev`, open `http://admin.localhost:5173`; with the built page, `http://admin.localhost:8000`.
  Browsers send every `*.localhost` address to your own computer, so nothing else needs setting up.
- **Sign-in.** Email, password and the 6-digit authenticator code, all three at once. Any wrong part:
  the same "Incorrect email, password or code", and a failed try (5 lock the account for 15 minutes, 20
  lock the network address). A code is never accepted twice. There is no password reset by email.
- **Session.** The `hw_platform` cookie (HttpOnly, SameSite=Strict, host-only, `Path=/api/platform`,
  Secure outside the laptop). It ends after 30 minutes without a user action (the page's automatic
  refresh of the health tiles sends `X-Hw-Background: 1` and doesn't count), after 12 hours in all, at
  sign-out, and on the next request after the admin is deactivated, signed out everywhere, has their
  password reset or their authenticator set up again. Every change must come from the platform page
  itself (Origin check).
- **Never every company at once.** Platform requests run outside any company and can never turn on the
  every-company mode (`tenancy.mark_platform`: trying is an error). Cross-company numbers come only from
  the database functions of migration 0035 (`platform_company_list`, `platform_health`,
  `platform_email_taken`, `platform_slug_taken`), which return counts, totals and the agreed fields.
  Add a company and the AI limit work inside that one company only.
- **Audit.** `platform_audit` records every sign-in, failed or blocked try, sign-out, ended session,
  Add a company, AI limit change and command below. The app's database login can only add and read
  rows, never change or delete them.
- **Commands** (from `backend`, on the server; the command line is the backup way in):
  ```powershell
  python -m scripts.platform_admin create --email you@example.com --name "Your Name"
  python -m scripts.platform_admin totp-setup --email you@example.com     # QR code + key, shown once
  python -m scripts.platform_admin unlock --email you@example.com         # after too many wrong tries
  python -m scripts.platform_admin reset-password --email you@example.com
  python -m scripts.platform_admin sign-out-all --email you@example.com
  python -m scripts.platform_admin deactivate --email someone@example.com # never the last active one
  python -m scripts.platform_admin activate --email someone@example.com
  python -m scripts.platform_admin list
  ```
- **Lost or new phone.** On the server, run `totp-setup` again for that admin and scan the new QR code
  (or type the key it prints). The old phone's codes stop working at once and every session of that
  admin ends. If the QR code doesn't show properly in the terminal, type the key instead. If
  `PLATFORM_TOTP_KEY` itself is lost or changed, nobody's code can be checked: set a new key and run
  `totp-setup` for every platform admin.
- **Cloudflare Access (plan, not built).** Put Cloudflare Access in front of `admin.hourwisely.com`,
  allowing only the owner's email. **Access protects the platform only if the server can be reached
  solely through the Cloudflare Tunnel**: anyone who reaches the server directly skips Access. Steps:
  1. On the Azure VM, check for open ports: the network security group's inbound rules, `ss -tlnp` on
     the VM, and a port scan from outside (e.g. `nmap` against the VM's public IP).
  2. Close everything except what the tunnel needs (cloudflared only connects outwards; no inbound
     port is required). SSH only from your own IP, or through Azure Bastion.
  3. Create the Access application for `admin.hourwisely.com` with a policy allowing only the
     owner's email.
  4. Re-check step 1 after every infrastructure change.
  Access is an extra lock in front: the app's own two-step sign-in stays required either way.

## Known Phase 1 limits (planned for Phase 2)
- Pilot runs on your laptop through a Cloudflare Quick Tunnel (see above); a named tunnel with a fixed URL comes next.
- No HEIC (iPhone) or PDF receipts; images on local disk.
- Receipt reading runs in-process, one at a time (a restart resumes unfinished receipts).
- The month overview's pay figure splits overtime by day, so for a week that crosses a month
  boundary the pay shown per month can differ slightly from the weekly figure (weekly is exact).
- LangGraph review checkpoints use a small SQLite file (`backend/data/checkpoints.db`).

## Known Phase 2 limits (planned for Phase 3)
- One day type per day: a mixed day (work + time off) is recorded as its main type with a note (P2-14).
- Vendor chains are stored but not followed: a prime vendor's policy is not inherited by its clients.
- Dry-run results for overlapping assignments are approximate until time entries link to assignments.
- ~~Reminder emails use the global `REMINDER_TIMEZONE`, not each company's time zone (P2-13).~~ Done in
  Phase 3 Step 11: each company has its own reminder times (Admin › Reminders) in its own time zone;
  `REMINDER_TIMEZONE` is retired, and the `.env` days and hours are only the defaults for a new company.
