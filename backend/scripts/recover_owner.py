"""Company owner recovery — run ONLY on the server, from the backend folder. There is no API for this.

    python -m scripts.recover_owner reset-password --company kalven
        Give that company's owner a new temporary password, emailed to them (never shown here). They
        choose their own at sign-in.

    python -m scripts.recover_owner reassign --company kalven --email new.person@example.com [--name "Jo Smith"]
        Transfer the company's ownership to another person. If an account in that company has the
        email, it becomes the owner (keeping its password); if no account has it, one is created in
        the company and its temporary password is emailed to them. The previous owner becomes a
        regular admin. An email that belongs to another company is refused (one email = one account).

    python -m scripts.recover_owner update --company kalven [--name "Jo Smith"] [--email jo@example.com]
        Change the current owner's own name and/or sign-in email (the same person, the same account).
        An email already used by any account is refused. A new email signs the owner out everywhere.

An owner's password is never typed or shown by someone else, so whenever one is issued, email
(SMTP_* in .env) must be set up — otherwise nothing changes. Both commands sign the affected
accounts out everywhere; every command writes an audit entry in the company's trail. The platform admin's own
password is set with scripts/platform_admin.py (which uses prompt_password below).
"""
import argparse
import getpass
import sys

from app import mailer
from app.db import session_factory, use_admin_login
from app.models import AuditAction, Company, Role, User
from app.repositories.companies import CompanyRepository
from app.repositories.users import UserRepository
from app.security import hash_password
from app.services import audit, login_limits, notifications
from app.services.users import issue_temp_password, normalise_email

MIN_LENGTH = 8


def prompt_password() -> str:
    while True:
        first = getpass.getpass("New password: ")
        if len(first) < MIN_LENGTH:
            print(f"Use at least {MIN_LENGTH} characters.")
            continue
        try:
            hash_password(first, full_strength=True)  # rejects passwords bcrypt would silently truncate
        except ValueError:
            print("That password is too long.")
            continue
        if getpass.getpass("Repeat it: ") != first:
            print("The passwords don't match.")
            continue
        return first


NO_EMAIL = "Email isn't set up (SMTP_* in .env), so a temporary password can't be sent. Nothing was changed."


def _email_password(user_id: int, email: str, issued, reason: str) -> None:  # noqa: ANN001
    sent = notifications.temporary_password(user_id, notifications.PLATFORM_TEAM, issued.password,
                                            issued.expires_at, reason)
    print(f"A temporary password was emailed to {email}." if sent else
          f"The email to {email} couldn't go out yet; it is queued and the mail worker retries it.")


def _company(db, slug: str) -> Company | None:  # noqa: ANN001
    company = CompanyRepository(db).get_by_slug(slug)
    if company is None:
        print(f"No company has the slug {slug!r}.")
    return company


def reset_password(slug: str) -> int:
    if not mailer.is_configured():
        print(NO_EMAIL)
        return 1
    with session_factory()() as db:
        company = _company(db, slug)
        if company is None:
            return 1
        repo = UserRepository(db)
        owner = repo.get_owner(company.id)
        if owner is None:
            print(f"{company.name} has no owner. Use `reassign` to make someone the owner.")
            return 1
        print(f"Resetting the password for {company.name}'s owner {owner.email}.")
        issued = issue_temp_password(owner)  # also signs them out everywhere
        owner.is_active = True
        cleared = login_limits.stage_unlock(db, owner.email)
        audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.RECOVERY_PASSWORD_RESET, owner,
                     {"temporary_password_expires_at": issued.expires_at, "failed_sign_ins_cleared": cleared})
        repo.save()
        owner_id, owner_email = owner.id, owner.email
    print("Done. The owner has been signed out everywhere.")
    _email_password(owner_id, owner_email, issued, "owner_reset")
    return 0


def reassign(slug: str, email: str, name: str = "") -> int:
    new_email = normalise_email(email)
    with session_factory()() as db:
        company = _company(db, slug)
        if company is None:
            return 1
        repo = UserRepository(db)
        old = repo.get_owner(company.id)
        if old is not None and old.email == new_email:
            print(f"{new_email} is already {company.name}'s owner.")
            return 0
        target = repo.get_by_email(new_email)
        if target is not None and target.company_id != company.id:
            print(f"{new_email} belongs to another company and can't own {company.name}.")
            return 1
        if target is None and not mailer.is_configured():
            print(NO_EMAIL)
            return 1
        if old is not None:  # demote first: the database allows only one owner per company
            old.role = Role.ADMIN
            old.token_version += 1
            db.flush()
        if target is None:
            print(f"No account uses {new_email}; creating it in {company.name}.")
            target = repo.stage(User(company_id=company.id, email=new_email, full_name=name.strip(), role=Role.OWNER,
                                     password_hash="!", token_version=0))
            issued = issue_temp_password(target)
        else:
            issued = None
            target.role = Role.OWNER
            target.is_active = True
            target.token_version += 1
        db.flush()
        audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.RECOVERY_REASSIGNED, target,
                     {"owner": {"from": old.email if old else None, "to": new_email}})
        if old is not None:
            audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.RECOVERY_REASSIGNED, old,
                         {"role": {"from": Role.OWNER, "to": Role.ADMIN}})
        repo.save()
        target_id = target.id
    print(f"Done. {new_email} is now {company.name}'s owner" + (f"; {old.email} is a regular admin." if old else "."))
    if issued is not None:
        _email_password(target_id, new_email, issued, "owner_assigned")
    print("If ADMIN_EMAIL in .env names the old owner, update it (it is only used when the default company has no owner).")
    return 0


def update(slug: str, name: str | None = None, email: str | None = None) -> int:
    if name is None and email is None:
        print("Give --name and/or --email.")
        return 1
    with session_factory()() as db:
        company = _company(db, slug)
        if company is None:
            return 1
        repo = UserRepository(db)
        owner = repo.get_owner(company.id)
        if owner is None:
            print(f"{company.name} has no owner. Use `reassign` to make someone the owner.")
            return 1
        new_name = name.strip() if name is not None else owner.full_name
        new_email = normalise_email(email) if email is not None else owner.email
        if not new_name:
            print("The name can't be empty.")
            return 1
        if "@" not in new_email:
            print("Enter a valid email address.")
            return 1
        if new_email != owner.email and repo.get_by_email(new_email) is not None:
            print(f"{new_email} already has an account (one email = one account, across all companies).")
            return 1
        changes = audit.diff(full_name=(owner.full_name, new_name), email=(owner.email, new_email))
        if not changes:
            print("Nothing to change.")
            return 0
        if "email" in changes:
            owner.token_version += 1  # signs in with the new email from now on
        owner.full_name, owner.email = new_name, new_email
        audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.EDITED, owner, changes)
        repo.save()
    print(f"Done. {company.name}'s owner is now {new_name} <{new_email}>."
          + (" They have been signed out and sign in with the new email." if "email" in changes else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Company owner recovery (server only).")
    sub = parser.add_subparsers(dest="command", required=True)
    reset_cmd = sub.add_parser("reset-password", help="set a new password for a company's owner")
    reset_cmd.add_argument("--company", required=True, help="the company's slug, e.g. kalven")
    reassign_cmd = sub.add_parser("reassign", help="transfer a company's ownership to another person")
    reassign_cmd.add_argument("--company", required=True, help="the company's slug, e.g. kalven")
    reassign_cmd.add_argument("--email", required=True)
    reassign_cmd.add_argument("--name", default="", help="the new owner's full name, if their account is created")
    update_cmd = sub.add_parser("update", help="change the current owner's name and/or email")
    update_cmd.add_argument("--company", required=True, help="the company's slug, e.g. kalven")
    update_cmd.add_argument("--name")
    update_cmd.add_argument("--email")
    args = parser.parse_args(argv)
    if args.command == "reset-password":
        return reset_password(args.company)
    if args.command == "update":
        return update(args.company, args.name, args.email)
    return reassign(args.company, args.email, args.name)


if __name__ == "__main__":
    use_admin_login()  # a person on the server: the admin login, not the app's restricted one
    sys.exit(main())
