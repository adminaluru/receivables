"""Data access for sent reminders. The only module that queries the reminder_log table."""
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import ReminderLog


class ReminderRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def claim(self, user_id: int, kind: str, day: date) -> bool:
        """Record that this reminder is being sent. False if it was already sent (or claimed by
        another process) that day. Commits."""
        self.db.add(ReminderLog(user_id=user_id, kind=kind, sent_on=day))
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True
