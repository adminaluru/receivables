# Receivables — Kalven Technologies, Inc

The Kalven Technologies public website and **Receivables**, an internal app where employees track
expenses and hours and admins review and approve them.

## What's inside

**Public website** (no sign-in)
- All pages of kalventech.com: customers, partners, products, services, company, resources.
- Contact Us and Free Business Assessment forms. Submissions are saved and, when email is set
  up, sent to the team.

**Receivables app** (sign-in)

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
  alembic/   database migrations (applied automatically on start)
  tests/     pytest suite
frontend/    React app
  src/pages/ app screens         src/site/ public website pages
  public/    images and documents
docs/        detailed technical notes
```

## Quick start (Windows)

**Prerequisites:** Python 3.11+, Node.js 20+, PostgreSQL, and [Ollama](https://ollama.com)
(or set `LLM_PROVIDER=mock` to try the app without AI).

1. **Database:** create an empty PostgreSQL database, e.g. `ReportingDB`.
2. **Backend**
   ```powershell
   cd backend
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env
   ```
   In `backend\.env` set at least `JWT_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` and the
   `POSTGRES_*` values. Each setting is explained in `.env.example`.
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

## Configuration highlights

All settings live in `backend\.env`; see `.env.example` for the full list.

| Setting | Purpose |
|---|---|
| `POSTGRES_*` | Database connection |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | The super admin account, created on first start |
| `LLM_PROVIDER` / `LLM_MODEL` | Which AI reads receipts (`ollama`, `google_genai`, `mock`, …) |
| `SMTP_*` / `INQUIRY_NOTIFY_TO` | Email: website form alerts and admin submission alerts |
| `APP_BASE_URL` | The app's address, so alert emails link straight to the review page |
| `SERVE_FRONTEND` | `true` = the backend also serves the built website (single port, for hosting) |

## Tests

```powershell
cd backend
pytest
```

Runs against a throwaway SQLite database with a mock AI, so it never touches real data.

## More information

See [docs/technical-notes.md](docs/technical-notes.md) for:
- architecture and design rules
- roles and permissions
- sign-in security
- timesheet and pay rules
- database migrations
- super admin recovery
- running a pilot through a Cloudflare tunnel
