"""FastAPI entry point.  Run from the backend folder:  uvicorn app.main:app --reload

Layers:  routers (HTTP)  →  services (use cases)  →  repositories (SQLAlchemy)  →  PostgreSQL
                                   ↘ agents (LangGraph)  →  llm (provider factory)
"""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.receipt_graph import close_graph, get_graph
from app.branding import PRODUCT_NAME
from app.config import Settings, get_settings
from app.db import admin_engine, session_factory
from app.errors import DomainError
from app.frontend import mount_frontend
from app.migrations import migrate
from app.routers import (
    admin, advances, auth, bulk_import, client_approvals, clients, company, feed, health, inquiries, invoices, leads,
    overview, payments, policies, profile, purchase_orders, receipts, reminder_times, reports, timesheets,
)
from app.security_headers import add_security_headers
from app.services import mail_worker, receipt_queue, users

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("receipt_app")

_INSECURE_SECRETS = {"", "change-me-in-env"}
# Compared case-insensitively. Blank counts too: a database login must always have a password.
_WEAK_DB_PASSWORDS = {"", "admin", "changeme", "change-me", "password", "postgres"}


def database_login_problems(s: Settings) -> list[str]:
    """Outside development the app must connect with its own restricted login, never the admin one.
    Compares the raw configured values (APP_DB_USER / APP_DB_PASSWORD against POSTGRES_USER /
    POSTGRES_PASSWORD, or the login in DATABASE_URL): refused if the user names match (any case)
    OR the passwords match. Messages never include a password."""
    admin = s.sqlalchemy_url()
    admin_user, admin_password = admin.username or "", admin.password or ""
    problems = []
    if not s.app_db_user:
        problems.append("APP_DB_USER is not set: the app would connect with the admin login")
    elif s.app_db_user.lower() == admin_user.lower():
        problems.append(f"APP_DB_USER is the admin login ({admin_user})")
    if s.app_db_password and s.app_db_password == admin_password:
        problems.append("APP_DB_PASSWORD is the same as the admin login's password")
    for name, password in (("APP_DB_PASSWORD", s.app_db_password), ("the admin login's password", admin_password)):
        if password.strip().lower() in _WEAK_DB_PASSWORDS:
            problems.append(f"{name} is blank or a well-known default")
    return problems


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def app_base_url_problem(base_url: str) -> str | None:
    """Every link in an email is APP_BASE_URL + a path (notifications._link). Outside development it
    must be set, https, and not a local address, so no email ever points at someone's laptop."""
    parts = urlsplit(base_url.strip())
    host = (parts.hostname or "").lower()
    if not base_url.strip():
        return "APP_BASE_URL is not set: emails would go out without links"
    if parts.scheme != "https" or not host:
        return "APP_BASE_URL must be an https:// address"
    if host in _LOCAL_HOSTS or host.endswith(".localhost") or host.startswith("127."):
        return f"APP_BASE_URL points at this machine ({host})"
    return None


def _startup_checks() -> None:
    s = get_settings()
    if s.jwt_secret in _INSECURE_SECRETS or len(s.jwt_secret) < 32:
        raise RuntimeError("Set JWT_SECRET in backend/.env to a random string of at least 32 characters.")
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    s.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
    db_url, app_url = s.sqlalchemy_url(), s.app_sqlalchemy_url()
    logger.info("Environment: %s", s.app_env)
    # Log where we connect, never the password.
    logger.info("Database: %s (app login: %s, migrations: %s)",
                app_url.render_as_string(hide_password=True), app_url.username, db_url.username)
    if s.app_env != "development":
        problems = database_login_problems(s)
        if problems:
            raise RuntimeError("Refusing to start outside development: " + "; ".join(problems)
                               + ". Fix the database logins in backend/.env.")
        problem = app_base_url_problem(s.app_base_url)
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
    logger.info("LLM provider=%s model=%s", s.llm_provider, s.llm_model)


def bootstrap_default_owner() -> None:
    """Development only: make ADMIN_EMAIL the default company's owner if it has none. In production
    owners are created only on the server (scripts/companies.py, scripts/recover_owner.py), so a
    password in .env can never create or take over an owner account."""
    s = get_settings()
    if s.app_env != "development":
        return
    with session_factory()() as db:
        users.ensure_default_owner(db, s.admin_email, s.admin_password)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    _startup_checks()
    with admin_engine() as engine:
        migrate(engine)  # Alembic, on the admin login: bring the schema to the latest version
    bootstrap_default_owner()
    get_graph()  # compile the agent graph once at startup
    receipt_queue.start()
    resumed = receipt_queue.requeue_unfinished()
    if resumed:
        logger.warning("Resumed reading %d receipt(s) interrupted by a restart", resumed)
    mail_worker.start()  # email retries + Thursday/Friday timesheet reminders
    yield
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
add_security_headers(app)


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


app.include_router(health.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# Last, so every /api route above wins over the UI's catch-all.
if get_settings().serve_frontend:
    mount_frontend(app, get_settings().frontend_dist_dir)
