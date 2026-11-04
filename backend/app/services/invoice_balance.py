"""What an invoice has been paid, and whether a payment reminder may go out now (Phase 3 Step 8).

Paid = active allocations of confirmed payments. Anything waiting for the second person's check (a
new payment, a new allocation, a removal or a void asked for) changes nothing until it is confirmed.

A payment reminder is for an overdue invoice only (submitted or accepted, past its due date, with a
balance). It is paused:
  * while a payment touching the invoice awaits its check;
  * for the rest of the day (company time zone) after a payment applied to it is voided. From the
    next day reminders resume, unless a replacement payment is waiting for its check (above).
Kept apart from services/payments.py and services/client_emails.py so both can use it."""
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models import AllocationStatus, Invoice, InvoiceStatus, PaymentAllocation, PaymentStatus
from app.repositories.companies import CompanyRepository
from app.repositories.payments import PaymentRepository
from app.timeutil import as_utc


def counts(a: PaymentAllocation) -> bool:
    """Reduces the invoice's balance now."""
    return a.status == AllocationStatus.ACTIVE and a.payment.status == PaymentStatus.CONFIRMED


def committed(a: PaymentAllocation) -> bool:
    """Counts now or will once checked: what a new allocation can't go beyond."""
    return a.status != AllocationStatus.REMOVED and a.payment.status != PaymentStatus.VOID


def waiting(a: PaymentAllocation) -> bool:
    """Touches the invoice and waits for the second person's check."""
    p = a.payment
    if a.status == AllocationStatus.REMOVED or p.status == PaymentStatus.VOID:
        return False
    return (p.status == PaymentStatus.AWAITING_CHECK or a.status == AllocationStatus.PENDING
            or a.removal_requested_at is not None or p.void_requested_at is not None)


def paid_cents(db: Session, invoice_id: int) -> int:
    return sum(a.amount_cents for a in PaymentRepository(db).for_invoice(invoice_id) if counts(a))


def open_cents(db: Session, invoice: Invoice) -> int:
    """What a new allocation may still cover: the total less what is paid or waiting to be."""
    return invoice.total_cents - sum(a.amount_cents for a in PaymentRepository(db).for_invoice(invoice.id) if committed(a))


def overdue(invoice: Invoice, paid: int, today: date) -> bool:
    return (invoice.status in (InvoiceStatus.SUBMITTED, InvoiceStatus.ACCEPTED) and invoice.due_date is not None
            and invoice.due_date < today and paid < invoice.total_cents)


def reminder_block(db: Session, invoice: Invoice, today: date) -> str:
    """Why a payment reminder can't go out now; "" when it can."""
    allocations = PaymentRepository(db).for_invoice(invoice.id)
    if invoice.status == InvoiceStatus.PAID:
        return "This invoice is paid"
    if not overdue(invoice, sum(a.amount_cents for a in allocations if counts(a)), today):
        return "Only an overdue invoice gets a payment reminder"
    for a in allocations:
        if waiting(a):
            return (f"Payment #{a.payment_id} for this invoice is awaiting its check. "
                    "Reminders resume once another admin has checked it")
    company = CompanyRepository(db).get(invoice.company_id)
    zone = ZoneInfo(company.time_zone if company else "UTC")
    for a in allocations:
        p = a.payment
        if p.status != PaymentStatus.VOID or p.voided_at is None:
            continue
        # What the void itself undid: active allocations, or pending ones it removed (a payment voided
        # before its check). One removed on its own before the void doesn't pause reminders.
        undone = a.status == AllocationStatus.ACTIVE or (
            a.status == AllocationStatus.REMOVED and a.removed_at is not None
            and as_utc(a.removed_at) >= as_utc(p.voided_at))
        if undone and as_utc(p.voided_at).astimezone(zone).date() == today:
            return (f"Payment #{p.id} for this invoice was voided today. Reminders resume tomorrow "
                    "unless a replacement payment is waiting for its check")
    return ""
