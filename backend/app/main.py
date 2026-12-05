"""FastAPI entry point.  Run from the backend folder:  uvicorn app.main:app --reload

Layers:  routers (HTTP)  →  services (use cases)  →  repositories (SQLAlchemy)  →  PostgreSQL
                                   ↘ agents (LangGraph)  →  llm (provider factory)
"""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import storage
from app.agents.receipt_graph import close_graph, get_graph
from app.branding import PRODUCT_NAME
from app.config import get_settings
from app.db import admin_engine, get_engine, session_factory
from app.errors import DomainError
from app.frontend import mount_frontend
from app.migrations import current_revision, head_revision, migrate
from app.routers import (
    admin, advances, agent_proposals, agents, auth, bulk_import, client_approvals, clients, company, feed, health,
    inquiries, invoices, leads, meta, overview, payments, platform, policies, profile, purchase_orders, receipts,
    reminder_times, reports, timesheets,
)
from app.platform import hosts as platform_hosts
from app.security_headers import add_security_headers
from app.startup_checks import (
    admin_password_problem, app_base_url_problem, database_login_problems, email_allowlist_problem,
)
from app.agents.core import runner as agent_runner
from app.agents.deadline_guard import agent as _deadline_guard  # noqa: F401  (registers the Deadline guard)
from app.services import mail_worker, receipt_queue, users

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("receipt_app")

_INSECURE_SECRETS = {"", "change-me-in-env"}
def _startup_checks() -> None:
    s = get_settings()
    if s.jwt_secret in _INSECURE_SECRETS or len(s.jwt_secret) < 32:
        raise RuntimeError("Set JWT_SECRET in backend/.env to a random string of at least 32 characters.")
    storage.prepare()
    s.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
    db_url, app_url = s.sqlalchemy_url(), s.app_sqlalchemy_url()
    logger.info("Environment: %s", s.app_env)
    # Log where we connect, never the password.
    logger.info("Database: %s (app login: %s, migrations: %s)",
                app_url.render_as_string(hide_password=True), app_url.username, db_url.username)
    if s.app_env != "development":
        problems = database_login_problems(s, holds_admin_password=s.migrate_at_startup)
        if not s.migrate_at_startup:
            problems += [p for p in [admin_password_problem(s)] if p]
        if problems:
            raise RuntimeError("Refusing to start outside development: " + "; ".join(problems)
                               + ". Fix the database logins in backend/.env.")
        for problem in (app_base_url_problem(s.app_base_url), email_allowlist_problem(s)):
            if problem:
                raise RuntimeError(f"Refusing to start outside development: {problem}. Fix it in backend/.env.")
    elif app_url == db_url and db_url.get_backend_name() != "sqlite":
        logger.warning("APP_DB_USER is not set: the app connects with the admin login %s, which skips "
                       "row-level security. Set APP_DB_USER / APP_DB_PASSWORD in backend/.env.", db_url.username)
    if s.trust_cf_connecting_ip and not s.trusted_proxy_network_list:
        raise RuntimeError("TRUST_CF_CONNECTING_IP=true needs TRUSTED_PROXY_NETWORKS (cloudflared's network, "
                           "e.g. 172.30.0.0/24) in backend/.env; otherwise the header can't be trusted.")
    if s.trust_cf_connecting_ip:
        logger.info("Visitor IP (sign-in limits, form brakes): CF-Connecting-IP on requests from %s; "
                    "the connection address otherwise", s.trusted_proxy_networks)
    else:
        logger.info("Visitor IP (sign-in limits, form brakes): the connection address; CF-Connecting-IP ignored")
    if s.smtp_host and not s.smtp_use_ssl and not s.smtp_starttls:
        logger.warning("SMTP_STARTTLS=false: email to %s is sent unencrypted. Only for a local mail catcher.",
                       s.smtp_host)
    logger.info("LLM provider=%s model=%s", s.llm_provider, s.llm_model)
    problem = s.platform_signin_problem
    if problem:
        logger.info("Platform admin web sign-in: off (%s)", problem)
    else:
        logger.info("Platform admin web sign-in: on, at %s only", s.platform_hostname)


def bootstrap_default_owner() -> None:
    """Development only: make ADMIN_EMAIL the default company's owner if it has none. In production
    owners are created only on the server (scripts/companies.py, scripts/recover_owner.py), so a
    password in .env can never create or take over an owner account."""
    s = get_settings()
    if s.app_env != "development":
        return
    with session_factory()() as db:
        users.ensure_default_owner(db, s.admin_email, s.admin_password)


def require_migrated() -> None:
    """MIGRATE_ON_STARTUP off: the migrate step must already have brought the database to this code's
    latest migration. Refuse to start otherwise, rather than run against the wrong schema."""
    with get_engine().connect() as conn:
        current = current_revision(conn)
    if current != head_revision():
        raise RuntimeError(f"The database is at migration {current}, but this code needs {head_revision()}. "
                           "Run the migrate step first (python -m scripts.migrate).")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    _startup_checks()
    if get_settings().migrate_at_startup:
        with admin_engine() as engine:
            migrate(engine)  # Alembic, on the admin login: bring the schema to the latest version
    else:
        require_migrated()
    bootstrap_default_owner()
    get_graph()  # compile the agent graph once at startup
    receipt_queue.start()
    resumed = receipt_queue.requeue_unfinished()
    if resumed:
        logger.warning("Resumed reading %d receipt(s) interrupted by a restart", resumed)
    mail_worker.start()  # email retries + Thursday/Friday timesheet reminders
    agent_runner.start()  # agent jobs; its first check catches up on missed daily and stuck jobs
    yield
    agent_runner.stop()
    mail_worker.stop()
    if receipt_queue.stop():
        close_graph()  # only once no receipt is mid-read (closing it under the worker would fail that receipt)


def api_docs(app_env: str) -> dict[str, str | None]:
    """/docs, /redoc and /openapi.json map the whole API: development only."""
    if app_env == "development":
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


app = FastAPI(title=PRODUCT_NAME, version="0.2.0", lifespan=lifespan, **api_docs(get_settings().app_env))
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=False,  # bearer tokens in headers, no cookies
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def separate_addresses(request: Request, call_next):  # noqa: ANN001, ANN201
    """The platform answers only on PLATFORM_HOST and the company API never does (platform/hosts.py)."""
    if platform_hosts.refused(request):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    return await call_next(request)


add_security_headers(app)  # added last = outermost: the 404s above get the headers too


@app.exception_handler(DomainError)
async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
    """Single translation point from service-layer errors to HTTP responses."""
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


app.include_router(auth.router)
app.include_router(receipts.router)
app.include_router(reports.router)
app.include_router(timesheets.router)
app.include_router(timesheets.me_router)
app.include_router(overview.router)
app.include_router(profile.router)
app.include_router(advances.router)
app.include_router(feed.router)
app.include_router(admin.router)
app.include_router(company.router)
app.include_router(clients.router)
app.include_router(policies.router)
app.include_router(purchase_orders.router)
app.include_router(bulk_import.router)
app.include_router(client_approvals.router)
app.include_router(client_approvals.public_router)
app.include_router(invoices.router)
app.include_router(payments.router)
app.include_router(reminder_times.router)
app.include_router(inquiries.router)
app.include_router(leads.router)
app.include_router(agent_proposals.router)
app.include_router(agents.router)
app.include_router(platform.router)


app.include_router(health.router)
app.include_router(meta.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# Last, so every /api route above wins over the UI's catch-all.
if get_settings().serve_frontend:
    mount_frontend(app, get_settings().frontend_dist_dir)
