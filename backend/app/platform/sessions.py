"""Platform sessions: the hw_platform cookie holds a random token, the database only its SHA-256.

A session ends:
    * after PLATFORM_IDLE_MINUTES (30) without a USER action. Automatic refreshes (the health tiles)
      send the X-Hw-Background: 1 header and never extend it;
    * after PLATFORM_SESSION_HOURS (12) in all, whatever happens;
    * at sign-out; and when the admin is deactivated, their password is reset or their authenticator
      is set up again (scripts/platform_admin.py), on their very next request.
The cookie: HttpOnly (no page script can read it), SameSite=Strict (never sent from another site),
host-only (no Domain: only the platform address gets it), Path=/api/platform, Secure outside the
laptop.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import PlatformAdmin, PlatformSession
from app.timeutil import as_utc

COOKIE = "hw_platform"
BACKGROUND_HEADER = "x-hw-background"
PATH = "/api/platform"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create(db: Session, admin: PlatformAdmin, ip: str) -> str:
    """Stage a new session (the caller commits) and return the cookie's token."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.add(PlatformSession(token_hash=_hash(token), admin_id=admin.id, token_version=admin.token_version,
                           created_at=now, last_active_at=now, ip=ip[:64]))
    return token


def why_ended(row: PlatformSession, admin: PlatformAdmin | None, now: datetime) -> str | None:
    s = get_settings()
    if admin is None or not admin.is_active:
        return "deactivated"
    if row.token_version != admin.token_version or not admin.totp_secret_encrypted:
        return "signed_out_everywhere"
    if now - as_utc(row.created_at) >= timedelta(hours=s.platform_session_hours):
        return "too_long"
    if now - as_utc(row.last_active_at) >= timedelta(minutes=s.platform_idle_minutes):
        return "idle"
    return None


def load(db: Session, token: str, *, user_action: bool
         ) -> tuple[PlatformSession, PlatformAdmin] | tuple[None, str]:
    """(session, admin) for a live session, else (None, why). An ended session is deleted. Only a
    user action moves the idle timer."""
    row = db.scalar(select(PlatformSession).where(PlatformSession.token_hash == _hash(token)))
    if row is None:
        return None, "unknown"
    admin = db.get(PlatformAdmin, row.admin_id)
    now = datetime.now(timezone.utc)
    reason = why_ended(row, admin, now)
    if reason is not None:
        db.delete(row)
        db.commit()
        return None, reason
    if user_action:
        row.last_active_at = now
        db.commit()
    return row, admin


def end(db: Session, token: str) -> None:
    """Stage deleting this session (the caller commits)."""
    db.execute(delete(PlatformSession).where(PlatformSession.token_hash == _hash(token)))


def end_all(db: Session, admin_id: int) -> int:
    """Stage deleting every session of this admin (the caller commits). Returns how many."""
    return db.execute(delete(PlatformSession).where(PlatformSession.admin_id == admin_id)).rowcount or 0


def set_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path=PATH,
                        secure=get_settings().app_env != "development")


def clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path=PATH, httponly=True, samesite="strict",
                           secure=get_settings().app_env != "development")
