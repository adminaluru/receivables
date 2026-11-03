"""HTTP layer for admins: manage accounts, approve pay-rate requests, view each user's totals,
review SUBMITTED receipts (read-only), approve or send back submitted timesheets, and see the
activity log.

Visibility (decided by the product owner): totals and reports include everything a user has
entered — confirmed-but-unsubmitted receipts and not-yet-submitted hours too. Receipt images and
details are visible only once submitted. Daily timesheet entries and notes are not shown on screen;
they appear only in the timesheet download (ZIP), and every download is recorded in the activity log."""
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.images import mime_for
from app.models import Inquiry, Role, TimesheetStatus, User
from app.schemas import (
    AccountCreate, AccountListItem, AccountUpdate, AccountWithPassword, ActiveUpdate, ActivitySummary, AdvanceOut, AdvancePaidIn,
    AdvanceRecordIn, AdvanceRejectIn, AdvanceSummary, AuditEntryOut, BillableExpenseOut, DeleteAccountRequest,
    EmployeeProfileOut, ExpenseTagIn,
    InquiryHandledUpdate, InquiryOut, MonthlyOverview, NewAdminAlert, NotificationSettingOut,
    NotificationSettings, NotificationUpdate, PendingCounts, ProfileAssignmentIn, RateRequestIn, RateRequestReview, RateStatus,
    ReceiptBillingOut, ReceiptOut, RejectRateRequest, RepaymentIn, ReturnTimesheetRequest, TimesheetReview, UserOut, WeekSummary,
    WeeklyReport,
)
from app.security import require_admin, require_owner
from app.services import activity, admin_digest, advances, audit, billable_expenses, inquiries, notifications, overview, profiles, receipt_workflow, reports, timesheets
from app.services.timesheet_export import export_timesheets
from app.services import users as user_service
from app.services.receipts import to_out

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _with_password(user: User, issued: user_service.IssuedPassword, actor: User, reason: str,
                   background: BackgroundTasks) -> AccountWithPassword:
    """A user's password goes back in the response (shown once); an admin's is emailed to them only."""
    out = UserOut.model_validate(user)
    if user_service.password_is_emailed(user.role):
        background.add_task(notifications.temporary_password, user.id, actor.full_name or actor.email,
                            issued.password, issued.expires_at, reason)
        return AccountWithPassword(user=out, emailed_to=user.email, expires_at=issued.expires_at)
    return AccountWithPassword(user=out, temporary_password=issued.password, expires_at=issued.expires_at)


# ---------------------------------------------------------------- accounts
# Who may do what to whom is decided in app/permissions.py (called by every service below);
# the routes only parse and shape. "/users/{id}/..." routes act on any account id — users and admins.
@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)) -> list[User]:
    return user_service.list_users(db)


@router.get("/admins", response_model=list[AccountListItem])
def list_admins(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[AccountListItem]:
    """Admins and the owner (owner first). The owner's account status is shown
    to the owner only."""
    return user_service.list_admins(db, admin)


@router.post("/users", response_model=AccountWithPassword, status_code=status.HTTP_201_CREATED)
def create_user(
    body: AccountCreate, background: BackgroundTasks, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AccountWithPassword:
    """The temporary password is system-generated and shown once, in this response only."""
    return _with_password(*user_service.create_account(db, admin, body, Role.USER), admin, "created", background)


@router.post("/admins", response_model=AccountWithPassword, status_code=status.HTTP_201_CREATED)
def create_admin(
    body: AccountCreate, background: BackgroundTasks, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AccountWithPassword:
    """The temporary password is emailed to the new admin, never returned. 503 without email.
    When a regular admin creates one, the owner is emailed too."""
    user, issued = user_service.create_account(db, admin, body, Role.ADMIN)
    result = _with_password(user, issued, admin, "created", background)
    background.add_task(notifications.admin_acted_on_admin, admin.id, user.id, "created")
    return result


@router.patch("/users/{user_id}", response_model=UserOut)
def update_account(
    user_id: int, body: AccountUpdate, background: BackgroundTasks,
    admin: User = Depends(require_admin), db: Session = Depends(get_db),
) -> User:
    """Name and/or email. An admin may rename another admin, but only the owner changes an admin's email."""
    target, changes = user_service.update_details(db, admin, user_id, body)
    if changes:
        background.add_task(notifications.admin_acted_on_admin, admin.id, target.id, "edited",
                            notifications.describe_changes(changes))
    return target


@router.get("/users/{user_id}/profile", response_model=EmployeeProfileOut)
def get_profile(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> EmployeeProfileOut:
    """Role, responsibilities, client placement and the employee's own contact details."""
    return profiles.profile_for_admin(db, admin, user_id)


@router.put("/users/{user_id}/profile", response_model=EmployeeProfileOut)
def update_profile(
    user_id: int, body: ProfileAssignmentIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> EmployeeProfileOut:
    """Set the employee's role, responsibilities and client. Contact details are the employee's own."""
    return profiles.update_assignment(db, admin, user_id, body)


@router.patch("/users/{user_id}/active", response_model=UserOut)
def set_active(
    user_id: int, body: ActiveUpdate, background: BackgroundTasks,
    admin: User = Depends(require_admin), db: Session = Depends(get_db),
) -> User:
    target, changed = user_service.set_active(db, admin, user_id, body.is_active)
    if changed:
        background.add_task(notifications.admin_acted_on_admin, admin.id, target.id,
                            "reactivated" if body.is_active else "deactivated")
    return target


@router.post("/users/{user_id}/reset-password", response_model=AccountWithPassword)
def reset_password(
    user_id: int, background: BackgroundTasks, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AccountWithPassword:
    """New system-generated temporary password: shown once in this response for a user, emailed
    to them for an admin (503 without email)."""
    result = _with_password(*user_service.reset_password(db, admin, user_id), admin, "reset", background)
    background.add_task(notifications.admin_acted_on_admin, admin.id, user_id, "password_reset")
    return result


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    user_id: int, body: DeleteAccountRequest, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> None:
    """Owner only; the account must already be deactivated and its email typed to confirm."""
    user_service.delete_account(db, admin, user_id, body.confirm_email)


# ---------------------------------------------------------------- audit trail
@router.get("/audit", response_model=list[AuditEntryOut])
def audit_trail(limit: int = 200, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[AuditEntryOut]:
    """Newest first. Admins see actions on regular users; the owner sees everything."""
    return audit.entries_for(db, admin, limit)


@router.get("/audit/new-admins", response_model=list[NewAdminAlert],
            dependencies=[Depends(require_owner)])
def new_admin_alerts(db: Session = Depends(get_db)) -> list[NewAdminAlert]:
    return audit.new_admins(db)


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


@router.get("/users/{user_id}/receipts/{receipt_id}/billing", response_model=ReceiptBillingOut)
def user_receipt_billing(user_id: int, receipt_id: int, db: Session = Depends(get_db)) -> ReceiptBillingOut:
    """Reimbursable or billable: the client's part, the markup, and the assignments to choose from."""
    uid = user_service.get_managed_user(db, user_id).id
    return billable_expenses.receipt_billing(db, uid, receipt_id)


@router.put("/users/{user_id}/receipts/{receipt_id}/billing", response_model=ReceiptBillingOut)
def set_user_receipt_billing(user_id: int, receipt_id: int, body: ExpenseTagIn, admin: User = Depends(require_admin),
                             db: Session = Depends(get_db)) -> ReceiptBillingOut:
    """Change a submitted receipt's tag, with a reason. Audited."""
    uid = user_service.get_managed_user(db, user_id).id
    return billable_expenses.change_tag(db, admin, uid, receipt_id, body)


@router.get("/billable-expenses", response_model=list[BillableExpenseOut])
def unbilled_expenses(party_id: int | None = None, db: Session = Depends(get_db)) -> list[BillableExpenseOut]:
    """Submitted billable expenses not invoiced yet, with their client's billing period."""
    return billable_expenses.unbilled(db, party_id)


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


@router.get("/users/{user_id}/timesheets/export", response_class=Response,
            responses={200: {"content": {"application/zip": {}}, "description": "ZIP of CSVs and screenshots"}})
def export_user_timesheets(
    user_id: int, start: date, end: date, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> Response:
    """Download a period (e.g. a month or a week) as a ZIP: daily hours with notes, submission
    totals and pay, and the attached screenshots."""
    export = export_timesheets(db, user_id, start, end)
    activity.record(admin.id, "timesheets_exported", target_user_id=user_id, start=start, end=end)
    return Response(export.content, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{export.filename}"'})


@router.get("/timesheets/{submission_id}", response_model=TimesheetReview)
def timesheet_review(submission_id: int, db: Session = Depends(get_db)) -> TimesheetReview:
    return timesheets.get_review(db, submission_id)


@router.get("/timesheets/{submission_id}/attachments/{attachment_id}")
def timesheet_screenshot(submission_id: int, attachment_id: int, db: Session = Depends(get_db)) -> FileResponse:
    path = timesheets.review_attachment_path(db, submission_id, attachment_id)
    return FileResponse(path, media_type=mime_for(path))


@router.post("/timesheets/{submission_id}/approve", response_model=TimesheetReview)
def approve_timesheet(
    submission_id: int, background: BackgroundTasks,
    admin: User = Depends(require_admin), db: Session = Depends(get_db),
) -> TimesheetReview:
    review = timesheets.approve(db, submission_id, admin)
    activity.record(admin.id, "timesheet_approved", submission_id=submission_id)
    background.add_task(notifications.timesheet_status_to_employee, submission_id)
    return review


@router.post("/timesheets/{submission_id}/return", response_model=TimesheetReview)
def return_timesheet(
    submission_id: int, body: ReturnTimesheetRequest, background: BackgroundTasks,
    admin: User = Depends(require_admin), db: Session = Depends(get_db),
) -> TimesheetReview:
    """Send the submission back with a comment; its days become editable again."""
    review = timesheets.send_back(db, submission_id, admin, body.comment)
    activity.record(admin.id, "timesheet_returned", submission_id=submission_id)
    background.add_task(notifications.timesheet_status_to_employee, submission_id)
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


# ---------------------------------------------------------------- advances
@router.get("/advances", response_model=list[AdvanceOut])
def list_advances(status_filter: str | None = None, user_id: int | None = None,
                  db: Session = Depends(get_db)) -> list[AdvanceOut]:
    """All advances, newest first. `status_filter`: requested, approved, rejected, paid, settled,
    outstanding (paid, not yet repaid) or all."""
    return advances.list_advances(db, status_filter, user_id)


@router.get("/users/{user_id}/advances", response_model=AdvanceSummary)
def user_advances(user_id: int, db: Session = Depends(get_db)) -> AdvanceSummary:
    return advances.user_summary(db, user_id)


@router.post("/advances", response_model=AdvanceOut, status_code=status.HTTP_201_CREATED)
def record_advance(body: AdvanceRecordIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> AdvanceOut:
    """Record an advance that was already given to an employee (skips the request step)."""
    advance = advances.record_paid_advance(db, admin, body)
    activity.record(admin.id, "advance_recorded", advance_id=advance.id, target_user_id=body.user_id)
    return advance


@router.post("/advances/{advance_id}/approve", response_model=AdvanceOut)
def approve_advance(advance_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> AdvanceOut:
    advance = advances.approve(db, admin, advance_id)
    activity.record(admin.id, "advance_approved", advance_id=advance_id)
    return advance


@router.post("/advances/{advance_id}/reject", response_model=AdvanceOut)
def reject_advance(
    advance_id: int, body: AdvanceRejectIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AdvanceOut:
    advance = advances.reject(db, admin, advance_id, body.comment)
    activity.record(admin.id, "advance_rejected", advance_id=advance_id)
    return advance


@router.post("/advances/{advance_id}/paid", response_model=AdvanceOut)
def mark_advance_paid(
    advance_id: int, body: AdvancePaidIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AdvanceOut:
    advance = advances.mark_paid(db, admin, advance_id, body)
    activity.record(admin.id, "advance_paid", advance_id=advance_id)
    return advance


@router.post("/advances/{advance_id}/repayments", response_model=AdvanceOut)
def record_repayment(
    advance_id: int, body: RepaymentIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AdvanceOut:
    advance = advances.record_repayment(db, admin, advance_id, body)
    activity.record(admin.id, "advance_repayment_recorded", advance_id=advance_id, amount_cents=body.amount_cents)
    return advance


# ---------------------------------------------------------------- submission emails (owner)
@router.get("/notifications", response_model=NotificationSettings, dependencies=[Depends(require_owner)])
def notification_settings(db: Session = Depends(get_db)) -> NotificationSettings:
    """Which admins are emailed when employees submit timesheets or expenses."""
    return notifications.settings(db)


@router.put("/notifications/{admin_id}", response_model=NotificationSettingOut)
def update_notification_setting(
    admin_id: int, body: NotificationUpdate, admin: User = Depends(require_owner), db: Session = Depends(get_db)
) -> NotificationSettingOut:
    return notifications.update(db, admin, admin_id, body)


# ---------------------------------------------------------------- website inquiries
def _website_inquiries_on(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    """Only for a company with the website-inquiries flag (Kalven); 404 for every other company."""
    inquiries.require_inbox(db, admin.company_id)


@router.get("/inquiries", response_model=list[InquiryOut], dependencies=[Depends(_website_inquiries_on)])
def list_inquiries(db: Session = Depends(get_db)) -> list[Inquiry]:
    """Contact Us and Free Business Assessment submissions, newest first."""
    return inquiries.list_recent(db)


@router.patch("/inquiries/{inquiry_id}", response_model=InquiryOut, dependencies=[Depends(_website_inquiries_on)])
def set_inquiry_handled(inquiry_id: int, body: InquiryHandledUpdate, db: Session = Depends(get_db)) -> Inquiry:
    return inquiries.set_handled(db, inquiry_id, body.handled)


# ---------------------------------------------------------------- activity log
@router.get("/pending", response_model=PendingCounts)
def pending_counts(db: Session = Depends(get_db)) -> PendingCounts:
    """How many timesheets, pay-rate requests and advances are waiting for an admin."""
    return admin_digest.counts(db)


@router.get("/activity", response_model=ActivitySummary)
def activity_summary(days: int = 14, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> ActivitySummary:
    """Who used the app and how, over the last `days` days (1-90). The owner's own events
    are listed for the owner only."""
    return activity.summary(db, days, admin)
