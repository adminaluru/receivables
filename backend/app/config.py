"""Central settings. Every value comes from environment / backend/.env — nothing is hardcoded.

The .env path is pinned to this file's location, so it resolves correctly no matter
which directory uvicorn, pytest or a script is launched from.

During a test run (HOURWISELY_TEST_RUN=1, set by tests/conftest.py and passed down to any app
process a test starts) backend/.env is never read: the laptop runs the tests exactly as CI does,
from the environment only (tests/conftest.py loads backend/.env.test into it). And the app opens
no database whose name doesn't end in "_test" (app/db.py), so a test can never reach a real one.
"""
import os
from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"
TEST_RUN_FLAG = "HOURWISELY_TEST_RUN"


def is_test_run() -> bool:
    """True inside a test run (tests/conftest.py sets HOURWISELY_TEST_RUN=1). Setting it by hand only
    makes the app stricter: no backend/.env, and only *_test databases."""
    return os.environ.get(TEST_RUN_FLAG) == "1"


def _networks(value: str) -> list[IPv4Network | IPv6Network]:
    """"172.30.0.0/24, 10.1.2.3" -> networks (a bare address is a /32 or /128)."""
    return [ip_network(part.strip(), strict=False) for part in value.split(",") if part.strip()]


DAY_CODES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # index = date.weekday()


def weekdays(value: str) -> set[int]:
    """"thu, Friday" -> {3, 4} (date.weekday(), Monday = 0). Unknown names are ignored."""
    days = (d.strip().lower()[:3] for d in value.split(","))
    return {DAY_CODES.index(d) for d in days if d in DAY_CODES}


def day_codes(value: str) -> str:
    """"Friday, thu" -> "thu,fri": the form stored on each company."""
    return ",".join(DAY_CODES[i] for i in sorted(weekdays(value)))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings,  # noqa: ANN001, ANN206
                                   file_secret_settings):
        """In a test run backend/.env is left out, however Settings is made (decided on every call)."""
        if is_test_run():
            return init_settings, env_settings, file_secret_settings
        return init_settings, env_settings, dotenv_settings, file_secret_settings

    # "production", "demo" or "development", spelt exactly. No default: a missing, blank or unknown
    # value refuses to start (fail closed). Only "development" relaxes the startup guards. "demo" is
    # production with fictional data: every production guard applies, plus the demo rules (is_demo).
    app_env: str = Field(pattern="^(production|demo|development)$")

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
    # Encryption between the app and the database server (both logins, and scripts/backup.py):
    #   disable      no encryption (the laptop, where the database is on the same machine)
    #   require      encrypted; the server's certificate is not checked
    #   verify-full  encrypted, and the server must prove it is the right one: its certificate is
    #                checked against POSTGRES_SSLROOTCERT and its name against POSTGRES_HOST
    # Same meanings as PostgreSQL's own sslmode. Azure PostgreSQL Flexible Server requires encryption.
    postgres_sslmode: str = Field(default="disable", pattern="^(disable|require|verify-full)$")
    postgres_sslrootcert: str = ""
    # Run database migrations when the app starts, on the admin login. Blank = on in development, off
    # everywhere else: there the one-off migrate step (python -m scripts.migrate) runs them, so the
    # internet-facing app never holds the admin password (it refuses to start if it has it).
    migrate_on_startup: bool | None = None
    # The restricted login the running app uses (no superuser, no BYPASSRLS, owns no tables), on the
    # same server and database. POSTGRES_* / DATABASE_URL stay the admin login: migrations and scripts.
    app_db_user: str = ""
    app_db_password: str = ""
    # Connections each database engine may hold (PostgreSQL): DB_POOL_SIZE kept open, plus up to
    # DB_MAX_OVERFLOW more at busy moments. The defaults are SQLAlchemy's own. The test suite sets
    # smaller ones, so its parallel workers fit under the server's max_connections (P6-19).
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    # LangGraph pause/resume state only (not app data).
    # Pilot/production: FastAPI also serves the built UI (frontend/dist) on the same port.
    serve_frontend: bool = False
    frontend_dist_dir: Path = BACKEND_DIR.parent / "frontend" / "dist"
    checkpoint_db_path: Path = BACKEND_DIR / "data" / "checkpoints.db"
    # Where uploaded files are kept (app/storage.py). Only "local" (disk under UPLOAD_DIR) exists today;
    # anything else refuses to start. Azure Blob or S3 arrives with the pilot's cloud (D1).
    file_storage: str = Field(default="local", pattern="^local$")
    upload_dir: Path = BACKEND_DIR / "data" / "uploads"
    # Folder holding pg_dump / pg_restore (scripts/backup.py), e.g. C:\Program Files\PostgreSQLin.
    # Blank = find them on PATH.
    pg_bin_dir: str = ""
    max_upload_mb: int = 10
    # Photos are shrunk to this longest side (pixels) before the AI reads them; the original is kept.
    # Sign-in limits: too many wrong passwords block that account / that IP for the window.
    login_max_failures_per_account: int = Field(default=5, ge=1, le=100)
    login_max_failures_per_ip: int = Field(default=20, ge=1, le=1000)
    login_window_minutes: int = Field(default=15, ge=1, le=1440)
    # Behind Cloudflare Tunnel every request comes from cloudflared, so the real visitor IP is in the
    # CF-Connecting-IP header. It is believed only when TRUST_CF_CONNECTING_IP=true AND the request
    # comes from TRUSTED_PROXY_NETWORKS (comma-separated, e.g. cloudflared's Docker network
    # 172.30.0.0/24); from anywhere else the header is ignored, so nobody can fake it. uvicorn's
    # --forwarded-allow-ips doesn't help here: it only reads X-Forwarded-For / X-Forwarded-Proto.
    trust_cf_connecting_ip: bool = False
    trusted_proxy_networks: str = ""
    model_image_max_px: int = Field(default=1600, ge=512, le=4096)
    # "thread": one background worker reads receipts one at a time, in upload order (normal use).
    # "inline": read during the request (tests only — keeps them deterministic).
    receipt_queue_mode: str = Field(default="thread", pattern="^(thread|inline)$")

    # --- Auth ---
    jwt_secret: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 8
    # How hard a password hash is to crack (bcrypt cost: each step up doubles the work). 12 is the
    # floor everywhere: a lower value refuses to start. Only the test suite can go lower, in code
    # (app.security.use_test_rounds), never through this setting.
    password_hash_rounds: int = Field(default=12, ge=12, le=31)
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
    # With SMTP_USE_SSL=false the connection is upgraded to encryption (STARTTLS) before anything is
    # sent. false ONLY for a local mail catcher (Mailpit in docker compose), which has no certificate.
    smtp_starttls: bool = True
    smtp_from: str = ""
    # Demo safety: when set, email goes ONLY to these addresses and domains (comma-separated, e.g.
    # "owner@hourwisely.com, @hourwisely.com"); every other recipient is dropped and logged as
    # suppressed. Domains match exactly (no subdomains); case is ignored. Blank = no filter.
    email_allowlist: str = ""
    # APP_ENV=demo: the one password every seeded account signs in with (scripts/seed.py, the nightly
    # reset). Only the seed step needs it, never the web app. At least 12 characters, and not the
    # development password written in the seed's code, which anyone with the code can read.
    demo_password: str = ""
    # APP_ENV=demo: when the nightly reset puts the demo back (scripts/demo_reset.py), "HH:MM" in
    # company time (America/Chicago). The demo banner shows it too.
    demo_reset_time: str = Field(default="03:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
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
    # --- Platform admin web sign-in (P7-06a, D-26) ---
    # The address the platform pages answer on (laptop: admin.localhost; production:
    # admin.hourwisely.com). Its own session cookie; the company app never answers there, and the
    # platform never answers anywhere else. Blank = no platform sign-in.
    platform_host: str = ""
    # Fernet key that encrypts each platform admin's authenticator secret. Blank = no platform sign-in.
    # Losing it means every authenticator is set up again (scripts/platform_admin.py totp-setup).
    platform_totp_key: str = ""
    platform_idle_minutes: int = Field(default=30, ge=1, le=240)
    platform_session_hours: int = Field(default=12, ge=1, le=72)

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

    @model_validator(mode="after")
    def _verify_full_needs_a_certificate(self) -> "Settings":
        if self.postgres_sslmode == "verify-full":
            if not self.postgres_sslrootcert:
                raise ValueError("POSTGRES_SSLMODE=verify-full needs POSTGRES_SSLROOTCERT (the server's CA certificate file)")
            if not Path(self.postgres_sslrootcert).is_file():
                raise ValueError(f"POSTGRES_SSLROOTCERT file not found: {self.postgres_sslrootcert}")
        return self

    @field_validator("trusted_proxy_networks")
    @classmethod
    def _valid_networks(cls, v: str) -> str:
        _networks(v)  # a typo refuses to start rather than silently trusting nothing (or too much)
        return v

    @field_validator("migrate_on_startup", mode="before")
    @classmethod
    def _blank_is_default(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v

    @property
    def is_demo(self) -> bool:
        return self.app_env == "demo"

    @property
    def platform_signin_problem(self) -> str | None:
        """Why the platform sign-in is off, or None when it is on. Off in the demo, always."""
        if self.is_demo:
            return "the demo has no platform sign-in"
        if not self.platform_host.strip():
            return "PLATFORM_HOST is not set"
        if not self.platform_totp_key.strip():
            return "PLATFORM_TOTP_KEY is not set"
        try:
            from cryptography.fernet import Fernet
            Fernet(self.platform_totp_key.strip().encode())
        except (ValueError, TypeError):
            return "PLATFORM_TOTP_KEY is not a valid key"
        return None

    @property
    def platform_hostname(self) -> str:
        return self.platform_host.strip().lower().split(":")[0]

    @property
    def migrate_at_startup(self) -> bool:
        return self.app_env == "development" if self.migrate_on_startup is None else self.migrate_on_startup

    @field_validator("timesheet_daily_regular_hours", mode="before")
    @classmethod
    def _blank_is_off(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v

    # --- Email delivery and timesheet reminders ---
    # Background mail worker: retries emails the mail server rejected, and sends the reminders.
    email_worker_enabled: bool = True
    # The platform defaults for a NEW company's reminder emails; each company then has its own
    # (Admin › Reminders), in its own time zone. On these days (mon..sun, comma-separated), from this
    # hour, every active employee gets one reminder email to submit their timesheet. Blank days = none.
    timesheet_reminder_days: str = "thu,fri"
    timesheet_reminder_hour: int = Field(default=9, ge=0, le=23)
    # The same for the admins' summary of everything still waiting for them (timesheets, advances,
    # pay-rate requests). Blank days = no summaries.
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

    # --- Agents (Phase 6 Step 5, P6-01c + P6-14) ---
    # The agent runner: a background thread that runs agent jobs (off in the tests, which call it directly).
    agent_runner_enabled: bool = True
    agent_runner_check_seconds: int = Field(default=15, ge=1, le=3600)
    # Time limits: one model call, and one whole job. A job over its limit ends "failed: timed out".
    agent_model_call_seconds: int = Field(default=120, ge=1, le=3600)
    agent_job_seconds: int = Field(default=600, ge=5, le=86400)
    # "Too many requests" from the model provider: wait 2, 4, 8 … seconds, at most this long in all,
    # then stop the run with "provider quota reached".
    agent_quota_wait_seconds: int = Field(default=60, ge=0, le=3600)
    # Full tool traces are deleted after this many days; run summaries are kept.
    agent_trace_days: int = Field(default=90, ge=1, le=3650)
    # Monthly AI cost limit per company, in US cents, unless the company has its own (set with
    # scripts/platform_admin.py). Blank = by environment: none on the laptop, $10 in the demo, $25 in production.
    ai_monthly_limit_cents_default: int | None = None
    # Price of the agents' text model, in US dollars per million tokens (0 for Ollama and mock).
    llm_price_input_per_mtok: float = Field(default=0.0, ge=0)
    llm_price_output_per_mtok: float = Field(default=0.0, ge=0)
    # Production only: the model providers allowed to receive real company data (D1). Comma-separated;
    # blank = none, so agents make no AI calls in production until one is approved.
    llm_production_providers: str = ""

    @field_validator("ai_monthly_limit_cents_default", mode="before")
    @classmethod
    def _blank_limit(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v

    @property
    def ai_limit_cents_default(self) -> int | None:
        """The monthly AI limit for a company with none of its own (D-25)."""
        if self.ai_monthly_limit_cents_default is not None:
            return self.ai_monthly_limit_cents_default
        return {"development": None, "demo": 1000}.get(self.app_env, 2500)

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
    def trusted_proxy_network_list(self) -> list[IPv4Network | IPv6Network]:
        return _networks(self.trusted_proxy_networks)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def inquiry_recipients(self) -> list[str]:
        return [a.strip() for a in self.inquiry_notify_to.split(",") if a.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def is_in_networks(host: str, networks: list[IPv4Network | IPv6Network]) -> bool:
    try:
        address = ip_address(host)
    except ValueError:  # "unknown", "testclient": never a trusted proxy
        return False
    return any(address in network for network in networks)


class NotDevelopment(RuntimeError):
    """A tool that creates or wipes data was started where it must not run."""


def require_development() -> None:
    """Call first in any tool that creates or wipes data (the seed script), so it can never run
    against a production database by accident."""
    if get_settings().app_env != "development":
        raise NotDevelopment("This only runs when APP_ENV=development (backend/.env). Nothing was changed.")


def require_demo_or_development() -> None:
    """The seed and its reset: the laptop and the public demo hold only fictional data, so both may
    wipe and recreate the seed companies. Production never."""
    if get_settings().app_env not in ("development", "demo"):
        raise NotDevelopment("This only runs when APP_ENV=development or APP_ENV=demo (backend/.env). "
                             "Nothing was changed.")
