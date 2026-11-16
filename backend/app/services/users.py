"""Account use cases: sign-in, password changes, and account management by admins.

Every management action goes through `permissions.authorize` first and writes an audit entry in
the same transaction as the change (services/audit.py).
"""
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app import mailer, storage
from app.config import get_settings
from app.errors import Conflict, Forbidden, InvalidInput, NotFound, ServiceUnavailable, Unauthorized
from app.models import AuditAction, CompanyStatus, Role, User
from app.permissions import Perm, authorize, authorize_create
from app.repositories.companies import CompanyRepository
from app.repositories.parties import AssignmentRepository
from app.repositories.policies import PolicyRepository
from app.repositories.profiles import ProfileRepository
from app.repositories.users import UserRepository
from app.schemas import AccountCreate, AccountListItem, AccountUpdate, MeOut, TokenResponse, UserOut
from app.security import create_access_token, hash_password, needs_rehash, verify_password
from app.services import activity, audit, company_settings, demo_rules, login_limits
from app.tenancy import scope_to_company, unscoped
from app.timeutil import as_utc

logger = logging.getLogger(__name__)

# No look-alike characters (0/O, 1/l/I), so a password read aloud or copied by hand survives.
_TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def normalise_email(email: str) -> str:
    return email.lower().strip()


@dataclass(frozen=True)
class IssuedPassword:
    """A temporary password, handed to the caller once. Only its hash is stored."""
    password: str
    expires_at: datetime


def _generate_temp_password() -> str:
    groups = ("".join(secrets.choice(_TEMP_ALPHABET) for _ in range(4)) for _ in range(3))
    return "-".join(groups)  # e.g. "k7Pq-Wz3m-Hd9x": 14 characters, ~70 bits


def password_is_emailed(role: str) -> bool:
    """An admin's (or owner's) temporary password goes to them by email only and is never shown
    to whoever issued it. Regular users' passwords are shown once, to be handed over."""
    return role in Role.ADMINS


def _require_mail_for(role: str) -> None:
    """Checked before anything changes: without email an admin's new password could reach nobody."""
    if password_is_emailed(role) and not mailer.is_configured():
        raise ServiceUnavailable("Email isn't set up, so an admin's temporary password can't be sent")


def issue_temp_password(user: User) -> IssuedPassword:
    """Replace the password with a new system-generated one that must be changed at first sign-in
    and expires. Signs the account out everywhere."""
    password = _generate_temp_password()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=get_settings().temp_password_hours)
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.temp_password_expires_at = expires_at
    user.token_version += 1
    return IssuedPassword(password=password, expires_at=expires_at)


# ---------------------------------------------------------------- sign-in
def me(db: Session, user: User) -> MeOut:
    """The signed-in user with their company (it exists and is active: get_current_user checked)."""
    company = CompanyRepository(db).get(user.company_id)
    return MeOut(**UserOut.model_validate(user).model_dump(), company=company_settings.brief(company))


def _token(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user), role=user.role, must_change_password=user.must_change_password
    )


def authenticate(db: Session, email: str, password: str, ip: str) -> TokenResponse:
    """Sign in. Too many wrong passwords for an account, or from one IP, block it for a while
    (HTTP 429) — checked first, so a blocked attacker learns nothing even from the right password.
    Unknown emails are counted the same way, so the lock reveals nothing about which accounts exist."""
    normalised = normalise_email(email)
    key = login_limits.email_key(normalised)
    login_limits.check_allowed(db, key, ip)
    with unscoped(db):  # nobody is signed in yet, so no company: emails are unique system-wide
        user = UserRepository(db).get_by_email(normalised)
        company = CompanyRepository(db).get(user.company_id) if user is not None else None
    active = user is not None and user.is_active and company is not None and company.status == CompanyStatus.ACTIVE
    # Same message whether email or password is wrong: don't reveal which accounts exist.
    if not active or not verify_password(password, user.password_hash):
        # No email in the log: a failed attempt may be a mistyped password pasted into the email box.
        user_id = user.id if user else None
        activity.record(user_id, "login_failed")
        if login_limits.record_failure(db, key, ip):
            activity.record(user_id, "login_locked")
        raise Unauthorized("Incorrect email or password")
    # Checked only after the password matched, so it reveals nothing to someone guessing.
    expires = user.temp_password_expires_at
    if expires is not None and as_utc(expires) <= datetime.now(timezone.utc):
        activity.record(user.id, "login_temp_password_expired")
        raise Unauthorized("This temporary password has expired. Ask an administrator for a new one.")
    if not demo_rules.may_sign_in(user):  # the demo: the owner and the one demo employee
        raise Forbidden("In the demo, sign in with the company owner's or the demo employee's account.")
    if needs_rehash(user.password_hash):  # made at a lower strength: upgrade it (committed just below)
        scope_to_company(db, user.company_id)  # the password matched: the write is in the user's company
        user.password_hash = hash_password(password)
    login_limits.record_success(db, key)
    activity.record(user.id, "login_success")
    return _token(user)


def change_password(db: Session, user: User, current_password: str, new_password: str) -> TokenResponse:
    """Change your own password (every role, the owner included). Every other session is
    signed out; the returned token keeps this device signed in."""
    demo_rules.refuse_for_shared_accounts()
    if not verify_password(current_password, user.password_hash):
        raise InvalidInput("Current password is incorrect")
    if new_password == current_password:
        raise InvalidInput("New password must be different")
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    user.temp_password_expires_at = None
    user.token_version += 1  # older tokens (other devices) stop working
    UserRepository(db).save()
    activity.record(user.id, "sessions_revoked", reason="password_changed")
    return _token(user)


# ---------------------------------------------------------------- reading accounts
def list_users(db: Session) -> list[User]:
    return UserRepository(db).list_by_role(Role.USER)


def list_admins(db: Session, viewer: User) -> list[AccountListItem]:
    """Admins and the owner, owner first. Only the owner sees their own account
    status; other admins see just who the owner is (name, email, role)."""
    rows = [AccountListItem.model_validate(a) for a in UserRepository(db).list_admins()]
    if viewer.role == Role.OWNER:
        return rows
    return [r.model_copy(update={"is_active": None, "must_change_password": None,
                                 "temp_password_expires_at": None, "created_at": None})
            if r.role == Role.OWNER else r for r in rows]


def get_managed_user(db: Session, user_id: int) -> User:
    """A role=user account (for reports, approvals, rates). Admin accounts are never returned."""
    user = UserRepository(db).get(user_id)
    if user is None or user.role != Role.USER:
        raise NotFound("User not found")
    return user


def _account(db: Session, user_id: int) -> User:
    user = UserRepository(db).get(user_id)
    if user is None:
        raise NotFound("Account not found")
    return user


def _check_email_free(repo: UserRepository, email: str, exclude_id: int | None = None) -> None:
    owner = repo.get_owner()
    if owner is not None and owner.id != exclude_id and email == owner.email:
        raise Forbidden("That email belongs to the owner account")
    with unscoped(repo.db):  # one email = one account, across all companies
        existing = repo.get_by_email(email)
    if existing is not None and existing.id != exclude_id:
        raise Conflict("An account with this email already exists")


# ---------------------------------------------------------------- managing accounts
def create_account(db: Session, actor: User, body: AccountCreate, role: str) -> tuple[User, IssuedPassword]:
    """Create a user or an admin with a system-generated temporary password (returned once; for an
    admin the caller emails it — see password_is_emailed)."""
    authorize_create(actor, role)
    repo = UserRepository(db)
    profiles = ProfileRepository(db)
    email = normalise_email(body.email)
    _check_email_free(repo, email)
    code = body.employee_code
    if role == Role.USER and not code:
        raise InvalidInput("Employee ID is required")
    if code and profiles.get_by_employee_code(code) is not None:
        raise Conflict("Another account already has this employee ID")
    _require_mail_for(role)
    user = User(company_id=actor.company_id, email=email, full_name=f"{body.first_name} {body.last_name}",
                role=role, password_hash="!", token_version=0)
    issued = issue_temp_password(user)
    repo.stage(user)
    if code:
        profiles.get_or_new(user).employee_code = code
    audit.record(db, actor, AuditAction.CREATED, user,
                 {"email": email, "full_name": user.full_name, "employee_code": code, "role": role,
                  "temporary_password_expires_at": issued.expires_at})
    repo.save()
    db.refresh(user)
    return user, issued


def update_details(db: Session, actor: User, user_id: int, body: AccountUpdate) -> tuple[User, dict]:
    """Change name and/or email. Returns (account, changes) — changes is empty when nothing changed.
    An admin may rename another admin but never change their email (owner only): a request that
    tries changes nothing at all."""
    target = _account(db, user_id)
    authorize(actor, Perm.EDIT_NAME, target)
    repo = UserRepository(db)
    new_email = normalise_email(body.email) if body.email is not None else target.email
    new_name = body.full_name.strip() if body.full_name is not None else target.full_name
    if new_email != target.email:
        authorize(actor, Perm.EDIT, target)
        _check_email_free(repo, new_email, exclude_id=target.id)
    changes = audit.diff(email=(target.email, new_email), full_name=(target.full_name, new_name))
    if not changes:
        return target, changes
    target.email, target.full_name = new_email, new_name
    audit.record(db, actor, AuditAction.EDITED, target, changes)
    repo.save()
    return target, changes


def set_active(db: Session, actor: User, user_id: int, is_active: bool) -> tuple[User, bool]:
    """Deactivate or reactivate. A deactivated account can't sign in and its sessions stop working
    at once; its history stays in reports. Returns the account and whether anything changed."""
    target = _account(db, user_id)
    authorize(actor, Perm.SET_ACTIVE, target)
    if target.is_active == is_active:
        return target, False
    target.is_active = is_active
    audit.record(db, actor, AuditAction.REACTIVATED if is_active else AuditAction.DEACTIVATED, target,
                 audit.diff(is_active=(not is_active, is_active)))
    UserRepository(db).save()
    return target, True


def reset_password(db: Session, actor: User, user_id: int) -> tuple[User, IssuedPassword]:
    """For a forgotten password: issue a new system-generated temporary password (returned once)."""
    target = _account(db, user_id)
    authorize(actor, Perm.RESET_PASSWORD, target)
    _require_mail_for(target.role)
    issued = issue_temp_password(target)
    cleared = login_limits.stage_unlock(db, target.email)
    audit.record(db, actor, AuditAction.TEMPORARY_PASSWORD_ISSUED, target,
                 {"temporary_password_expires_at": issued.expires_at, "failed_sign_ins_cleared": cleared})
    UserRepository(db).save()
    return target, issued


def delete_account(db: Session, actor: User, user_id: int, confirm_email: str) -> None:
    """Permanently remove an account and all its data (receipts, timesheets, uploaded files).
    Safeguards: only already-deactivated accounts, and the email must be typed to confirm.
    The audit entry keeps the account's email as text, so it survives the deletion."""
    target = _account(db, user_id)
    authorize(actor, Perm.DELETE, target)
    if target.is_active:
        raise Conflict("Deactivate the account before deleting it")
    if normalise_email(confirm_email) != target.email:
        raise InvalidInput("Type the account's email exactly to confirm")
    if PolicyRepository(db).user_has_versions(target.id) or AssignmentRepository(db).user_has_bill_rates(target.id):
        # policy and bill-rate history is never deleted
        raise Conflict(f"{target.full_name or target.email} has billing history (policies or bill rates on their assignments), "
                       "so the account can't be deleted. Keep it deactivated instead.")
    repo = UserRepository(db)
    files = repo.stored_file_paths(target.id)
    audit.record(db, actor, AuditAction.DELETED, target,
                 {"email": target.email, "full_name": target.full_name, "role": target.role})
    repo.delete(target)
    repo.save()
    for path in files:  # after the commit: a failed delete never leaves rows pointing at missing files
        storage.delete_image(path)


# ---------------------------------------------------------------- the owner
def ensure_default_owner(db: Session, email: str, password: str) -> None:
    """At startup: if the default company (Kalven) has no owner, promote the ADMIN_EMAIL account
    (or create it there with ADMIN_PASSWORD). Once it has one this does nothing — afterwards only the
    recovery script changes an owner. Other companies get their owner when they are created."""
    repo = UserRepository(db)
    company = CompanyRepository(db).get_default()
    if company is None or repo.get_owner(company.id) is not None:
        return
    if not email:
        logger.warning("The default company has no owner and ADMIN_EMAIL is not set — owner not created.")
        return
    normalised = normalise_email(email)
    existing = repo.get_by_email(normalised)
    if existing is not None and existing.company_id != company.id:
        logger.warning("ADMIN_EMAIL %s belongs to another company — the default company's owner was not set.", normalised)
        return
    if existing is not None:
        old_role = existing.role
        existing.role = Role.OWNER
        audit.record(db, audit.SYSTEM_STARTUP, AuditAction.PROMOTED_TO_OWNER, existing,
                     audit.diff(role=(old_role, Role.OWNER)))
        repo.save()
        logger.info("Promoted %s to owner", normalised)
        return
    if len(password) < 8:
        logger.warning("No owner exists and ADMIN_PASSWORD (8+ chars) is not set — owner not created.")
        return
    user = repo.stage(User(company_id=company.id, email=normalised, full_name="Administrator",
                           password_hash=hash_password(password), role=Role.OWNER, must_change_password=False))
    audit.record(db, audit.SYSTEM_STARTUP, AuditAction.CREATED, user, {"email": normalised, "role": Role.OWNER})
    repo.save()
    logger.info("Created owner %s", normalised)
