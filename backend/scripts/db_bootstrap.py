"""Set up and check the app's restricted database login — run on the server, from the backend folder,
on the admin login. Replaces the manual SQL that technical-notes used to list.

    python -m scripts.db_bootstrap --check                Only check; change nothing; exit 1 on a problem
    python -m scripts.db_bootstrap                        Create the login if missing, grant, check
    python -m scripts.db_bootstrap --reset-app-password   The same, and set APP_DB_PASSWORD on the login

Normally it runs inside the migrate step (python -m scripts.migrate). Safe to run any number of times.

* The login (APP_DB_USER) is created NOSUPERUSER NOBYPASSRLS, so row-level security always applies to it.
* Its PASSWORD IS SET ONLY WHEN IT IS CREATED. Later runs never change it, so a routine deploy can't
  silently overwrite or rotate it; changing it is a deliberate --reset-app-password. The password is
  sent as a SCRAM-SHA-256 verifier (like psql's \\password), never as plain text the server could log.
* Rights: read and write rows on every table, and use every sequence — except the leads tables, which
  keep migration 0017's narrower rights (the app may only add a lead, never read one), and
  platform_audit (migration 0035: add and read only). It may run the platform functions of 0035. Default
  privileges for the admin login (whichever role it is: not hard-coded to "postgres") cover the tables
  and sequences future migrations create.
* Checks: the login exists, can't skip row-level security, owns nothing, has the leads and
  platform_audit rights exactly, may run the platform functions,
  and every company table has row-level security enabled AND forced.
Works with an admin that is not a superuser but has CREATEROLE and owns the tables (Azure Flexible).
"""
import argparse
import base64
import hashlib
import hmac
import os
import re
import sys
import unicodedata

from sqlalchemy import Connection, text

from app.config import get_settings

_ROLE_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_ROW_RIGHTS = "SELECT, INSERT, UPDATE, DELETE"
_SEQUENCE_RIGHTS = "USAGE, SELECT, UPDATE"
# Narrower than "read and write rows" (migration 0017), re-applied after every blanket grant.
NARROW = {"leads": "INSERT", "lead_rate_limits": "SELECT, INSERT, DELETE",
          "platform_audit": "SELECT, INSERT"}  # migration 0035: the platform trail is never changed
# The platform pages' only way across companies (migration 0035): the app login may run them.
PLATFORM_FUNCTIONS = ("platform_company_list()", "platform_health()", "platform_email_taken(text)",
                      "platform_slug_taken(text)")


def scram_sha256(password: str, iterations: int = 4096) -> str:
    """The verifier PostgreSQL stores for a password (RFC 5802/7677), so the password itself never
    travels in a CREATE/ALTER ROLE statement."""
    salt = os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", unicodedata.normalize("NFKC", password).encode(), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", "sha256").digest()
    server_key = hmac.new(salted, b"Server Key", "sha256").digest()
    b64 = lambda raw: base64.b64encode(raw).decode()  # noqa: E731
    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(hashlib.sha256(client_key).digest())}:{b64(server_key)}"


def _role(name: str) -> str:
    """A plain lower-case role name, double-quoted for SQL (nothing else is ever put in a statement)."""
    if not _ROLE_NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not a plain lower-case role name")
    return f'"{name}"'


def ensure_app_login(conn: Connection, name: str, password: str, *, reset_password: bool = False) -> str:
    """Create the login if it doesn't exist. Returns what happened: "created", "password reset" or "kept"."""
    role = _role(name)
    exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": name}).scalar()
    if exists and not reset_password:
        return "kept"
    if not password:
        raise ValueError("APP_DB_PASSWORD is empty: the app's login needs a password")
    verifier = scram_sha256(password)  # only base64 and "$:" characters: safe inside the quotes
    if exists:
        conn.exec_driver_sql(f"ALTER ROLE {role} PASSWORD '{verifier}'")
        return "password reset"
    conn.exec_driver_sql(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE "
                         f"NOREPLICATION PASSWORD '{verifier}'")
    return "created"


def grant_default_privileges(conn: Connection, app: str, admin: str) -> None:
    """Tables and sequences the admin login creates later (future migrations) are usable at once."""
    conn.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {_role(admin)} IN SCHEMA public "
                         f"GRANT {_ROW_RIGHTS} ON TABLES TO {_role(app)}")
    conn.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {_role(admin)} IN SCHEMA public "
                         f"GRANT {_SEQUENCE_RIGHTS} ON SEQUENCES TO {_role(app)}")


def grant(conn: Connection, app: str, database: str) -> None:
    """Rights on everything that exists now, then the narrow tables put back to their narrow rights."""
    role = _role(app)
    conn.exec_driver_sql(f'GRANT CONNECT ON DATABASE "{database}" TO {role}')
    conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {role}")
    conn.exec_driver_sql(f"GRANT {_ROW_RIGHTS} ON ALL TABLES IN SCHEMA public TO {role}")
    conn.exec_driver_sql(f"GRANT {_SEQUENCE_RIGHTS} ON ALL SEQUENCES IN SCHEMA public TO {role}")
    for table, rights in NARROW.items():
        if conn.execute(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}).scalar() is None:
            continue  # not created yet (an older database)
        conn.exec_driver_sql(f"REVOKE ALL ON {table} FROM {role}")
        conn.exec_driver_sql(f"GRANT {rights} ON {table} TO {role}")
        conn.exec_driver_sql(f"REVOKE ALL ON SEQUENCE {table}_id_seq FROM {role}")
        conn.exec_driver_sql(f"GRANT USAGE ON SEQUENCE {table}_id_seq TO {role}")
    for signature in PLATFORM_FUNCTIONS:
        if conn.execute(text("SELECT to_regprocedure(:f)"), {"f": signature}).scalar() is not None:
            conn.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {signature} TO {role}")


def _company_tables() -> list[str]:
    from app import models  # noqa: F401  (registers the tables)
    from app.db import Base
    from app.models import CompanyOwned
    return sorted(m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, CompanyOwned))


def check(conn: Connection, app: str) -> list[str]:
    """Everything that must hold for row-level security to protect the data. Empty = all good."""
    _role(app)
    login = conn.execute(text("SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolcanlogin "
                              "FROM pg_roles WHERE rolname = :n"), {"n": app}).first()
    if login is None:
        return [f"the app's login {app} does not exist"]
    problems = [f"the app's login can {what}" for flag, what in zip(
        login[:4], ("act as superuser", "skip row-level security", "create roles", "create databases")) if flag]
    if not login.rolcanlogin:
        problems.append("the app's login can't log in")
    owned = conn.execute(text("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                              "WHERE n.nspname = 'public' AND pg_get_userbyid(c.relowner) = :n"), {"n": app}).scalars().all()
    if owned:
        problems.append(f"the app's login owns {', '.join(sorted(owned))} (owners can change the rules)")
    for table in _company_tables():
        row = conn.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                                "WHERE oid = to_regclass(:t)"), {"t": f"public.{table}"}).first()
        if row is None:
            problems.append(f"{table} is missing")
        elif not (row.relrowsecurity and row.relforcerowsecurity):
            problems.append(f"{table} does not have row-level security enabled and forced")
    for table, rights in NARROW.items():
        if conn.execute(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}).scalar() is None:
            continue
        allowed = {r.strip() for r in rights.split(",")}
        for right in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            has = conn.execute(text("SELECT has_table_privilege(:n, :t, :r)"),
                               {"n": app, "t": f"public.{table}", "r": right}).scalar()
            if has != (right in allowed):
                problems.append(f"the app's login {'has' if has else 'lacks'} {right} on {table}")
    for signature in PLATFORM_FUNCTIONS:
        if conn.execute(text("SELECT to_regprocedure(:f)"), {"f": signature}).scalar() is None:
            continue
        if not conn.execute(text("SELECT has_function_privilege(:n, :f, 'EXECUTE')"),
                            {"n": app, "f": signature}).scalar():
            problems.append(f"the app's login can't run {signature}")
    return problems


def bootstrap(conn: Connection, *, reset_password: bool = False) -> str:
    """Before migrating: the login (migration 0017 grants to it) and the default privileges."""
    s = get_settings()
    admin = s.sqlalchemy_url().username or ""
    outcome = ensure_app_login(conn, s.app_db_user, s.app_db_password, reset_password=reset_password)
    grant_default_privileges(conn, s.app_db_user, admin)
    return outcome


def grant_and_check(conn: Connection) -> list[str]:
    """After migrating: rights on every table that now exists, then the checks."""
    s = get_settings()
    grant(conn, s.app_db_user, s.sqlalchemy_url().database or "")
    return check(conn, s.app_db_user)


def main(argv: list[str] | None = None) -> int:
    from app.db import admin_engine, use_admin_login

    parser = argparse.ArgumentParser(description="Set up and check the app's restricted database login.")
    parser.add_argument("--check", action="store_true", help="only check; change nothing")
    parser.add_argument("--reset-app-password", action="store_true", help="set APP_DB_PASSWORD on the login")
    args = parser.parse_args(argv)
    if not get_settings().app_db_user:
        print("APP_DB_USER is not set: nothing to set up (the app would use the admin login).")
        return 1
    use_admin_login()
    with admin_engine() as engine, engine.begin() as conn:
        if not args.check:
            print(f"App login {get_settings().app_db_user}: {bootstrap(conn, reset_password=args.reset_app_password)}.")
            problems = grant_and_check(conn)
        else:
            problems = check(conn, get_settings().app_db_user)
    for problem in problems:
        print(f"  PROBLEM: {problem}")
    print("All checks passed." if not problems else f"{len(problems)} problem(s).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
