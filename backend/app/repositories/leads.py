"""Data access for landing-page leads. The only module that queries the leads table."""
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Lead


class LeadRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, lead: Lead) -> Lead:
        self.db.add(lead)
        self.db.commit()
        self.db.refresh(lead)
        return lead

    def get(self, lead_id: int) -> Lead | None:
        return self.db.get(Lead, lead_id)

    def count_from_ip(self, ip: str, since: datetime) -> int:
        return self.db.scalar(select(func.count(Lead.id)).where(Lead.ip == ip, Lead.created_at >= since)) or 0
