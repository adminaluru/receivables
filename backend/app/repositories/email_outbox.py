"""Data access for queued emails. The only module that queries the email_outbox table."""
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import OutboxStatus, OutgoingEmail


class EmailOutboxRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, email: OutgoingEmail) -> OutgoingEmail:
        self.db.add(email)
        self.db.commit()
        return email

    def get(self, email_id: int) -> OutgoingEmail | None:
        return self.db.get(OutgoingEmail, email_id)

    def due_ids(self, now: datetime, limit: int) -> list[int]:
        return list(self.db.scalars(
            select(OutgoingEmail.id)
            .where(OutgoingEmail.status == OutboxStatus.PENDING, OutgoingEmail.next_attempt_at <= now)
            .order_by(OutgoingEmail.next_attempt_at, OutgoingEmail.id).limit(limit)
        ))

    def claim(self, email_id: int, now: datetime) -> bool:
        """Mark a pending email as being sent (stamping when, in next_attempt_at). False if another
        process got there first. Commits."""
        claimed = self.db.execute(
            update(OutgoingEmail).where(OutgoingEmail.id == email_id, OutgoingEmail.status == OutboxStatus.PENDING)
            .values(status=OutboxStatus.SENDING, next_attempt_at=now)
        ).rowcount == 1
        self.db.commit()
        return claimed

    def release_stuck(self, older_than: datetime) -> int:
        """Emails claimed before `older_than` and still SENDING belong to a process that stopped
        mid-send: they go back to the queue. Commits."""
        count = self.db.execute(
            update(OutgoingEmail).where(OutgoingEmail.status == OutboxStatus.SENDING,
                                        OutgoingEmail.next_attempt_at < older_than)
            .values(status=OutboxStatus.PENDING)
        ).rowcount
        self.db.commit()
        return count

    def save(self) -> None:
        self.db.commit()
