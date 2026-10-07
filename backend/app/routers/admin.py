"""HTTP layer for admins: manage accounts, approve pay-rate requests, view each user's totals,
review SUBMITTED receipts (read-only), approve or send back submitted timesheets, and see the
activity log.

Visibility (decided by the product owner): totals and reports include everything a user has
entered — confirmed-but-unsubmitted receipts and not-yet-submitted hours too. Receipt images and
details are visible only once submitted; daily timesheet entries and notes are never exposed."""
from datetime import date

from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.images import mime_for
from app.models import TimesheetStatus, User
from app.schemas import (
    ActivitySummary, MonthlyOverview, RateRequestIn, RateRequestReview, RateStatus, RejectRateRequest, ReceiptOut, ReturnTimesheetRequest, TimesheetReview, UserCreate, UserOut, WeeklyReport,
    WeekSummary,
)
from app.security import require_admin
from app.services import activity, overview, receipt_workflow, reports, timesheets
from app.services import users as user_service
from app.services.receipts import to_out

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class ActiveUpdate(BaseModel):
    is_active: bool


class PasswordReset(BaseModel):
    temporary_password: str = Field(min_length=8, max_length=128)


# ---------------------------------------------------------------- accounts
@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)) -> list[User]:
    return user_service.list_users(db)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> User:
    user = user_service.create_user(db, body)
    activity.record(admin.id, "user_created", target_user_id=user.id)
    return user


@router.patch("/users/{user_id}/active", response_model=UserOut)
def set_active(user_id: int, body: ActiveUpdate, db: Session = Depends(get_db)) -> User:
    return user_service.set_active(db, user_id, body.is_active)


@router.post("/users/{user_id}/reset-password", response_model=UserOut)
def reset_password(
    user_id: int, body: PasswordReset, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> User:
    user = user_service.reset_password(db, user_id, body.temporary_password)
    activity.record(admin.id, "password_reset", target_user_id=user_id)
    return user


# ---------------------------------------------------------------- monthly overview (same view as the user's landing page)
@router.get("/users/{user_id}/overview/monthly", response_model=MonthlyOverview)
def user_monthly_overview(user_id: int, day: date | None = None, db: Session = Depends(get_db)) -> MonthlyOverview:
    """Totals only (hours, pay, expenses, by week); no daily entries, notes or receipt details."""
    return overview.monthly_overview(db, user_service.get_managed_user(db, user_id).id, day or date.today())


# ---------------------------------------------------------------- spend reports + submitted receipts
@router.get("/users/{user_id}/reports/weeks", response_model=list[WeekSummary])
def user_weeks(user_id: int, db: Session = Depends(get_db)) -> list[WeekSummary]:
    return reports.list_weeks(db, user_service.get_managed_user(db, user_id).id)


@router.get("/users/{user_id}/reports/weekly", response_model=WeeklyReport)
def user_weekly_report(user_id: int, day: date | None = None, db: Session = Depends(get_db)) -> WeeklyReport:
    return reports.weekly_report(db, user_service.get_managed_user(db, user_id).id, day or date.today())


@router.get("/users/{user_id}/receipts", response_model=list[ReceiptOut])
def user_submitted_receipts(user_id: int, week_start: date, db: Session = Depends(get_db)) -> list[ReceiptOut]:
    """Submitted receipts in the week containing `week_start` (any day works). Read-only."""
    uid = user_service.get_managed_user(db, user_id).id
    return [to_out(r) for r in receipt_workflow.list_submitted(db, uid, week_start)]


@router.get("/users/{user_id}/receipts/{receipt_id}", response_model=ReceiptOut)
def user_submitted_receipt(user_id: int, receipt_id: int, db: Session = Depends(get_db)) -> ReceiptOut:
    uid = user_service.get_managed_user(db, user_id).id
    return to_out(receipt_workflow.get_submitted(db, uid, receipt_id))


@router.get("/users/{user_id}/receipts/{receipt_id}/image")
def user_submitted_receipt_image(user_id: int, receipt_id: int, db: Session = Depends(get_db)) -> FileResponse:
    uid = user_service.get_managed_user(db, user_id).id
    path = receipt_workflow.submitted_image_path(db, uid, receipt_id)
    return FileResponse(path, media_type=mime_for(path))


# ---------------------------------------------------------------- timesheets
@router.get("/timesheets", response_model=list[TimesheetReview])
def timesheet_queue(
    status_filter: str = TimesheetStatus.SUBMITTED, db: Session = Depends(get_db)
) -> list[TimesheetReview]:
    """All users' weeks in one status — by default those waiting for approval, oldest first."""
    return timesheets.review_queue(db, status_filter)


@router.get("/users/{user_id}/timesheets", response_model=list[TimesheetReview])
def user_timesheet_submissions(user_id: int, db: Session = Depends(get_db)) -> list[TimesheetReview]:
    """Every submission the user has sent, newest first — totals and pay, no daily detail or notes."""
    return timesheets.user_submissions(db, user_service.get_managed_user(db, user_id).id)


@router.get("/timesheets/{submission_id}", response_model=TimesheetReview)
def timesheet_review(submission_id: int, db: Session = Depends(get_db)) -> TimesheetReview:
    return timesheets.get_review(db, submission_id)


@router.get("/timesheets/{submission_id}/attachments/{attachment_id}")
def timesheet_screenshot(submission_id: int, attachment_id: int, db: Session = Depends(get_db)) -> FileResponse:
    path = timesheets.review_attachment_path(db, submission_id, attachment_id)
    return FileResponse(path, media_type=mime_for(path))


@router.post("/timesheets/{submission_id}/approve", response_model=TimesheetReview)
def approve_timesheet(
    submission_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> TimesheetReview:
    review = timesheets.approve(db, submission_id, admin)
    activity.record(admin.id, "timesheet_approved", submission_id=submission_id)
    return review


@router.post("/timesheets/{submission_id}/return", response_model=TimesheetReview)
def return_timesheet(
    submission_id: int, body: ReturnTimesheetRequest,
    admin: User = Depends(require_admin), db: Session = Depends(get_db),
) -> TimesheetReview:
    """Send the submission back with a comment; its days become editable again."""
    review = timesheets.send_back(db, submission_id, admin, body.comment)
    activity.record(admin.id, "timesheet_returned", submission_id=submission_id)
    return review


# ---------------------------------------------------------------- pay-rate requests
@router.get("/rate-requests", response_model=list[RateRequestReview])
def rate_requests(db: Session = Depends(get_db)) -> list[RateRequestReview]:
    """Users waiting for their requested pay rates to be approved, oldest first."""
    return timesheets.list_rate_requests(db)


@router.post("/users/{user_id}/rates/approve", response_model=RateStatus)
def approve_rates(
    user_id: int, body: RateRequestIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> RateStatus:
    """`body` = the requested rates the admin is approving (must still match the request)."""
    uid = user_service.get_managed_user(db, user_id).id
    status = timesheets.approve_rates(db, uid, body)
    activity.record(admin.id, "rates_approved", target_user_id=uid)
    return status


@router.post("/users/{user_id}/rates/reject", response_model=RateStatus)
def reject_rates(
    user_id: int, body: RejectRateRequest, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> RateStatus:
    uid = user_service.get_managed_user(db, user_id).id
    status = timesheets.reject_rates(db, uid, body.comment)
    activity.record(admin.id, "rates_rejected", target_user_id=uid)
    return status


# ---------------------------------------------------------------- activity log
@router.get("/activity", response_model=ActivitySummary)
def activity_summary(days: int = 14, db: Session = Depends(get_db)) -> ActivitySummary:
    """Who used the app and how, over the last `days` days (1-90)."""
    return activity.summary(db, days)
