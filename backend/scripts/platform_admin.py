"""Platform admin accounts — run ONLY on the server, from the backend folder. This is the backup way
in: everything here works with the web sign-in (P7-06a) off or broken.

    python -m scripts.platform_admin create --email you@example.com --name "Your Name"
        Create a platform admin. The password is typed at the prompt, never shown or logged.

    python -m scripts.platform_admin totp-setup --email you@example.com
        Set up the authenticator app (required for the web sign-in): shows a QR code and the key ONCE.
        Run it again for a lost or new phone: the old authenticator stops working at once and every
        session of that admin ends.

    python -m scripts.platform_admin reset-password --email you@example.com
        Set a new password (signs that platform admin out everywhere). There is no reset by email.

    python -m scripts.platform_admin unlock --email you@example.com
        Clear the failed sign-in tries that locked the account (5 in 15 minutes lock it).

    python -m scripts.platform_admin deactivate --email someone@example.com
        Switch a platform admin off; their open sessions end on their next request. Never the last
        active one.
    python -m scripts.platform_admin activate --email someone@example.com
        ... and on again.

    python -m scripts.platform_admin sign-out-all --email you@example.com
        End every web session of that admin.

    python -m scripts.platform_admin list
        Show the platform admins (email, name, active, authenticator set up).

Agents (Phase 6 Step 5):

    python -m scripts.platform_admin agents-off            Switch every company's agents off (no restart needed)
    python -m scripts.platform_admin agents-on             ... and on again
    python -m scripts.platform_admin agents-restart --company SLUG [--agent NAME]
        Start a company's stopped agents again (all, or one), as the platform owner. Audited.
    python -m scripts.platform_admin ai-limit --company SLUG [--dollars 25 | --dollars default]
        Show a company's monthly AI limit and this month's spend, or set it ("default" = the
        environment's default: none on the laptop, $10 in the demo, $25 in production). The platform
        page's Companies list does the same.

Platform admins are not tied to any company and are never in a company's user list: they run the
platform (create companies and their owners). Passwords are hashed with the app's own method. Every
command that changes an account is recorded in platform_audit ("command line").
"""
import argparse
import logging
import sys

from sqlalchemy import func, select

from app.config import get_settings
from app.db import session_factory, use_admin_login
from app.errors import InvalidInput
from app.models import Company, PlatformAdmin
from app.platform import audit as platform_audit
from app.platform import sessions, totp
from app.security import hash_password
from app.services import login_limits
from app.services.users import normalise_email
from scripts.recover_owner import prompt_password

logger = logging.getLogger("platform_admin")

BY = "command line"


def _get(db, email: str) -> PlatformAdmin | None:  # noqa: ANN001
    return db.scalar(select(PlatformAdmin).where(PlatformAdmin.email == email))


def _find(db, email: str) -> PlatformAdmin | None:  # noqa: ANN001
    admin = _get(db, normalise_email(email))
    if admin is None:
        print(f"{normalise_email(email)} is not a platform admin.")
    return admin


def create(email: str, name: str, password: str | None = None) -> int:
    normalised = normalise_email(email)
    if "@" not in normalised:
        print("Enter a valid email address.")
        return 1
    with session_factory()() as db:
        if _get(db, normalised) is not None:
            print(f"{normalised} is already a platform admin.")
            return 1
        admin = PlatformAdmin(email=normalised, full_name=name.strip(), is_active=True, token_version=0,
                              password_hash=hash_password(password or prompt_password(), full_strength=True))
        db.add(admin)
        db.flush()
        platform_audit.record(db, "admin_created", admin, ip=BY)
        db.commit()
    logger.warning("Platform admin created: %s", normalised)  # recorded in the server log
    print(f"Done. {normalised} is a platform admin. Set up their authenticator next: "
          f"python -m scripts.platform_admin totp-setup --email {normalised}")
    return 0


def reset_password(email: str, password: str | None = None) -> int:
    with session_factory()() as db:
        admin = _find(db, email)
        if admin is None:
            return 1
        admin.password_hash = hash_password(password or prompt_password(), full_strength=True)
        admin.token_version += 1
        ended = sessions.end_all(db, admin.id)
        platform_audit.record(db, "password_reset", admin, ip=BY, sessions_ended=ended)
        db.commit()
        active = admin.is_active
    logger.warning("Platform admin password reset: %s", admin.email)
    print("Done. The new password is set and every session of this admin has ended."
          + ("" if active else " The account is still deactivated (use activate)."))
    return 0


def _qr_lines(data: str) -> list[str]:
    """The QR code as text, two rows per line (works in any terminal that shows block characters)."""
    from reportlab.graphics.barcode.qr import QrCodeWidget
    qr = QrCodeWidget(data).qr
    qr.make()
    n = qr.getModuleCount()
    border = 2
    dark = [[0 <= r < n and 0 <= c < n and bool(qr.isDark(r, c)) for c in range(-border, n + border)]
            for r in range(-border, n + border + 1)]
    chars = {(False, False): "█", (True, False): "▄", (False, True): "▀", (True, True): " "}
    return ["".join(chars[(dark[r][c], dark[r + 1][c])] for c in range(len(dark[0])))
            for r in range(0, len(dark) - 1, 2)]


def totp_setup(email: str, show: bool = True) -> int:
    if get_settings().platform_signin_problem in ("PLATFORM_TOTP_KEY is not set", "PLATFORM_TOTP_KEY is not a valid key"):
        print(f"{get_settings().platform_signin_problem}: set it in backend/.env first (see docs/technical-notes.md).")
        return 1
    secret = totp.new_secret()
    with session_factory()() as db:
        admin = _find(db, email)
        if admin is None:
            return 1
        replacing = bool(admin.totp_secret_encrypted)
        admin.totp_secret_encrypted = totp.encrypt(secret)
        admin.totp_last_step = 0
        admin.token_version += 1
        ended = sessions.end_all(db, admin.id)
        platform_audit.record(db, "authenticator_replaced" if replacing else "authenticator_set_up", admin, ip=BY,
                              sessions_ended=ended)
        db.commit()
        address = admin.email
    logger.warning("Platform admin authenticator %s: %s", "replaced" if replacing else "set up", address)
    if not show:
        return 0
    uri = totp.setup_uri(address, secret)
    print("Scan this with the authenticator app (Microsoft Authenticator, Google Authenticator, 1Password, ...).")
    print("It is shown ONCE. Nobody else should see this screen.\n")
    try:
        for line in _qr_lines(uri):
            print(line)
    except UnicodeEncodeError:
        print("(This terminal can't show the QR code: type the key below into the app instead.)")
    print(f"\nOr type this key into the app (time-based, 6 digits): {' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))}")
    if replacing:
        print("\nThe old authenticator no longer works, and every session of this admin has ended.")
    return 0


def unlock(email: str) -> int:
    from app.platform.auth import failure_key
    with session_factory()() as db:
        admin = _find(db, email)
        if admin is None:
            return 1
        from app.repositories.login_failures import LoginFailureRepository
        cleared = LoginFailureRepository(db).stage_clear_email(failure_key(admin.email))
        platform_audit.record(db, "unlocked", admin, ip=BY, failed_tries_cleared=cleared)
        db.commit()
    print(f"Done. {cleared} failed sign-in tr{'y' if cleared == 1 else 'ies'} cleared; {admin.email} can sign in again."
          " (A block on one network address clears by itself after 15 minutes.)")
    return 0


def set_active(email: str, active: bool) -> int:
    with session_factory()() as db:
        admin = _find(db, email)
        if admin is None:
            return 1
        if admin.is_active == active:
            print(f"{admin.email} is already {'active' if active else 'deactivated'}.")
            return 0
        if not active:
            others = db.scalar(select(func.count(PlatformAdmin.id)).where(
                PlatformAdmin.is_active.is_(True), PlatformAdmin.id != admin.id)) or 0
            if others == 0:
                print(f"{admin.email} is the last active platform admin: create or activate another one first.")
                return 1
        admin.is_active = active
        ended = 0 if active else sessions.end_all(db, admin.id)
        platform_audit.record(db, "activated" if active else "deactivated", admin, ip=BY,
                              sessions_ended=None if active else ended)
        db.commit()
    logger.warning("Platform admin %s: %s", "activated" if active else "deactivated", admin.email)
    print(f"Done. {admin.email} is {'active again' if active else 'deactivated and signed out everywhere'}.")
    return 0


def sign_out_all(email: str) -> int:
    with session_factory()() as db:
        admin = _find(db, email)
        if admin is None:
            return 1
        admin.token_version += 1
        ended = sessions.end_all(db, admin.id)
        platform_audit.record(db, "signed_out_everywhere", admin, ip=BY, sessions_ended=ended)
        db.commit()
    print(f"Done. {ended} session{'' if ended == 1 else 's'} ended for {admin.email}.")
    return 0


def list_admins() -> int:
    with session_factory()() as db:
        admins = list(db.scalars(select(PlatformAdmin).order_by(PlatformAdmin.email)))
    if not admins:
        print("No platform admins yet. Create one with: python -m scripts.platform_admin create --email ...")
    for a in admins:
        print(f"{a.email:40} {a.full_name:30} {'active' if a.is_active else 'deactivated':12} "
              f"{'authenticator set up' if a.totp_secret_encrypted else 'no authenticator (no web sign-in)'}")
    return 0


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
    from app.platform import companies
    with session_factory()() as db:
        company = _company(db, slug)
        if company is None:
            return 1
        if dollars is not None:
            try:
                cents = companies.parse_dollars(dollars)
            except InvalidInput as exc:
                print(exc.message)
                return 1
            company = companies.set_ai_limit(db, company.id, cents, admin=None, ip=BY)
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
    for name, text in (("reset-password", "set a new password for a platform admin"),
                       ("totp-setup", "set up (or replace) the authenticator app"),
                       ("unlock", "clear failed sign-in tries"),
                       ("deactivate", "switch a platform admin off and end their sessions"),
                       ("activate", "switch a platform admin on again"),
                       ("sign-out-all", "end every web session of a platform admin")):
        sub.add_parser(name, help=text).add_argument("--email", required=True)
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
    commands = {
        "create": lambda: create(args.email, args.name),
        "reset-password": lambda: reset_password(args.email),
        "totp-setup": lambda: totp_setup(args.email),
        "unlock": lambda: unlock(args.email),
        "deactivate": lambda: set_active(args.email, False),
        "activate": lambda: set_active(args.email, True),
        "sign-out-all": lambda: sign_out_all(args.email),
        "agents-off": lambda: agents_switch(True),
        "agents-on": lambda: agents_switch(False),
        "agents-restart": lambda: agents_restart(args.company, args.agent),
        "ai-limit": lambda: ai_limit(args.company, args.dollars),
        "list": list_admins,
    }
    return commands[args.command]()


if __name__ == "__main__":
    use_admin_login()  # a person on the server: the admin login, not the app's restricted one
    sys.exit(main())
