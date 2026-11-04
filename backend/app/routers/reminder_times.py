"""HTTP layer for Admin › Reminders: the company's own reminder times. Admins and the owner; the
company is always the caller's own. The time zone shown is read-only here (owner: Company page)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import ReminderTimesIn, ReminderTimesOut
from app.security import require_admin
from app.services import reminder_times

router = APIRouter(prefix="/api/admin/reminder-times", tags=["reminder times"])


@router.get("", response_model=ReminderTimesOut)
def read(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> ReminderTimesOut:
    return reminder_times.get(db, admin)


@router.put("", response_model=ReminderTimesOut)
def update(body: ReminderTimesIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> ReminderTimesOut:
    """Days and hour for the timesheet reminder and the admin summary, in the company's time zone. Audited."""
    return reminder_times.update(db, admin, body)
