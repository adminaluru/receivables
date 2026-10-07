"""The logged-in user's monthly overview (landing page)."""
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import MonthlyOverview
from app.security import require_user
from app.services import overview

router = APIRouter(prefix="/api/overview", tags=["overview"])


@router.get("/monthly", response_model=MonthlyOverview)
def my_month(day: date | None = None, user: User = Depends(require_user), db: Session = Depends(get_db)) -> MonthlyOverview:
    """`day` may be any date; covers the calendar month containing it (default: this month)."""
    return overview.monthly_overview(db, user.id, day or date.today())
