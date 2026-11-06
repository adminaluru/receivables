"""The one-off migrate step — run before the web app starts, on the admin login (the compose `migrate`
service does this on every deploy):

    python -m scripts.migrate                       Check settings, set up the app's login, migrate, grant, check
    python -m scripts.migrate --reset-app-password  The same, and set APP_DB_PASSWORD on the app's login

Only this step holds the admin password; the web app (MIGRATE_ON_STARTUP off) never does. Order:
the app's login first (migration 0017 grants to it), then the migrations, then rights on every table
and the row-level security checks (scripts/db_bootstrap.py). Exits 1 on any problem, so the web app
is never started on a database that failed a check.
"""
import argparse
import sys

from app.config import get_settings
from app.db import admin_engine, use_admin_login
from app.migrations import migrate
from app.startup_checks import database_login_problems
from scripts import db_bootstrap


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate the database and set up the app's login (admin login).")
    parser.add_argument("--reset-app-password", action="store_true", help="set APP_DB_PASSWORD on the app's login")
    args = parser.parse_args(argv)
    s = get_settings()
    if s.app_env != "development":
        problems = database_login_problems(s)  # this step holds both passwords, so every check runs here
        if problems:
            print("Refusing to migrate outside development: " + "; ".join(problems) + ".")
            return 1
    use_admin_login()
    with admin_engine() as engine:
        if s.app_db_user:
            with engine.begin() as conn:
                print(f"App login {s.app_db_user}: {db_bootstrap.bootstrap(conn, reset_password=args.reset_app_password)}.")
        migrate(engine)
        print("Database migrated to the latest version.")
        if not s.app_db_user:
            print("APP_DB_USER is not set (development only): no app login to set up.")
            return 0
        with engine.begin() as conn:
            problems = db_bootstrap.grant_and_check(conn)
    for problem in problems:
        print(f"  PROBLEM: {problem}")
    print("All checks passed." if not problems else f"{len(problems)} problem(s): the web app must not start.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
