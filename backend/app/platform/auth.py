"""Platform sign-in: email, password AND a 6-digit authenticator code, all three in one request, so
there is never a half-signed-in state. Any wrong part gets the same answer and counts as a failed try
(services/login_limits.py: 5 for one account or 20 from one address in 15 minutes lock it). No
password reset by email: recovery is only from the server (scripts/platform_admin.py).

Every platform route depends on `platform_db` (a session that may never see every company) and,
once signed in, `current_admin`. Every change (POST/PUT/DELETE, sign-in included) must come from a
page on the platform address itself (the Origin header), on top of the SameSite=Strict cookie.
"""
import logging
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import session_factory
from app.errors import TooManyRequests, Unauthorized
from app.models import PlatformAdmin
from app.platform import audit, sessions, totp
from app.security import client_ip, hash_password, hash_rounds, needs_rehash, verify_password
from app.services import login_limits
from app.services.users import normalise_email
from app.tenancy import mark_platform

logger = logging.getLogger("platform")

WRONG = "Incorrect email, password or code"
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_dummy_hashes: dict[int, str] = {}  # one per strength: same work for unknown emails, no timing hint


def _dummy_hash() -> str:
    rounds = hash_rounds()
    if rounds not in _dummy_hashes:
        _dummy_hashes[rounds] = hash_password("not-a-real-password")
    return _dummy_hashes[rounds]


def failure_key(email: str) -> str:
    """The failed-try counter of a platform account, apart from any company account's."""
    return login_limits.email_key("platform:" + normalise_email(email))


def platform_db() -> Iterator[Session]:
    """The session of every platform route: request mode, never the every-company mode."""
    db = session_factory()()
    mark_platform(db)
    try:
        yield db
    finally:
        db.close()


def same_origin(request: Request) -> None:
    """A change must come from a page on the platform address (blocks other sites' forms)."""
    if request.method not in _UNSAFE:
        return
    origin = request.headers.get("origin") or request.headers.get("referer") or ""
    host = origin.split("://", 1)[-1].split("/", 1)[0].split(":")[0].lower()
    if host != get_settings().platform_hostname:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed from this page")


def sign_in(db: Session, email: str, password: str, code: str, ip: str) -> str:
    """Check all three and start a session; returns the cookie's token. Raises Unauthorized or
    TooManyRequests."""
    normalised = normalise_email(email)
    key = failure_key(normalised)
    try:
        login_limits.check_allowed(db, key, ip)
    except TooManyRequests:
        audit.record(db, "signin_blocked", None, ip=ip)
        db.commit()
        raise
    admin = db.scalar(select(PlatformAdmin).where(PlatformAdmin.email == normalised))
    password_ok = verify_password(password, admin.password_hash if admin else _dummy_hash())
    reason, step = None, None
    if admin is None:
        reason = "unknown_email"
    elif not admin.is_active:
        reason = "deactivated"
    elif not password_ok:
        reason = "password"
    elif not admin.totp_secret_encrypted:
        reason = "no_authenticator"
    else:
        try:
            step = totp.matching_step(totp.decrypt(admin.totp_secret_encrypted), code, admin.totp_last_step)
        except totp.SecretUnreadable:
            logger.error("Platform sign-in: the authenticator secret of admin %s can't be read with "
                         "PLATFORM_TOTP_KEY (was the key changed?)", admin.id)
            reason = "secret_unreadable"
        if step is None and reason is None:
            reason = "code"
        # Claim the step: a code (or a second request racing this one) is never accepted twice.
        if step is not None and db.execute(
                update(PlatformAdmin).where(PlatformAdmin.id == admin.id, PlatformAdmin.totp_last_step < step)
                .values(totp_last_step=step)).rowcount != 1:
            step, reason = None, "code_reused"
    if reason is not None:
        audit.record(db, "signin_failed", admin if admin is not None else None, ip=ip, reason=reason)
        if login_limits.record_failure(db, key, ip):  # commits the audit entry with it
            audit.record(db, "signin_locked", admin, ip=ip)
            db.commit()
        raise Unauthorized(WRONG)
    if needs_rehash(admin.password_hash):  # made at a lower strength: upgrade it with this commit
        admin.password_hash = hash_password(password)
    token = sessions.create(db, admin, ip)
    audit.record(db, "signin", admin, ip=ip)
    db.commit()
    login_limits.record_success(db, key)
    return token


def current_admin(request: Request, db: Session = Depends(platform_db)) -> PlatformAdmin:
    """The signed-in platform admin, from the hw_platform cookie. A request with the
    X-Hw-Background: 1 header (automatic refresh) does not count as activity."""
    token = request.cookies.get(sessions.COOKIE, "")
    if not token:
        raise Unauthorized("Sign in")
    background = request.headers.get(sessions.BACKGROUND_HEADER) == "1"
    row, found = sessions.load(db, token, user_action=not background)
    if row is None:
        if found in ("idle", "too_long", "deactivated", "signed_out_everywhere"):
            audit.record(db, "session_ended", None, ip=client_ip(request), reason=found)
            db.commit()
        raise Unauthorized("Your session has ended. Sign in again.")
    request.state.platform_token = token
    return found
