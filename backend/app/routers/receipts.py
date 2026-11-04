"""HTTP layer for receipts (role=user). No business logic and no database access here —
parse the request, call the workflow service, shape the response."""
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.images import mime_for
from app.models import User
from app.schemas import ExpenseBillingOption, ReceiptConfirm, ReceiptOut, SubmitWeekRequest, SubmitWeekResult, UploadAccepted
from app.security import require_user
from app.services import activity, billable_expenses, notifications, receipt_queue
from app.services import receipt_workflow as workflow
from app.services.receipts import to_out

router = APIRouter(prefix="/api/receipts", tags=["receipts"])


@router.post("", response_model=UploadAccepted, status_code=status.HTTP_202_ACCEPTED)
def upload_receipt(
    file: UploadFile, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> UploadAccepted:
    """Returns immediately; the receipt joins the reading queue (one at a time, in upload order).
    Poll GET /{id} for status."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # read one extra byte so the service can detect "too large"
    accepted, receipt = workflow.upload(db, user.company_id, user.id, data, file.filename or "")
    if receipt is not None:
        activity.record(user.id, "receipt_uploaded", receipt_id=receipt.id)
        receipt_queue.enqueue(receipt.id)
    return accepted


@router.post("/submit", response_model=SubmitWeekResult)
def submit_week(
    body: SubmitWeekRequest, background: BackgroundTasks, user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> SubmitWeekResult:
    """Send the week's confirmed receipts to the admin. They are locked afterwards."""
    result = workflow.submit_week(db, user.id, body.week_start)
    activity.record(user.id, "receipts_submitted", week_start=body.week_start, count=result.submitted_count)
    background.add_task(notifications.expenses_submitted, user.id, result.week_start, result.submitted_count)
    return result


@router.get("", response_model=list[ReceiptOut])
def list_receipts(
    status_filter: str | None = None, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> list[ReceiptOut]:
    return [to_out(r) for r in workflow.list_own(db, user.id, status_filter)]


@router.get("/billing-options", response_model=list[ExpenseBillingOption])
def billing_options(receipt_date: date, user: User = Depends(require_user),
                    db: Session = Depends(get_db)) -> list[ExpenseBillingOption]:
    """The user's assignments active on the receipt's date and what each client pays for, so the
    review screen can pre-fill "Bill to client"."""
    return billable_expenses.options(db, user.id, receipt_date)


@router.get("/{receipt_id}", response_model=ReceiptOut)
def get_receipt(receipt_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)) -> ReceiptOut:
    return to_out(workflow.get_own(db, user.id, receipt_id))


@router.get("/{receipt_id}/image")
def get_receipt_image(receipt_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)) -> FileResponse:
    path = workflow.image_path(db, user.id, receipt_id)
    return FileResponse(path, media_type=mime_for(path))


@router.post("/{receipt_id}/confirm", response_model=ReceiptOut)
def confirm_receipt(
    receipt_id: int, body: ReceiptConfirm, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> ReceiptOut:
    receipt = workflow.confirm(db, user.id, receipt_id, body)
    activity.record(user.id, "receipt_confirmed", receipt_id=receipt_id)
    return to_out(receipt)


@router.post("/{receipt_id}/retry", response_model=UploadAccepted, status_code=status.HTTP_202_ACCEPTED)
def retry_receipt(
    receipt_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)
) -> UploadAccepted:
    receipt = workflow.prepare_retry(db, user.id, receipt_id)
    receipt_queue.enqueue(receipt.id)
    return UploadAccepted(receipt_id=receipt.id, status=receipt.status)


@router.delete("/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_receipt(receipt_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)) -> None:
    workflow.delete(db, user.id, receipt_id)
