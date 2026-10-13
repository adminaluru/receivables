"""Data access for website inquiries. The only module that queries the inquiries table."""
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Inquiry


class InquiryRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, inquiry: Inquiry) -> Inquiry:
        self.db.add(inquiry)
        self.db.commit()
        self.db.refresh(inquiry)
        return inquiry

    def get(self, inquiry_id: int) -> Inquiry | None:
        return self.db.get(Inquiry, inquiry_id)

    def count_from_ip(self, ip: str, since: datetime) -> int:
        return self.db.scalar(select(func.count(Inquiry.id)).where(Inquiry.ip == ip, Inquiry.created_at >= since)) or 0

    def list_recent(self, limit: int) -> list[Inquiry]:
        return list(self.db.scalars(select(Inquiry).order_by(Inquiry.created_at.desc(), Inquiry.id.desc()).limit(limit)))

    def save(self) -> None:
        self.db.commit()
