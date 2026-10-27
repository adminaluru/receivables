"""Activity log: record what users do, and summarise it for the admin's Activity page.

Purpose: confirm real usage during the pilot (who is active, which features are used) with data
that stays in our own database — no third-party analytics.

Recording is best-effort: a logging failure must never break the action being logged.
"""
import json
import logging
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import session_factory
from app.models import ActivityEvent, Role, User
from app.repositories.activity import ActivityRepository
from app.repositories.users import UserRepository
from app.schemas import ActivityDay, ActivityEventOut, ActivitySummary
from app.timeutil import as_utc

logger = logging.getLogger(__name__)

MAX_DAYS = 90
RECENT_LIMIT = 50


def record(user_id: int | None, event: str, **detail: object) -> None:
    """Append one event. `detail` holds ids/counts only — never passwords, tokens or content.

    Uses its own short-lived session, so it never commits, rolls back or expires the caller's
    session: a logging failure can't affect the action being logged."""
    try:
        with session_factory()() as db:
            # The user's company (None for an unknown email at sign-in: shown to no company).
            company_id = db.scalar(select(User.company_id).where(User.id == user_id)) if user_id is not None else None
            ActivityRepository(db).add(ActivityEvent(company_id=company_id, user_id=user_id, event=event,
                                                     detail=json.dumps(detail, default=str)))
    except SQLAlchemyError:
        logger.exception("Could not record activity event %s", event)


def summary(db: Session, days: int, viewer: User) -> ActivitySummary:
    """Daily totals for everyone. The recent-events list leaves out the owner's own events
    (sign-ins, failed sign-ins) unless the owner is looking, as the audit trail does."""
    days = max(1, min(days, MAX_DAYS))
    today = datetime.now(timezone.utc).date()
    first = today - timedelta(days=days - 1)
    start = datetime.combine(first, datetime.min.time(), tzinfo=timezone.utc)

    repo = ActivityRepository(db)
    rows = repo.since(start)
    users_by_day: dict[date, set[int]] = defaultdict(set)
    events_by_day: Counter[date] = Counter()
    all_users: set[int] = set()
    for created, user_id, _event in rows:
        d = as_utc(created).date()
        events_by_day[d] += 1
        if user_id is not None:
            users_by_day[d].add(user_id)
            all_users.add(user_id)

    by_day = [
        ActivityDay(day=first + timedelta(days=i), active_users=len(users_by_day[first + timedelta(days=i)]),
                    events=events_by_day[first + timedelta(days=i)])
        for i in range(days)
    ]
    recent = []
    hidden = None
    if viewer.role != Role.OWNER:
        owner = UserRepository(db).get_owner()
        hidden = owner.id if owner else None
    for ev, email in repo.recent(RECENT_LIMIT, exclude_user_id=hidden):
        try:
            detail = json.loads(ev.detail or "{}")
        except json.JSONDecodeError:
            detail = {}
        recent.append(ActivityEventOut(id=ev.id, user_id=ev.user_id, user_email=email, event=ev.event,
                                       detail=detail, created_at=as_utc(ev.created_at)))
    return ActivitySummary(
        days=days,
        active_users=len(all_users),
        events_by_type=dict(Counter(e for _c, _u, e in rows).most_common()),
        by_day=by_day,
        recent=recent,
    )
