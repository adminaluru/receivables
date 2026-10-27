"""Companies — run ONLY on the server, from the backend folder. There is no API for this yet (the
platform UI comes later).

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
import re
import sys

from sqlalchemy import select

from app import mailer
from app.db import session_factory, use_admin_login
from app.models import AuditAction, Company, CompanyStatus, PlatformAdmin, Role, User
from app.repositories.companies import CompanyRepository
from app.repositories.users import UserRepository
from app.services import audit, notifications
from app.services.users import issue_temp_password, normalise_email

logger = logging.getLogger("companies")

# Lowercase letters and digits, hyphens between them: "acme", "acme-inc".
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SLUG_MAX = 60
NO_EMAIL = "Email isn't set up (SMTP_* in .env), so the owner's temporary password can't be sent."


def _active_platform_admin(db, email: str) -> PlatformAdmin | None:  # noqa: ANN001
    admin = db.scalar(select(PlatformAdmin).where(PlatformAdmin.email == normalise_email(email)))
    return admin if admin is not None and admin.is_active else None


def create(name: str, slug: str, owner_email: str, owner_name: str, by: str) -> int:
    name, slug, email = name.strip(), slug.strip().lower(), normalise_email(owner_email)
    if not name:
        print("Enter the company's name.")
        return 1
    if not _SLUG.fullmatch(slug) or len(slug) > _SLUG_MAX:
        print("The slug must be lowercase letters and digits, with hyphens between them (e.g. acme or acme-inc).")
        return 1
    if "@" not in email:
        print("Enter a valid email address for the owner.")
        return 1
    if not mailer.is_configured():
        print(NO_EMAIL + " Nothing was created.")
        return 1
    with session_factory()() as db:
        admin = _active_platform_admin(db, by)
        if admin is None:
            print(f"{by} is not an active platform admin (see scripts/platform_admin.py).")
            return 1
        companies, users = CompanyRepository(db), UserRepository(db)
        if companies.get_by_slug(slug) is not None:
            print(f"Another company already has the slug {slug!r}.")
            return 1
        if users.get_by_email(email) is not None:
            print(f"{email} already has an account (one email = one account, across all companies).")
            return 1
        company = companies.stage(Company(name=name, slug=slug, status=CompanyStatus.ACTIVE, display_name=name,
                                          logo_path="", primary_color="", email_sender_name=name))
        owner = users.stage(User(company_id=company.id, email=email, full_name=owner_name.strip(), role=Role.OWNER,
                                 password_hash="!", token_version=0))
        issued = issue_temp_password(owner)
        audit.record(db, f"platform admin {admin.email}", AuditAction.CREATED, owner,
                     {"company": name, "email": email, "full_name": owner.full_name, "role": Role.OWNER,
                      "temporary_password_expires_at": issued.expires_at})
        users.save()
        owner_id = owner.id
    logger.warning("Company %s (%s) created by platform admin %s; owner %s", slug, name, admin.email, email)
    sent = notifications.temporary_password(owner_id, notifications.PLATFORM_TEAM, issued.password,
                                            issued.expires_at, "company_created")
    print(f"Done. {name} ({slug}) is created and {email} is its owner.")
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
