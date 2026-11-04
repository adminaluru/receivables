"""HTTP layer for the logged-in user's own timesheets (role=user)."""
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.images import mime_for
from app.models import TimesheetStatus, User
from app.schemas import (
    MyAssignmentOut,
    RateRequestIn,
    RateStatus,
    TimesheetHistoryRow,
    TimesheetSubmissionOut,
    TimesheetWeek,
    TimesheetWeekIn,
)
from app.security import require_user
from app.services import activity, notifications, timesheets

router = APIRouter(prefix="/api/timesheets", tags=["timesheets"])
me_router = APIRouter(prefix="/api/me", tags=["timesheets"])


@me_router.get("/assignments", response_model=list[MyAssignmentOut])
def my_assignments(user: User = Depends(require_user), db: Session = Depends(get_db)) -> list[MyAssignmentOut]:
    """Your own assignments, for picking the client on a timesheet line: client and dates, never rates."""
    return timesheets.my_assignments(db, user.id)


@router.get("/weekly", response_model=TimesheetWeek)
def my_week(day: date | None = None, user: User = Depends(require_user), db: Session = Depends(get_db)) -> TimesheetWeek:
    """`day` may be any date; returns the Sunday→Saturday week containing it (default: this week)."""
    return timesheets.weekly_timesheet(db, user.id, day or date.today())


@router.put("/weekly", response_model=TimesheetWeek)
def save_my_week(
    body: TimesheetWeekIn, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> TimesheetWeek:
    """Replace the whole week. Idempotent (PUT): sending the same body again changes nothing."""
    week = timesheets.save_week(db, user.id, body)
    activity.record(user.id, "timesheet_saved", week_start=week.week_start)
    return week


@router.get("/history", response_model=list[TimesheetHistoryRow])
def my_history(user: User = Depends(require_user), db: Session = Depends(get_db)) -> list[TimesheetHistoryRow]:
    """One row per submission, plus a row per week for days not submitted yet; newest week first."""
    return timesheets.history(db, user.id)


@router.get("/returned", response_model=list[TimesheetSubmissionOut])
def my_unacknowledged_returns(
    user: User = Depends(require_user), db: Session = Depends(get_db)
) -> list[TimesheetSubmissionOut]:
    """Submissions the admin sent back that the user hasn't acknowledged yet (shown as a pop-up)."""
    return timesheets.unacknowledged_returns(db, user.id)


@router.post("/submissions/{submission_id}/acknowledge", response_model=TimesheetSubmissionOut)
def acknowledge_my_return(
    submission_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> TimesheetSubmissionOut:
    """The user has read why it was sent back. Idempotent."""
    submission = timesheets.acknowledge_return(db, user.id, submission_id)
    activity.record(user.id, "timesheet_return_acknowledged", submission_id=submission_id)
    return submission


@router.get("/rates", response_model=RateStatus)
def my_rates(user: User = Depends(require_user), db: Session = Depends(get_db)) -> RateStatus:
    """Approved rates (used for pay) and any request waiting for the admin."""
    return timesheets.get_rate_status(db, user.id)


@router.put("/rates", response_model=RateStatus)
def request_my_rates(body: RateRequestIn, user: User = Depends(require_user), db: Session = Depends(get_db)) -> RateStatus:
    """Request new hourly/overtime rates (cents per hour). They apply only after admin approval."""
    status = timesheets.request_rates(db, user, body)
    activity.record(user.id, "rates_requested")
    return status


@router.delete("/rates/request", response_model=RateStatus)
def cancel_my_rate_request(user: User = Depends(require_user), db: Session = Depends(get_db)) -> RateStatus:
    return timesheets.cancel_rate_request(db, user)


@router.post("/{week_start}/attachments", response_model=TimesheetWeek)
def add_screenshot(
    week_start: date, file: UploadFile, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> TimesheetWeek:
    """Attach a screenshot to the week's next submission. Re-uploading the same image is a no-op."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # one extra byte so the service can detect "too large"
    return timesheets.add_attachment(db, user.id, week_start, data, file.filename or "")


@router.get("/{week_start}/attachments/{attachment_id}")
def get_screenshot(
    week_start: date, attachment_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> FileResponse:
    path = timesheets.attachment_path(db, user.id, week_start, attachment_id)
    return FileResponse(path, media_type=mime_for(path))


@router.delete("/{week_start}/attachments/{attachment_id}", response_model=TimesheetWeek)
def remove_screenshot(
    week_start: date, attachment_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> TimesheetWeek:
    return timesheets.remove_attachment(db, user.id, week_start, attachment_id)


@router.post("/{week_start}/submit", response_model=TimesheetWeek)
def submit_week(
    week_start: date, background: BackgroundTasks, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> TimesheetWeek:
    """Submit the days logged since the last submission, as a new row for the admin to approve.
    Those days lock until approved, or until the admin sends them back."""
    week = timesheets.submit_week(db, user.id, week_start)
    activity.record(user.id, "timesheet_submitted", week_start=week_start)
    background.add_task(notifications.timesheet_submitted, user.id, week_start)
    newest = max((s.id for s in week.submissions if s.status == TimesheetStatus.SUBMITTED), default=None)
    if newest is not None:
        background.add_task(notifications.timesheet_status_to_employee, newest)
    return week
