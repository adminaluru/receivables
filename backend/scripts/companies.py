"""Companies — run ONLY on the server, from the backend folder. There is no API for this yet (the
platform page, P7-06a, does the same).

    python -m scripts.companies create --name "Acme Inc" --slug acme \\
            --owner-email jo@acme.com --owner-name "Jo Smith" --by you@platform.com
        Create a company and its owner. The owner's temporary password is emailed to them and never
        shown here; they choose their own at first sign-in. --by is the platform admin doing it
        (scripts/platform_admin.py). Without email (SMTP_* in .env) nothing is created.

    python -m scripts.companies list
        Show every company (slug, name, status, owner).

The owner's account is created inside the new company with an audit entry in its trail. Its email
must not belong to any account in any company (one email = one account).
"""
import argparse
import logging
import sys

from sqlalchemy import select

from app.db import session_factory, use_admin_login
from app.errors import InvalidInput
from app.models import Company, PlatformAdmin
from app.platform import companies as platform_companies
from app.repositories.users import UserRepository
from app.services import email_outbox
from app.services.users import normalise_email

logger = logging.getLogger("companies")

NO_EMAIL = platform_companies.NO_EMAIL


def _active_platform_admin(db, email: str) -> PlatformAdmin | None:  # noqa: ANN001
    admin = db.scalar(select(PlatformAdmin).where(PlatformAdmin.email == normalise_email(email)))
    return admin if admin is not None and admin.is_active else None


def create(name: str, slug: str, owner_email: str, owner_name: str, by: str) -> int:
    """The same code as the platform page's Add a company (app/platform/companies.py); the email is
    then sent straight away (the mail worker retries it if that fails)."""
    with session_factory()() as db:
        admin = _active_platform_admin(db, by)
        if admin is None:
            print(f"{by} is not an active platform admin (see scripts/platform_admin.py).")
            return 1
        try:
            created = platform_companies.add_company(db, name=name, slug=slug, owner_email=owner_email,
                                                     owner_name=owner_name, admin=admin, ip="command line")
        except InvalidInput as exc:
            print(exc.message)
            return 1
    slug, email = slug.strip().lower(), normalise_email(owner_email)
    logger.warning("Company %s (%s) created by platform admin %s; owner %s", slug, name.strip(), admin.email, email)
    sent = created.email_id is not None and email_outbox.deliver(created.email_id)
    print(f"Done. {name.strip()} ({slug}) is created and {email} is its owner.")
    print(f"Their temporary password was emailed to {email}." if sent else
          f"The email to {email} couldn't go out yet; it is queued and the mail worker retries it.")
    return 0


def list_companies() -> int:
    with session_factory()() as db:
        users = UserRepository(db)
        rows = [(c, users.get_owner(c.id)) for c in db.scalars(select(Company).order_by(Company.slug))]
    for company, owner in rows:
        print(f"{company.slug:20} {company.name:30} {company.status:10} {owner.email if owner else '(no owner)'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Companies (server only).")
    sub = parser.add_subparsers(dest="command", required=True)
    create_cmd = sub.add_parser("create", help="create a company and its owner")
    create_cmd.add_argument("--name", required=True, help="the company's name, e.g. \"Acme Inc\"")
    create_cmd.add_argument("--slug", required=True, help="short unique id, e.g. acme")
    create_cmd.add_argument("--owner-email", required=True)
    create_cmd.add_argument("--owner-name", default="")
    create_cmd.add_argument("--by", required=True, help="your platform admin email")
    sub.add_parser("list", help="list companies")
    args = parser.parse_args(argv)
    if args.command == "create":
        return create(args.name, args.slug, args.owner_email, args.owner_name, args.by)
    return list_companies()


if __name__ == "__main__":
    use_admin_login()  # a person on the server: the admin login, not the app's restricted one
    sys.exit(main())
