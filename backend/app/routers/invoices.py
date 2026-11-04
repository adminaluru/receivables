"""HTTP layer for invoices (Phase 3 Step 7): admins and the owner only."""
from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.images import mime_for
from app.models import User
from app.schemas import (
    ClientEmailOut, InvoiceBuildIn, InvoiceDetailOut, InvoiceOut, InvoiceReasonIn, InvoiceSubmitIn, PeriodToBuildOut,
    ReceiptDateIn, ReminderReplyIn,
)
from app.security import require_admin
from app.services import invoice_build, invoices, payment_reminders
from app.services.policies import company_today

router = APIRouter(prefix="/api/admin", tags=["invoices"], dependencies=[Depends(require_admin)])


@router.get("/invoices/to-build", response_model=list[PeriodToBuildOut])
def periods_to_build(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[PeriodToBuildOut]:
    """Ended billing periods with something left to bill, and whether every day is confirmed."""
    return invoice_build.to_build(db, admin)


@router.post("/invoices/build", response_model=list[InvoiceOut], status_code=status.HTTP_201_CREATED)
def build_invoices(body: InvoiceBuildIn, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)) -> list[InvoiceOut]:
    """Build (or rebuild) one client's invoices for one period: one per PO, one for hours without a
    PO. A period that isn't fully confirmed needs partial = true and a reason. Audited."""
    built = invoice_build.build(db, admin, body.party_id, body.period_start, body.partial, body.reason)
    return [invoices.to_out(db, i, company_today(db, admin.company_id)) for i in built]


@router.get("/invoices", response_model=list[InvoiceOut])
def list_invoices(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[InvoiceOut]:
    return invoices.list_invoices(db, admin)


@router.get("/invoices/{invoice_id}", response_model=InvoiceDetailOut)
def get_invoice(invoice_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> InvoiceDetailOut:
    return invoices.detail(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/ready", response_model=InvoiceDetailOut)
def mark_ready(invoice_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> InvoiceDetailOut:
    invoices.mark_ready(db, admin, invoice_id)
    return invoices.detail(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/submit", response_model=InvoiceDetailOut)
def submit(invoice_id: int, body: InvoiceSubmitIn, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)) -> InvoiceDetailOut:
    """Allocate the number, date it today and record how it went to the client. Audited."""
    invoices.submit(db, admin, invoice_id, body)
    return invoices.detail(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/accept", response_model=InvoiceDetailOut)
def accept(invoice_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> InvoiceDetailOut:
    invoices.accept(db, admin, invoice_id)
    return invoices.detail(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/reject", response_model=InvoiceDetailOut)
def reject(invoice_id: int, body: InvoiceReasonIn, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)) -> InvoiceDetailOut:
    """The client rejected it: back to Draft, numbered per resubmission_numbering."""
    invoices.reject(db, admin, invoice_id, body)
    return invoices.detail(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/void", response_model=InvoiceDetailOut)
def void(invoice_id: int, body: InvoiceReasonIn, admin: User = Depends(require_admin),
         db: Session = Depends(get_db)) -> InvoiceDetailOut:
    invoices.void(db, admin, invoice_id, body)
    return invoices.detail(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/receipt-date", response_model=InvoiceDetailOut)
def receipt_date(invoice_id: int, body: ReceiptDateIn, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)) -> InvoiceDetailOut:
    """The day the client received it ("from receipt" terms): sets the due date. Audited."""
    invoices.record_receipt_date(db, admin, invoice_id, body)
    return invoices.detail(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/payment-reminder", response_model=ClientEmailOut)
def payment_reminder(invoice_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> ClientEmailOut:
    """A payment reminder draft for an overdue invoice, to review and send. Never sent automatically."""
    return payment_reminders.draft(db, admin, invoice_id)


@router.post("/invoices/{invoice_id}/payment-reminders/{email_id}/reply", response_model=InvoiceDetailOut)
def reminder_reply(invoice_id: int, email_id: int, body: ReminderReplyIn, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)) -> InvoiceDetailOut:
    """The client answered a reminder: recorded, so the next one doesn't copy in the escalation contact."""
    payment_reminders.record_reply(db, admin, invoice_id, email_id, body)
    return invoices.detail(db, admin, invoice_id)


@router.get("/invoices/{invoice_id}/submissions/{attempt}/pdf")
def submission_pdf(invoice_id: int, attempt: int, db: Session = Depends(get_db)) -> Response:
    """The PDF exactly as submitted (attempt 1, 2, … of the invoice)."""
    data, name = invoices.pdf_file(db, invoice_id, attempt)
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})


@router.get("/invoices/{invoice_id}/lines/{line_id}/receipt")
def line_receipt(invoice_id: int, line_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """The receipt image of an expense line, for the review before Ready."""
    path = invoices.receipt_image_path(db, invoice_id, line_id)
    return FileResponse(path, media_type=mime_for(path))
