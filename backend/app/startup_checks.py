"""Settings that must be right before anything runs outside development. Used by the web app at
startup (main.py) and by the one-off migrate step (scripts/migrate.py), so they live apart from the
web app and the step can use them without loading it."""
from urllib.parse import urlsplit

from app.config import Settings

# Compared case-insensitively. Blank counts too: a database login must always have a password.
_WEAK_DB_PASSWORDS = {"", "admin", "changeme", "change-me", "password", "postgres"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def database_login_problems(s: Settings, *, holds_admin_password: bool = True) -> list[str]:
    """Outside development the app must connect with its own restricted login, never the admin one.
    Compares the raw configured values (APP_DB_USER / APP_DB_PASSWORD against POSTGRES_USER /
    POSTGRES_PASSWORD, or the login in DATABASE_URL): refused if the user names match (any case)
    OR the passwords match. Messages never include a password.
    `holds_admin_password=False`: the web app without migrations, which must not have the admin
    password at all (admin_password_problem); the password checks run in the migrate step instead."""
    admin = s.sqlalchemy_url()
    admin_user, admin_password = admin.username or "", admin.password or ""
    problems = []
    if not s.app_db_user:
        problems.append("APP_DB_USER is not set: the app would connect with the admin login")
    elif s.app_db_user.lower() == admin_user.lower():
        problems.append(f"APP_DB_USER is the admin login ({admin_user})")
    passwords = [("APP_DB_PASSWORD", s.app_db_password)]
    if holds_admin_password:
        if s.app_db_password and s.app_db_password == admin_password:
            problems.append("APP_DB_PASSWORD is the same as the admin login's password")
        passwords.append(("the admin login's password", admin_password))
    for name, password in passwords:
        if password.strip().lower() in _WEAK_DB_PASSWORDS:
            problems.append(f"{name} is blank or a well-known default")
    return problems


def admin_password_problem(s: Settings) -> str | None:
    """With MIGRATE_ON_STARTUP off, migrations run as a separate step, so the internet-facing app has
    no use for the admin password: having it there at all is refused."""
    if s.sqlalchemy_url().password:
        return ("the admin login's password is set (POSTGRES_PASSWORD, or a password in DATABASE_URL), but "
                "MIGRATE_ON_STARTUP is off: give it only to the migrate step, never to the web app")
    return None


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


def email_allowlist_problem(s: Settings) -> str | None:
    """The public demo's seeded people have .example addresses, but visitors can type any address (a
    new user, a client contact): in demo, email may only go to the people on EMAIL_ALLOWLIST."""
    if s.is_demo and not s.email_allowlist.strip():
        return "EMAIL_ALLOWLIST is blank: in APP_ENV=demo, email may only go to listed addresses and domains"
    return None
