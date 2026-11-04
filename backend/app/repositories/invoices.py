"""Data access for invoices. The only module that queries invoices, invoice_lines, invoice_line_days,
invoice_submissions, invoice_number_counters and invoice_events."""
from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Invoice, InvoiceEvent, InvoiceLine, InvoiceLineDay, InvoiceNumberCounter, InvoiceStatus, InvoiceSubmission,
)

Slot = tuple[int, date, str]  # (assignment id, day, kind)


class InvoiceRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, invoice_id: int) -> Invoice | None:
        return self.db.get(Invoice, invoice_id)

    def all(self) -> list[Invoice]:
        """Newest period first."""
        return list(self.db.scalars(select(Invoice).order_by(Invoice.period_end.desc(), Invoice.id.desc())))

    def of_group(self, party_id: int, po_id: int | None, start: date, end: date) -> list[Invoice]:
        """The group's invoices that aren't void (original first, then supplementary ones)."""
        po = Invoice.purchase_order_id.is_(None) if po_id is None else Invoice.purchase_order_id == po_id
        return list(self.db.scalars(select(Invoice).where(
            Invoice.party_id == party_id, po, Invoice.period_start == start, Invoice.period_end == end,
            Invoice.status != InvoiceStatus.VOID).order_by(Invoice.id)))

    def billed_minutes(self, assignment_ids: list[int], first: date, last: date,
                       except_invoice_ids: tuple[int, ...] = (), sent_only: bool = False) -> dict[Slot, int]:
        """Minutes already on invoices that aren't void (drafts included; with `sent_only`, only those
        submitted to the client), per assignment, day and kind."""
        out: dict[Slot, int] = defaultdict(int)
        if not assignment_ids:
            return out
        q = (select(InvoiceLineDay.assignment_id, InvoiceLineDay.work_date, InvoiceLineDay.kind, InvoiceLineDay.minutes)
             .join(InvoiceLine, InvoiceLineDay.invoice_line_id == InvoiceLine.id)
             .join(Invoice, InvoiceLine.invoice_id == Invoice.id)
             .where(InvoiceLineDay.assignment_id.in_(assignment_ids), InvoiceLineDay.work_date >= first,
                    InvoiceLineDay.work_date <= last, Invoice.status != InvoiceStatus.VOID))
        if except_invoice_ids:
            q = q.where(Invoice.id.not_in(except_invoice_ids))
        if sent_only:
            q = q.where(Invoice.status.in_(InvoiceStatus.SENT))
        for a, d, kind, minutes in self.db.execute(q):
            out[(a, d, kind)] += minutes
        return out

    def billed_receipt_ids(self, except_invoice_ids: tuple[int, ...] = ()) -> set[int]:
        """Receipts on invoices that aren't void."""
        q = (select(InvoiceLine.receipt_id).join(Invoice, InvoiceLine.invoice_id == Invoice.id)
             .where(InvoiceLine.receipt_id.is_not(None), Invoice.status != InvoiceStatus.VOID))
        if except_invoice_ids:
            q = q.where(Invoice.id.not_in(except_invoice_ids))
        return set(self.db.scalars(q))

    def submissions(self, invoice_id: int) -> list[InvoiceSubmission]:
        return list(self.db.scalars(select(InvoiceSubmission).where(InvoiceSubmission.invoice_id == invoice_id)
                                    .order_by(InvoiceSubmission.attempt)))

    def submission(self, submission_id: int) -> InvoiceSubmission | None:
        return self.db.get(InvoiceSubmission, submission_id)

    def submissions_to_party_since(self, party_id: int, since) -> list[InvoiceSubmission]:
        return list(self.db.scalars(
            select(InvoiceSubmission).join(Invoice, InvoiceSubmission.invoice_id == Invoice.id)
            .where(Invoice.party_id == party_id, InvoiceSubmission.submitted_at >= since)))

    def events(self, invoice_id: int) -> list[InvoiceEvent]:
        """Newest first."""
        return list(self.db.scalars(select(InvoiceEvent).where(InvoiceEvent.invoice_id == invoice_id)
                                    .order_by(InvoiceEvent.created_at.desc(), InvoiceEvent.id.desc())))

    def number_taken(self, number: str) -> bool:
        """On an invoice now, or used by any submission (voided numbers included)."""
        return bool(self.db.scalar(select(Invoice.id).where(Invoice.number == number).limit(1))
                    or self.db.scalar(select(InvoiceSubmission.id).where(InvoiceSubmission.number == number).limit(1)))

    def lock_counter(self, year: int) -> InvoiceNumberCounter:
        """The year's counter, locked until the transaction ends (created at 0 if missing). Two
        submissions at once wait for each other here, so they never get the same number."""
        q = select(InvoiceNumberCounter).where(InvoiceNumberCounter.year == year).with_for_update()
        counter = self.db.scalar(q)
        if counter is None:
            try:
                with self.db.begin_nested():
                    self.db.add(InvoiceNumberCounter(year=year, last_seq=0))
            except IntegrityError:
                pass  # another transaction created it first
            counter = self.db.scalar(q)
        return counter

    def stage(self, row: object) -> None:
        self.db.add(row)
        self.db.flush()

    def save(self) -> None:
        self.db.commit()
