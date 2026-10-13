"""HTTP layer for the signed-in employee's advances: see them with totals, request one, and cancel a
request that hasn't been decided. Admins manage advances under /api/admin/advances."""
from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import AdvanceOut, AdvanceRequestIn, AdvanceSummary
from app.security import require_user
from app.services import activity, advances, notifications

router = APIRouter(prefix="/api/advances", tags=["advances"])


@router.get("", response_model=AdvanceSummary)
def my_advances(user: User = Depends(require_user), db: Session = Depends(get_db)) -> AdvanceSummary:
    return advances.my_advances(db, user)


@router.post("", response_model=AdvanceOut, status_code=status.HTTP_201_CREATED)
def request_advance(
    body: AdvanceRequestIn, background: BackgroundTasks, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> AdvanceOut:
    advance = advances.request_advance(db, user, body)
    activity.record(user.id, "advance_requested", advance_id=advance.id, amount_cents=advance.amount_cents)
    background.add_task(notifications.advance_requested, advance.id)
    return advance


@router.delete("/{advance_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_request(advance_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)) -> None:
    advances.cancel_request(db, user, advance_id)
    activity.record(user.id, "advance_cancelled", advance_id=advance_id)
