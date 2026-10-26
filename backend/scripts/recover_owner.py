"""Company owner recovery — run ONLY on the server, from the backend folder. There is no API for this.

    python -m scripts.recover_owner reset-password --company kalven
        Set a new password for that company's owner (typed at the prompt, never shown or logged).

    python -m scripts.recover_owner reassign --company kalven --email new.person@example.com
        Transfer the company's ownership to another person. If an account in that company has the
        email, it becomes the owner; if no account has it, one is created in the company with a
        password typed at the prompt. The previous owner becomes a regular admin. An email that
        belongs to another company is refused (one email = one account).

Both sign the affected accounts out everywhere and write an audit entry in the company's trail.
Passwords are hashed with the app's own method (app.security.hash_password). The platform admin's
own password is reset with scripts/platform_admin.py.
"""
import argparse
import getpass
import sys

from app.db import session_factory
from app.models import AuditAction, Company, Role, User
from app.repositories.companies import CompanyRepository
from app.repositories.users import UserRepository
from app.security import hash_password
from app.services import audit
from app.services.users import normalise_email

MIN_LENGTH = 8


def prompt_password() -> str:
    while True:
        first = getpass.getpass("New password: ")
        if len(first) < MIN_LENGTH:
            print(f"Use at least {MIN_LENGTH} characters.")
            continue
        try:
            hash_password(first)  # rejects passwords bcrypt would silently truncate
        except ValueError:
            print("That password is too long.")
            continue
        if getpass.getpass("Repeat it: ") != first:
            print("The passwords don't match.")
            continue
        return first


def _set_password(user: User, password: str) -> None:
    user.password_hash = hash_password(password)
    user.must_change_password = False
    user.temp_password_expires_at = None
    user.token_version += 1  # sign out everywhere


def _company(db, slug: str) -> Company | None:  # noqa: ANN001
    company = CompanyRepository(db).get_by_slug(slug)
    if company is None:
        print(f"No company has the slug {slug!r}.")
    return company


def reset_password(slug: str, password: str | None = None) -> int:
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
        _set_password(owner, password or prompt_password())
        owner.is_active = True
        audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.RECOVERY_PASSWORD_RESET, owner)
        repo.save()
    print("Done. The owner has been signed out everywhere; sign in with the new password.")
    return 0


def reassign(slug: str, email: str, password: str | None = None) -> int:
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
        if old is not None:  # demote first: the database allows only one owner per company
            old.role = Role.ADMIN
            old.token_version += 1
            db.flush()
        if target is None:
            print(f"No account uses {new_email}; creating it in {company.name}.")
            target = repo.stage(User(company_id=company.id, email=new_email, full_name="Owner", role=Role.OWNER,
                                     password_hash="!", must_change_password=False, token_version=0))
            _set_password(target, password or prompt_password())
        else:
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
    print(f"Done. {new_email} is now {company.name}'s owner" + (f"; {old.email} is a regular admin." if old else "."))
    print("If ADMIN_EMAIL in .env names the old owner, update it (it is only used when the default company has no owner).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Company owner recovery (server only).")
    sub = parser.add_subparsers(dest="command", required=True)
    reset_cmd = sub.add_parser("reset-password", help="set a new password for a company's owner")
    reset_cmd.add_argument("--company", required=True, help="the company's slug, e.g. kalven")
    reassign_cmd = sub.add_parser("reassign", help="transfer a company's ownership to another person")
    reassign_cmd.add_argument("--company", required=True, help="the company's slug, e.g. kalven")
    reassign_cmd.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    if args.command == "reset-password":
        return reset_password(args.company)
    return reassign(args.company, args.email)


if __name__ == "__main__":
    sys.exit(main())
