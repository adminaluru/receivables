"""Platform admin accounts — run ONLY on the server, from the backend folder. There is no API for
this, and platform admins can't sign in on the web yet (that comes with the platform UI).

    python -m scripts.platform_admin create --email you@example.com --name "Your Name"
        Create a platform admin. The password is typed at the prompt, never shown or logged.

    python -m scripts.platform_admin reset-password --email you@example.com
        Set a new password (signs that platform admin out everywhere).

    python -m scripts.platform_admin list
        Show the platform admins (email, name, active).

Platform admins are not tied to any company and are never in a company's user list: they run the
platform (create companies and their owners). Passwords are hashed with the app's own method.
"""
import argparse
import logging
import sys

from sqlalchemy import select

from app.db import session_factory, use_admin_login
from app.models import PlatformAdmin
from app.security import hash_password
from app.services.users import normalise_email
from scripts.recover_owner import prompt_password

logger = logging.getLogger("platform_admin")


def _get(db, email: str) -> PlatformAdmin | None:  # noqa: ANN001
    return db.scalar(select(PlatformAdmin).where(PlatformAdmin.email == email))


def create(email: str, name: str, password: str | None = None) -> int:
    normalised = normalise_email(email)
    if "@" not in normalised:
        print("Enter a valid email address.")
        return 1
    with session_factory()() as db:
        if _get(db, normalised) is not None:
            print(f"{normalised} is already a platform admin.")
            return 1
        db.add(PlatformAdmin(email=normalised, full_name=name.strip(), is_active=True, token_version=0,
                             password_hash=hash_password(password or prompt_password())))
        db.commit()
    logger.warning("Platform admin created: %s", normalised)  # recorded in the server log
    print(f"Done. {normalised} is a platform admin.")
    return 0


def reset_password(email: str, password: str | None = None) -> int:
    normalised = normalise_email(email)
    with session_factory()() as db:
        admin = _get(db, normalised)
        if admin is None:
            print(f"{normalised} is not a platform admin.")
            return 1
        admin.password_hash = hash_password(password or prompt_password())
        admin.is_active = True
        admin.token_version += 1
        db.commit()
    logger.warning("Platform admin password reset: %s", normalised)
    print("Done. The new password is set.")
    return 0


def list_admins() -> int:
    with session_factory()() as db:
        admins = list(db.scalars(select(PlatformAdmin).order_by(PlatformAdmin.email)))
    if not admins:
        print("No platform admins yet. Create one with: python -m scripts.platform_admin create --email ...")
    for a in admins:
        print(f"{a.email:40} {a.full_name:30} {'active' if a.is_active else 'deactivated'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Platform admin accounts (server only).")
    sub = parser.add_subparsers(dest="command", required=True)
    create_cmd = sub.add_parser("create", help="create a platform admin")
    create_cmd.add_argument("--email", required=True)
    create_cmd.add_argument("--name", default="")
    reset_cmd = sub.add_parser("reset-password", help="set a new password for a platform admin")
    reset_cmd.add_argument("--email", required=True)
    sub.add_parser("list", help="list platform admins")
    args = parser.parse_args(argv)
    if args.command == "create":
        return create(args.email, args.name)
    if args.command == "reset-password":
        return reset_password(args.email)
    return list_admins()


if __name__ == "__main__":
    use_admin_login()  # a person on the server: the admin login, not the app's restricted one
    sys.exit(main())
