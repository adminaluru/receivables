"""Super admin recovery — run ONLY on the server, from the backend folder. There is no API for this.

    python -m scripts.recover_super_admin reset-password
        Set a new password for the super admin (typed at the prompt, never shown or logged).

    python -m scripts.recover_super_admin reassign --email new.person@example.com
        Make another account the super admin. If no account has that email, one is created with a
        password typed at the prompt. The previous super admin becomes a regular admin.

Both sign the affected accounts out everywhere and write an audit entry. Passwords are hashed with
the app's own method (app.security.hash_password).
"""
import argparse
import getpass
import sys

from app.db import session_factory
from app.models import AuditAction, Role, User
from app.repositories.users import UserRepository
from app.security import hash_password
from app.services import audit
from app.services.users import normalise_email

MIN_LENGTH = 8


def _prompt_password() -> str:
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


def reset_password() -> int:
    with session_factory()() as db:
        repo = UserRepository(db)
        sa = repo.get_super_admin()
        if sa is None:
            print("There is no super admin. Start the app with ADMIN_EMAIL set, or use `reassign`.")
            return 1
        print(f"Resetting the password for the super admin {sa.email}.")
        _set_password(sa, _prompt_password())
        sa.is_active = True
        audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.RECOVERY_PASSWORD_RESET, sa)
        repo.save()
    print("Done. The super admin has been signed out everywhere; sign in with the new password.")
    return 0


def reassign(email: str) -> int:
    new_email = normalise_email(email)
    with session_factory()() as db:
        repo = UserRepository(db)
        old = repo.get_super_admin()
        if old is not None and old.email == new_email:
            print(f"{new_email} is already the super admin.")
            return 0
        target = repo.get_by_email(new_email)
        if old is not None:  # demote first: the database allows only one super admin at a time
            old.role = Role.ADMIN
            old.token_version += 1
            db.flush()
        if target is None:
            print(f"No account uses {new_email}; creating it.")
            target = repo.stage(User(email=new_email, full_name="Administrator", role=Role.SUPER_ADMIN,
                                     password_hash="!", must_change_password=False, token_version=0))
            _set_password(target, _prompt_password())
        else:
            target.role = Role.SUPER_ADMIN
            target.is_active = True
            target.token_version += 1
        db.flush()
        audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.RECOVERY_REASSIGNED, target,
                     {"super_admin": {"from": old.email if old else None, "to": new_email}})
        if old is not None:
            audit.record(db, audit.SYSTEM_RECOVERY_SCRIPT, AuditAction.RECOVERY_REASSIGNED, old,
                         {"role": {"from": Role.SUPER_ADMIN, "to": Role.ADMIN}})
        repo.save()
    print(f"Done. {new_email} is now the super admin" + (f"; {old.email} is a regular admin." if old else "."))
    print("If ADMIN_EMAIL in .env names the old account, update it (it is only used when no super admin exists).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Super admin recovery (server only).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("reset-password", help="set a new password for the super admin")
    reassign_cmd = sub.add_parser("reassign", help="make another account the super admin")
    reassign_cmd.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    return reset_password() if args.command == "reset-password" else reassign(args.email)


if __name__ == "__main__":
    sys.exit(main())
