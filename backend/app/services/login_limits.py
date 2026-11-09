"""Slow down password guessing.

Two limits within a sliding window (default 15 minutes):
  * per account: N wrong passwords (default 5) → that account can't sign in until the window passes;
  * per IP:      M failures across all accounts (default 20) → that address is blocked.
A successful sign-in clears the account's count. While blocked, even the right password is refused,
otherwise the lock would tell an attacker when they had guessed correctly.
In the demo (APP_ENV=demo) only the per-IP limit applies: its accounts are shared, so one visitor's
typos must not lock everyone else out, and the password is handed out anyway.
"""
import hashlib
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import TooManyRequests
from app.models import LoginFailure
from app.repositories.login_failures import LoginFailureRepository
from app.timeutil import as_utc


def email_key(normalised_email: str) -> str:
    return hashlib.sha256(normalised_email.encode("utf-8")).hexdigest()


def _wait_message(oldest: datetime | None, window: timedelta, now: datetime) -> str:
    minutes = 1 if oldest is None else max(1, math.ceil((as_utc(oldest) + window - now).total_seconds() / 60))
    return f"Too many failed sign-in attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}."


def check_allowed(db: Session, email_hash: str, ip: str) -> None:
    """Raise TooManyRequests (HTTP 429) if this account or this IP is currently blocked."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    window = timedelta(minutes=s.login_window_minutes)
    since = now - window
    repo = LoginFailureRepository(db)
    if not s.is_demo and repo.count_for_email(email_hash, since) >= s.login_max_failures_per_account:
        raise TooManyRequests(_wait_message(repo.oldest_for_email(email_hash, since), window, now))
    if repo.count_for_ip(ip, since) >= s.login_max_failures_per_ip:
        raise TooManyRequests(_wait_message(repo.oldest_for_ip(ip, since), window, now))


def record_failure(db: Session, email_hash: str, ip: str) -> bool:
    """Count a failed attempt. Returns True if this failure just locked the account."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    repo = LoginFailureRepository(db)
    repo.add(LoginFailure(email_hash=email_hash, ip=ip, created_at=now), purge_before=now - timedelta(days=1))
    since = now - timedelta(minutes=s.login_window_minutes)
    return not s.is_demo and repo.count_for_email(email_hash, since) == s.login_max_failures_per_account


def record_success(db: Session, email_hash: str) -> None:
    LoginFailureRepository(db).clear_email(email_hash)


def stage_unlock(db: Session, normalised_email: str) -> int:
    """A password reset by an admin or the recovery script also lifts the sign-in block, so the person
    can use the new temporary password straight away. Staged in the caller's transaction, beside its
    audit entry. Returns how many failed attempts were cleared."""
    return LoginFailureRepository(db).stage_clear_email(email_key(normalised_email))
