"""Account use cases: sign-in, password changes, and admin user management."""
import logging

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound, Unauthorized
from app.models import Role, User
from app.repositories.users import UserRepository
from app.schemas import TokenResponse, UserCreate
from app.security import create_access_token, hash_password, verify_password
from app.services import activity, login_limits

logger = logging.getLogger(__name__)


def _normalise(email: str) -> str:
    return email.lower().strip()


# ---------------------------------------------------------------- sign-in
def _token(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user), role=user.role, must_change_password=user.must_change_password
    )


def authenticate(db: Session, email: str, password: str, ip: str) -> TokenResponse:
    """Sign in. Too many wrong passwords for an account, or from one IP, block it for a while
    (HTTP 429) — checked first, so a blocked attacker learns nothing even from the right password.
    Unknown emails are counted the same way, so the lock reveals nothing about which accounts exist."""
    normalised = _normalise(email)
    key = login_limits.email_key(normalised)
    login_limits.check_allowed(db, key, ip)
    user = UserRepository(db).get_by_email(normalised)
    # Same message whether email or password is wrong: don't reveal which accounts exist.
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        # No email in the log: a failed attempt may be a mistyped password pasted into the email box.
        user_id = user.id if user else None
        activity.record(user_id, "login_failed")
        if login_limits.record_failure(db, key, ip):
            activity.record(user_id, "login_locked")
        raise Unauthorized("Incorrect email or password")
    login_limits.record_success(db, key)
    activity.record(user.id, "login_success")
    return _token(user)


def change_password(db: Session, user: User, current_password: str, new_password: str) -> TokenResponse:
    """Change your own password. Every other session is signed out; the returned token keeps
    this device signed in."""
    if not verify_password(current_password, user.password_hash):
        raise InvalidInput("Current password is incorrect")
    if new_password == current_password:
        raise InvalidInput("New password must be different")
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    user.token_version += 1  # older tokens (other devices) stop working
    UserRepository(db).save()
    activity.record(user.id, "sessions_revoked", reason="password_changed")
    return _token(user)


# ---------------------------------------------------------------- admin
def list_users(db: Session) -> list[User]:
    return UserRepository(db).list_by_role(Role.USER)


def get_managed_user(db: Session, user_id: int) -> User:
    """A role=user account the admin manages. Admin accounts are never returned."""
    user = UserRepository(db).get(user_id)
    if user is None or user.role != Role.USER:
        raise NotFound("User not found")
    return user


def create_user(db: Session, body: UserCreate) -> User:
    repo = UserRepository(db)
    email = _normalise(body.email)
    if repo.get_by_email(email) is not None:
        raise Conflict("A user with this email already exists")
    return repo.add(User(
        email=email,
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.temporary_password),
        role=Role.USER,
        must_change_password=True,  # user must replace the admin-known password on first sign-in
    ))


def set_active(db: Session, user_id: int, is_active: bool) -> User:
    user = get_managed_user(db, user_id)
    user.is_active = is_active
    UserRepository(db).save()
    return user


def reset_password(db: Session, user_id: int, temporary_password: str) -> User:
    user = get_managed_user(db, user_id)
    user.password_hash = hash_password(temporary_password)
    user.must_change_password = True
    user.token_version += 1  # sign the user out everywhere
    UserRepository(db).save()
    activity.record(user.id, "sessions_revoked", reason="password_reset")
    return user


def seed_admin(db: Session, email: str, password: str) -> None:
    """Create the first admin from config if none exists. Admins are never created via the API."""
    repo = UserRepository(db)
    if repo.admin_exists():
        return
    if not email or len(password) < 8:
        logger.warning("No admin exists and ADMIN_EMAIL/ADMIN_PASSWORD (8+ chars) are not set — admin not created.")
        return
    repo.add(User(
        email=_normalise(email),
        full_name="Administrator",
        password_hash=hash_password(password),
        role=Role.ADMIN,
        must_change_password=False,
    ))
    logger.info("Seeded admin account %s", email)
