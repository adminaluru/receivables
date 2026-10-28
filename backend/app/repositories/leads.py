"""Data access for landing-page leads and their rate limit. The only module that touches the leads
and lead_rate_limits tables.

The app's restricted login may only INSERT into leads (migration 0017): nothing here reads, changes
or deletes a lead. The per-network limit lives in lead_rate_limits, which holds keyed IP hashes only.
"""
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import Lead, LeadRateLimit


class LeadRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, lead: Lead) -> None:
        """Insert only: no RETURNING, no refresh (the login can't read leads back)."""
        self.db.add(lead)
        self.db.commit()


class LeadRateLimitRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def count_since(self, ip_hash: str, since: datetime) -> int:
        return self.db.scalar(select(func.count(LeadRateLimit.id)).where(
            LeadRateLimit.ip_hash == ip_hash, LeadRateLimit.created_at >= since)) or 0

    def stage(self, ip_hash: str) -> None:
        """Added without committing: it commits together with the lead."""
        self.db.add(LeadRateLimit(ip_hash=ip_hash))

    def delete_older_than(self, cutoff: datetime) -> None:
        """Staged with the next commit."""
        self.db.execute(delete(LeadRateLimit).where(LeadRateLimit.created_at < cutoff))
