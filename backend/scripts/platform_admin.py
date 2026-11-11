"""Platform admin accounts — run ONLY on the server, from the backend folder. There is no API for
this, and platform admins can't sign in on the web yet (that comes with the platform UI).

    python -m scripts.platform_admin create --email you@example.com --name "Your Name"
        Create a platform admin. The password is typed at the prompt, never shown or logged.

    python -m scripts.platform_admin reset-password --email you@example.com
        Set a new password (signs that platform admin out everywhere).

    python -m scripts.platform_admin list
        Show the platform admins (email, name, active).

Agents (Phase 6 Step 5), until the platform screen (P7-06a) has them:

    python -m scripts.platform_admin agents-off            Switch every company's agents off (no restart needed)
    python -m scripts.platform_admin agents-on             ... and on again
    python -m scripts.platform_admin agents-restart --company SLUG [--agent NAME]
        Start a company's stopped agents again (all, or one), as the platform owner. Audited.
    python -m scripts.platform_admin ai-limit --company SLUG [--dollars 25 | --dollars default]
        Show a company's monthly AI limit and this month's spend, or set it ("default" = the
        environment's default: none on the laptop, $10 in the demo, $25 in production).

Platform admins are not tied to any company and are never in a company's user list: they run the
platform (create companies and their owners). Passwords are hashed with the app's own method.
"""
import argparse
import logging
import sys

from sqlalchemy import select

from app.db import session_factory, use_admin_login
from app.models import Company, PlatformAdmin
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


BY = "command line"


def _company(db, slug: str) -> Company | None:  # noqa: ANN001
    company = db.scalar(select(Company).where(Company.slug == slug))
    if company is None:
        print(f"No company with the slug {slug!r}.")
    return company


def agents_switch(off: bool) -> int:
    from app.services import agent_controls
    with session_factory()() as db:
        agent_controls.set_platform_switch(db, agents_off=off, by=BY)
    logger.warning("Agents switched %s for the whole platform", "OFF" if off else "on")
    print(f"Done. Agents are {'OFF for every company' if off else 'on'} (no restart needed).")
    return 0


def agents_restart(slug: str, agent: str | None) -> int:
    from app.services import agent_controls
    with session_factory()() as db:
        company = _company(db, slug)
        if company is None:
            return 1
        agent_controls.restart_by_platform(db, company, agent, BY)
    print(f"Done. {'Every agent' if agent is None else agent} of {slug} can run again.")
    return 0


def ai_limit(slug: str, dollars: str | None) -> int:
    from app.agents.core import budget
    with session_factory()() as db:
        company = _company(db, slug)
        if company is None:
            return 1
        if dollars is not None:
            if dollars == "default":
                company.ai_monthly_limit_cents = None
            else:
                try:
                    cents = round(float(dollars) * 100)
                except ValueError:
                    print('Give the limit in dollars, e.g. --dollars 25, or --dollars default.')
                    return 1
                if cents < 0:
                    print("The limit can't be negative.")
                    return 1
                company.ai_monthly_limit_cents = cents
            db.commit()
            logger.warning("AI limit for %s set to %s", slug, dollars)
        cap = budget.limit_cents(company)
        spent = budget.spent_micros(db, company) / 1_000_000
        own = "" if company.ai_monthly_limit_cents is not None else " (the default)"
        print(f"{slug}: limit {'none' if cap is None else f'${cap / 100:,.2f}'}{own}; spent this month ${spent:,.4f}.")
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
    sub.add_parser("agents-off", help="switch every company's agents off")
    sub.add_parser("agents-on", help="switch agents on again")
    restart_cmd = sub.add_parser("agents-restart", help="start a company's stopped agents again")
    restart_cmd.add_argument("--company", required=True)
    restart_cmd.add_argument("--agent", default=None)
    limit_cmd = sub.add_parser("ai-limit", help="show or set a company's monthly AI limit")
    limit_cmd.add_argument("--company", required=True)
    limit_cmd.add_argument("--dollars", default=None)
    args = parser.parse_args(argv)
    if args.command == "create":
        return create(args.email, args.name)
    if args.command == "reset-password":
        return reset_password(args.email)
    if args.command in ("agents-off", "agents-on"):
        return agents_switch(args.command == "agents-off")
    if args.command == "agents-restart":
        return agents_restart(args.company, args.agent)
    if args.command == "ai-limit":
        return ai_limit(args.company, args.dollars)
    return list_admins()


if __name__ == "__main__":
    use_admin_login()  # a person on the server: the admin login, not the app's restricted one
    sys.exit(main())
