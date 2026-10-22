"""Data access for the activity log. The only module that queries activity_events."""
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import ActivityEvent, User


class ActivityRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, event: ActivityEvent) -> None:
        self.db.add(event)
        self.db.commit()

    def since(self, start: datetime) -> list[tuple[datetime, int | None, str]]:
        """(created_at, user_id, event) for every event since `start` — small enough to aggregate in Python,
        which keeps date bucketing identical on SQLite and PostgreSQL."""
        rows = self.db.execute(
            select(ActivityEvent.created_at, ActivityEvent.user_id, ActivityEvent.event)
            .where(ActivityEvent.created_at >= start)
        ).all()
        return [(c, u, e) for c, u, e in rows]

    def recent(self, limit: int, exclude_user_id: int | None = None) -> list[tuple[ActivityEvent, str | None]]:
        q = select(ActivityEvent, User.email).join(User, ActivityEvent.user_id == User.id, isouter=True)
        if exclude_user_id is not None:
            q = q.where(or_(ActivityEvent.user_id.is_(None), ActivityEvent.user_id != exclude_user_id))
        rows = self.db.execute(
            q.order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc()).limit(limit)
        ).all()
        return [(ev, email) for ev, email in rows]

