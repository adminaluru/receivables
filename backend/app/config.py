"""Central settings. Every value comes from environment / backend/.env — nothing is hardcoded.

The .env path is pinned to this file's location, so it resolves correctly no matter
which directory uvicorn, pytest or a script is launched from.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"


def _weekdays(value: str) -> set[int]:
    """"thu, Friday" -> {3, 4} (date.weekday(), Monday = 0). Unknown names are ignored."""
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    days = (d.strip().lower()[:3] for d in value.split(","))
    return {names.index(d) for d in days if d in names}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    # "production" (the default, so a forgotten setting is the safe one) or "development". Tools that
    # create or wipe data (the seed script) run only in development: see require_development().
    app_env: str = Field(default="production", pattern="^(production|development)$")

    # --- Database (PostgreSQL via the pure-Python pg8000 driver) ---
    # Preferred: separate parts. The URL is built in code, so passwords may contain
    # any characters (@ : / # %) with no encoding.
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = ""
    postgres_user: str = ""
    postgres_password: str = ""
    # Alternative: one full URL. If set, it takes precedence over the POSTGRES_* parts.
    # Special characters in the password must then be URL-encoded (@ -> %40).
    database_url: str = ""
    # The restricted login the running app uses (no superuser, no BYPASSRLS, owns no tables), on the
    # same server and database. POSTGRES_* / DATABASE_URL stay the admin login: migrations and scripts.
    app_db_user: str = ""
    app_db_password: str = ""
    # LangGraph pause/resume state only (not app data).
    # Pilot/production: FastAPI also serves the built UI (frontend/dist) on the same port.
    serve_frontend: bool = False
    frontend_dist_dir: Path = BACKEND_DIR.parent / "frontend" / "dist"
    checkpoint_db_path: Path = BACKEND_DIR / "data" / "checkpoints.db"
    upload_dir: Path = BACKEND_DIR / "data" / "uploads"
    max_upload_mb: int = 10
    # Photos are shrunk to this longest side (pixels) before the AI reads them; the original is kept.
    # Sign-in limits: too many wrong passwords block that account / that IP for the window.
    login_max_failures_per_account: int = Field(default=5, ge=1, le=100)
    login_max_failures_per_ip: int = Field(default=20, ge=1, le=1000)
    login_window_minutes: int = Field(default=15, ge=1, le=1440)
    # Behind Cloudflare Tunnel every request comes from the tunnel, so the real visitor IP is in the
    # CF-Connecting-IP header. Only enable when the app is reachable ONLY through the tunnel —
    # otherwise anyone can fake the header.
    trust_cf_connecting_ip: bool = False
    model_image_max_px: int = Field(default=1600, ge=512, le=4096)
    # "thread": one background worker reads receipts one at a time, in upload order (normal use).
    # "inline": read during the request (tests only — keeps them deterministic).
    receipt_queue_mode: str = Field(default="thread", pattern="^(thread|inline)$")

    # --- Auth ---
    jwt_secret: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 8
    # Development only: at startup, if the default company has no owner, this account is promoted
    # (or created with ADMIN_PASSWORD). Ignored in production, where owners are created only by
    # scripts/companies.py and scripts/recover_owner.py (main.bootstrap_default_owner).
    admin_email: str = ""
    admin_password: str = ""
    # System-generated temporary passwords (new accounts, admin resets) stop working after this long.
    temp_password_hours: int = Field(default=72, ge=1, le=720)

    # --- Website inquiries (Contact Us / Free Business Assessment) ---
    # Email alerts go to INQUIRY_NOTIFY_TO (comma-separated) through this SMTP server. Leave SMTP_HOST
    # blank to skip email; submissions are still saved and shown in the admin portal.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    # true = implicit TLS (usually port 465); false = STARTTLS (usually port 587).
    smtp_use_ssl: bool = False
    smtp_from: str = ""
    inquiry_notify_to: str = ""
    # Spam brake: submissions accepted from one IP address per hour.
    inquiry_max_per_ip_per_hour: int = Field(default=5, ge=1, le=100)

    # --- Product landing page: Book a demo / Ask us anything (platform leads, no company) ---
    # Where new leads are emailed. Blank = leads are saved but not emailed.
    platform_contact_email: str = ""
    # Spam brake: lead submissions accepted from one IP address per hour.
    lead_max_per_ip_per_hour: int = Field(default=5, ge=1, le=100)
    # Key for the hashed IPs kept by the landing-page forms' rate limit (services/leads.ip_hash).
    # Empty: a key derived from JWT_SECRET. Set your own in production.
    ip_hash_secret: str = ""
    # Fernet key that encrypts the company's bank details for invoices (services/bank_details.py).
    # Empty: bank details can't be saved. Moves to the secrets manager in P4-05.
    invoice_bank_key: str = ""

    # Address people use to open the app (e.g. https://receivables.example.com), for links in
    # emails. Blank = emails are sent without links.
    app_base_url: str = ""

    # --- CORS (explicit allowlist, comma-separated) ---
    cors_origins: str = "http://localhost:5173"

    # --- Timesheets ---
    # Overtime = hours beyond the weekly limit (US federal FLSA rule: 40h per Sunday-Saturday week).
    # Optional daily rule (e.g. California): set TIMESHEET_DAILY_REGULAR_HOURS=8. Blank/unset = off.
    timesheet_daily_regular_hours: int | None = Field(default=None, ge=1, le=24)
    timesheet_weekly_regular_hours: int = Field(default=40, ge=1, le=168)

    @field_validator("timesheet_daily_regular_hours", mode="before")
    @classmethod
    def _blank_is_off(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v

    # --- Email delivery and timesheet reminders ---
    # Background mail worker: retries emails the mail server rejected, and sends the reminders.
    email_worker_enabled: bool = True
    # On these days (mon..sun, comma-separated), from this hour in REMINDER_TIMEZONE, every active
    # employee gets one reminder email to submit their timesheet. Blank days = no reminders.
    timesheet_reminder_days: str = "thu,fri"
    timesheet_reminder_hour: int = Field(default=9, ge=0, le=23)
    reminder_timezone: str = "America/Chicago"
    # On these days, from this hour in REMINDER_TIMEZONE, admins get one summary of everything still
    # waiting for them (timesheets, advances, pay-rate requests). Blank days = no summaries.
    admin_digest_days: str = "fri,sat,sun"
    admin_digest_hour: int = Field(default=9, ge=0, le=23)

    # --- LLM (provider-agnostic) ---
    # ollama | google_genai | anthropic | bedrock_converse | openai | mock
    llm_provider: str = "ollama"
    llm_model: str = "qwen2.5vl:7b"
    # Optional separate (cheaper, text-only) model for categorisation; blank = reuse llm_model
    llm_text_model: str = ""
    llm_temperature: float = 0.0
    llm_timeout_seconds: int = 180
    llm_max_retries: int = 2
    ollama_base_url: str = "http://localhost:11434"

    def sqlalchemy_url(self) -> URL:
        """Database URL for SQLAlchemy. No defaults for credentials — they never live in code."""
        if self.database_url:
            return make_url(self.database_url)
        if self.postgres_db and self.postgres_user:
            return URL.create(
                "postgresql+pg8000",
                username=self.postgres_user,
                password=self.postgres_password or None,
                host=self.postgres_host,
                port=self.postgres_port,
                database=self.postgres_db,
            )
        raise RuntimeError(
            "Database not configured. In backend/.env set POSTGRES_DB, POSTGRES_USER and "
            "POSTGRES_PASSWORD (plus POSTGRES_HOST/POSTGRES_PORT if not localhost:5432)."
        )

    def app_sqlalchemy_url(self) -> URL:
        """Database URL the running app connects with: the admin URL with APP_DB_USER's login swapped
        in. Unchanged when APP_DB_USER is unset or on SQLite (which has no logins)."""
        url = self.sqlalchemy_url()
        if not self.app_db_user or url.get_backend_name() == "sqlite":
            return url
        return url.set(username=self.app_db_user, password=self.app_db_password or None)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def inquiry_recipients(self) -> list[str]:
        return [a.strip() for a in self.inquiry_notify_to.split(",") if a.strip()]

    @property
    def reminder_weekdays(self) -> set[int]:
        """TIMESHEET_REMINDER_DAYS as date.weekday() numbers (Monday = 0)."""
        return _weekdays(self.timesheet_reminder_days)

    @property
    def admin_digest_weekdays(self) -> set[int]:
        """ADMIN_DIGEST_DAYS as date.weekday() numbers (Monday = 0)."""
        return _weekdays(self.admin_digest_days)


@lru_cache
def get_settings() -> Settings:
    return Settings()


class NotDevelopment(RuntimeError):
    """A development-only tool was started while APP_ENV is not "development"."""


def require_development() -> None:
    """Call first in any tool that creates or wipes data (the seed script), so it can never run
    against a production database by accident."""
    if get_settings().app_env != "development":
        raise NotDevelopment("This only runs when APP_ENV=development (backend/.env). Nothing was changed.")
