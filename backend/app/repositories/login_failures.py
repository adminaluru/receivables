"""Data access for failed sign-ins. The only module that queries the login_failures table."""
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import LoginFailure


class LoginFailureRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def count_for_email(self, email_hash: str, since: datetime) -> int:
        return self.db.scalar(select(func.count(LoginFailure.id)).where(
            LoginFailure.email_hash == email_hash, LoginFailure.created_at >= since)) or 0

    def count_for_ip(self, ip: str, since: datetime) -> int:
        return self.db.scalar(select(func.count(LoginFailure.id)).where(
            LoginFailure.ip == ip, LoginFailure.created_at >= since)) or 0

    def oldest_for_email(self, email_hash: str, since: datetime) -> datetime | None:
        return self.db.scalar(select(func.min(LoginFailure.created_at)).where(
            LoginFailure.email_hash == email_hash, LoginFailure.created_at >= since))

    def oldest_for_ip(self, ip: str, since: datetime) -> datetime | None:
        return self.db.scalar(select(func.min(LoginFailure.created_at)).where(
            LoginFailure.ip == ip, LoginFailure.created_at >= since))

    def add(self, failure: LoginFailure, purge_before: datetime) -> None:
        """Record a failure and drop rows too old to matter (keeps the table tiny)."""
        self.db.add(failure)
        self.db.execute(delete(LoginFailure).where(LoginFailure.created_at < purge_before))
        self.db.commit()

    def clear_email(self, email_hash: str) -> None:
        self.db.execute(delete(LoginFailure).where(LoginFailure.email_hash == email_hash))
        self.db.commit()

    def stage_clear_email(self, email_hash: str) -> int:
        """Delete the account's failures in the caller's transaction (the caller commits). Returns how many."""
        return self.db.execute(delete(LoginFailure).where(LoginFailure.email_hash == email_hash)).rowcount or 0
