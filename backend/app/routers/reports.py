"""The logged-in user's own weekly reports."""
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import WeeklyReport, WeekSummary
from app.security import require_user
from app.services import reports

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/weeks", response_model=list[WeekSummary])
def my_weeks(user: User = Depends(require_user), db: Session = Depends(get_db)) -> list[WeekSummary]:
    return reports.list_weeks(db, user.id)


@router.get("/weekly", response_model=WeeklyReport)
def my_weekly_report(
    day: date | None = None, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> WeeklyReport:
    """`day` may be any date; the report covers the Sunday→Saturday week containing it (default: this week)."""
    return reports.weekly_report(db, user.id, day or date.today())
