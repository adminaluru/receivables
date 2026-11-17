# Hourwisely — Kalven Technologies, Inc

The Kalven Technologies public website and **Hourwisely**, an internal app where employees track
expenses and hours and admins review and approve them.

## What's inside

**Public website** (no sign-in)
- All pages of kalventech.com: customers, partners, products, services, company, resources.
- Contact Us and Free Business Assessment forms. Submissions are saved and, when email is set
  up, sent to the team.

**Hourwisely app** (sign-in)

| Employees | Admins |
|---|---|
| **My profile**: role, responsibilities, client assignment, contact details | Manage users and admins |
| Upload receipt photos; AI reads them, you review and confirm | Approve pay rates and timesheets |
| Weekly and monthly reports of spending and hours | View each employee's reports and submitted receipts |
| Log hours and submit timesheets with screenshots | Download timesheets (month or week) with screenshots |
| Request advances; see what's paid and still owed on Overview | Approve advances, record payouts and repayments |
| | Set each employee's role and client details |
| | Read website inquiries; activity log and audit trail |
| | Email alerts when employees submit timesheets or expenses (super admin chooses who gets them) |

There is one **super admin** with full control, including managing admins.

## Tech stack

| Part | Technology |
|---|---|
| Frontend | React, TypeScript, Material UI, Vite |
| Backend | Python, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL |
| AI | LangGraph; local Ollama model by default (Gemini, Claude, OpenAI also supported) |

## Project structure

```
backend/     FastAPI app: routers → services → repositories → PostgreSQL
  app/       application code (agents/ = AI receipt reading)
  alembic/   database migrations (on start in development; the `migrate` step elsewhere)
  scripts/   server tools: migrate, db_bootstrap, backup, seed, companies, recover_owner
  tests/     pytest suite
frontend/    React app
  src/pages/ app screens         src/site/ public website pages
  public/    images and documents
e2e/         browser tests (Playwright) against the docker compose stack
deploy/      compose settings template and the database's first-start script
docs/        detailed technical notes
Dockerfile, docker-compose.yml   the production-like run (below)
```

## Quick start (Windows)

**Prerequisites:** Python 3.11+, Node.js 20+, PostgreSQL, and [Ollama](https://ollama.com)
(or set `LLM_PROVIDER=mock` to try the app without AI).

1. **Database:** create an empty PostgreSQL database (e.g. `hourwisely_dev`) and, for the tests, a
   second one whose name ends in `_test` (e.g. `hourwise_test`).
2. **Backend**
   ```powershell
   cd backend
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env
   ```
   In `backend\.env` set at least `APP_ENV=development`, `JWT_SECRET`, `ADMIN_EMAIL`,
   `ADMIN_PASSWORD` and the `POSTGRES_*` values. Each setting is explained in `.env.example`.
   Then set up the app's restricted database login (`APP_DB_USER` / `APP_DB_PASSWORD`) and migrate:
   `.venv\Scripts\python -m scripts.migrate`.
3. **AI model:** `ollama pull qwen2.5vl:7b`
4. **Frontend**
   ```powershell
   cd frontend
   npm install
   ```

## Run

```powershell
# terminal 1: backend (http://localhost:8000, API docs at /docs)
cd backend; .venv\Scripts\activate; uvicorn app.main:app --port 8000

# terminal 2: frontend (http://localhost:5173)
cd frontend; npm run dev
```

Open http://localhost:5173 for the website, and **Sign in** with `ADMIN_EMAIL` to create users.

After changing backend code, restart the backend (auto-reload may not notice changes on network
or mapped drives).

## The demo in containers (docker compose)

The whole app in containers as the public demo (`APP_ENV=demo`: production's rules, fictional data):
the database, the one-off `migrate` step, the app, `demo-reset` (seeds the demo and resets it every
night) and Mailpit (a pretend mailbox that catches every email).
```powershell
copy deploy\compose.env.example deploy\compose.env     # then fill in every secret
docker compose --env-file deploy/compose.env up -d --build
```
Open http://localhost:8000; caught email is at http://localhost:8025. The `migrate` step must pass
its checks before the app starts, and the web app never receives the admin password. The demo's
two fictional companies appear a minute or two after the first start; every demo account signs in
with `DEMO_PASSWORD`. Reset by hand: `docker compose --env-file deploy/compose.env exec demo-reset
python -m scripts.demo_reset`. Browser tests: `e2e/README.md`.
Stop with `docker compose --env-file deploy/compose.env down` (add `-v` to delete the data too).

## Configuration highlights

All settings live in `backend\.env`; see `.env.example` for the full list.

| Setting | Purpose |
|---|---|
| `APP_ENV` | Required: `development` (your laptop), `demo` (the public demo: production rules, fictional data) or `production`; anything else refuses to start |
| `POSTGRES_*` | Database connection (the admin login: migrations and server scripts) |
| `APP_DB_USER` / `APP_DB_PASSWORD` | The app's restricted login, under row-level security |
| `MIGRATE_ON_STARTUP` | Blank = on in development, off elsewhere (the `migrate` step runs them) |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | Development only: the default company's owner, created on first start |
| `LLM_PROVIDER` / `LLM_MODEL` | Which AI reads receipts (`ollama`, `google_genai`, `mock`, …) |
| `SMTP_*` / `INQUIRY_NOTIFY_TO` | Email: website form alerts and admin submission alerts |
| `APP_BASE_URL` | The app's address, so alert emails link straight to the review page |
| `SERVE_FRONTEND` | `true` = the backend also serves the built website (single port, for hosting) |
| `EMAIL_ALLOWLIST` | Demo safety: mail goes only to these addresses / domains; required in `APP_ENV=demo` |
| `POSTGRES_SSLMODE` | Encryption to the database (`disable` on the laptop, `verify-full` on Azure) |

## Tests

```powershell
cd backend
.venv\Scripts\python -m pytest
```

Runs against the PostgreSQL database named in `backend/.env.test` by `TEST_DATABASE_URL` (it must
end in `_test`; the tests wipe it), or a throwaway SQLite file if that is unset, always with a mock
AI. Tests never read `backend/.env`, and refuse to open any database not named `*_test`, so they
never touch real data. The full PostgreSQL suite takes about 10 minutes (8 workers). Frontend: `npm run lint` and
`npm run build` in `frontend`.

## More information

See [docs/technical-notes.md](docs/technical-notes.md) for:
- architecture and design rules
- roles and permissions
- sign-in security
- timesheet and pay rules
- database migrations
- super admin recovery
- running a pilot through a Cloudflare tunnel
- backups and restore
