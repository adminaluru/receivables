"""Payments from clients (Phase 3 Step 8).

A payment is money received from one bill-to party: date, amount, currency (the client's, unless
given), method and reference. It is allocated to that client's submitted or accepted invoices in
the same currency, partly or fully; what isn't allocated stays visible as unapplied and can be
allocated later. An invoice can't be allocated more than is left to pay on it.

An invoice is Paid once confirmed payments cover its total, accepted by the client or not (the
timeline says when it never was). Below that it is Partially paid. Removing an allocation or voiding
a payment can take it back to Submitted or Accepted.

Payments are never edited. A mistake is voided with a reason (its allocations stop counting) and
recorded again, the new payment linked to the one it replaces; a single allocation can also be
removed with a reason.

Second-person check (company setting): a new payment, a new allocation, removing an allocation and
voiding a payment all wait until a different admin or owner confirms them; until then nothing
changes on any invoice (services/invoice_balance.py), and payment reminders for those invoices are
paused. The checker can also decline, with a reason. Everything is audited and on the invoices'
timelines."""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import (
    AllocationStatus, AuditAction, Invoice, InvoiceStatus, Party, Payment, PaymentAllocation, PaymentStatus, User,
)
from app.policy.resolve import resolve_policy
from app.repositories.companies import CompanyRepository
from app.repositories.invoices import InvoiceRepository
from app.repositories.payments import PaymentRepository
from app.schemas import AllocationIn, AllocationOut, AllocationsIn, PaymentIn, PaymentOut, PaymentReasonIn
from app.services import audit, invoice_balance
from app.services.invoice_build import event, label, party_or_404
from app.services.invoice_pdf import money
from app.services.policies import company_today

METHODS = {"ach": "ACH", "wire": "wire transfer", "check": "check", "card": "card", "other": "other"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _payment(db: Session, payment_id: int) -> Payment:
    payment = PaymentRepository(db).get(payment_id)
    if payment is None:
        raise NotFound("Payment not found")
    return payment


def _check_on(db: Session, company_id: int) -> bool:
    company = CompanyRepository(db).get(company_id)
    return bool(company and company.second_person_check)


def _cash(cents: int, currency: str) -> str:
    return f"{currency} {money(cents)}"


def _label(payment: Payment, party: Party) -> str:
    return f"Payment #{payment.id} ({party.name})"


def _invoice_name(invoice: Invoice) -> str:
    return f"invoice {invoice.number or '#' + str(invoice.id)}"


# ---------------------------------------------------------------- invoice status
def _settle(db: Session, actor: User, invoice: Invoice) -> None:
    """Paid once confirmed payments cover the total; back to Submitted or Accepted when they no longer do."""
    paid = invoice_balance.paid_cents(db, invoice.id)
    party = party_or_404(db, invoice.party_id)
    if invoice.status in (InvoiceStatus.SUBMITTED, InvoiceStatus.ACCEPTED) and paid >= invoice.total_cents:
        never = invoice.status == InvoiceStatus.SUBMITTED
        invoice.status = InvoiceStatus.PAID
        event(db, invoice, actor, "Paid in full" + (" (the client never formally accepted it)" if never else ""))
        audit.record_policy(db, actor, AuditAction.INVOICE_PAID, label(invoice, party), invoice.id,
                            {"number": invoice.number, "paid_cents": paid, "accepted_first": not never})
    elif invoice.status == InvoiceStatus.PAID and paid < invoice.total_cents:
        subs = InvoiceRepository(db).submissions(invoice.id)
        invoice.status = InvoiceStatus.ACCEPTED if subs and subs[-1].outcome == "accepted" else InvoiceStatus.SUBMITTED
        event(db, invoice, actor, f"No longer paid in full: {_cash(invoice.total_cents - paid, invoice.currency)} to pay")
        audit.record_policy(db, actor, AuditAction.INVOICE_UNPAID, label(invoice, party), invoice.id,
                            {"number": invoice.number, "paid_cents": paid})


# ---------------------------------------------------------------- allocating
def _invoice_for(db: Session, payment: Payment, invoice_id: int) -> Invoice:
    invoice = InvoiceRepository(db).get(invoice_id)
    if invoice is None:
        raise NotFound("Invoice not found")
    if invoice.party_id != payment.party_id:
        raise InvalidInput(f"{_invoice_name(invoice).capitalize()} is another client's")
    if invoice.status == InvoiceStatus.PAID:
        raise Conflict(f"{_invoice_name(invoice).capitalize()} is already paid")
    if invoice.status not in (InvoiceStatus.SUBMITTED, InvoiceStatus.ACCEPTED):
        raise Conflict(f"{_invoice_name(invoice).capitalize()} hasn't been submitted, so it can't take a payment")
    if invoice.currency != payment.currency:
        raise InvalidInput(f"{_invoice_name(invoice).capitalize()} is in {invoice.currency}; this payment is in {payment.currency}")
    return invoice


def _allocate(db: Session, actor: User, payment: Payment, items: list[AllocationIn],
              pending: bool) -> list[tuple[PaymentAllocation, Invoice]]:
    ids = [x.invoice_id for x in items]
    if len(set(ids)) != len(ids):
        raise InvalidInput("List each invoice once")
    used = sum(a.amount_cents for a in payment.allocations if a.status != AllocationStatus.REMOVED)
    if used + sum(x.amount_cents for x in items) > payment.amount_cents:
        raise InvalidInput(f"That is more than the payment: {_cash(payment.amount_cents - used, payment.currency)} "
                           "is left to allocate")
    out = []
    for x in items:
        invoice = _invoice_for(db, payment, x.invoice_id)
        left = invoice_balance.open_cents(db, invoice)
        if x.amount_cents > left:
            raise InvalidInput(f"Only {_cash(left, invoice.currency)} is left to pay on {_invoice_name(invoice)}")
        row = PaymentAllocation(invoice_id=invoice.id, amount_cents=x.amount_cents,
                                status=AllocationStatus.PENDING if pending else AllocationStatus.ACTIVE,
                                created_by_id=actor.id, created_by_email=actor.email)
        row.payment = payment
        PaymentRepository(db).stage(row)
        out.append((row, invoice))
    return out


def _applied(db: Session, actor: User, payment: Payment, rows: list[tuple[PaymentAllocation, Invoice]],
             pending: bool) -> None:
    ref = f", {payment.reference}" if payment.reference else ""
    for a, invoice in rows:
        event(db, invoice, actor, f"Payment #{payment.id} received {payment.received_on} ({METHODS[payment.method]}{ref}): "
              f"{_cash(a.amount_cents, payment.currency)} applied" + (", waiting for a second admin's check" if pending else ""))
        if not pending:
            _settle(db, actor, invoice)


def record(db: Session, actor: User, body: PaymentIn) -> Payment:
    """Record a payment and (optionally) allocate it. With the second-person check on, it waits."""
    party = party_or_404(db, body.party_id)
    today = company_today(db, actor.company_id)
    if body.received_on > today:
        raise InvalidInput("The payment date can't be in the future")
    repo = PaymentRepository(db)
    if body.replaces_payment_id is not None:
        replaced = repo.get(body.replaces_payment_id)
        if replaced is None:
            raise NotFound("Payment not found")
        if replaced.party_id != party.id:
            raise InvalidInput("A payment can only replace one from the same client")
        if replaced.status != PaymentStatus.VOID:
            raise Conflict("Only a void payment can be recorded again: void it first")
    check = _check_on(db, actor.company_id)
    payment = Payment(
        party_id=party.id, received_on=body.received_on, amount_cents=body.amount_cents,
        currency=body.currency or str(resolve_policy(db, party_id=party.id, as_of=body.received_on).get("currency")),
        method=body.method, reference=body.reference.strip(), note=body.note.strip(),
        status=PaymentStatus.AWAITING_CHECK if check else PaymentStatus.CONFIRMED,
        replaces_payment_id=body.replaces_payment_id, recorded_by_id=actor.id, recorded_by_email=actor.email)
    repo.stage(payment)
    rows = _allocate(db, actor, payment, body.allocations, pending=check)
    audit.record_policy(db, actor, AuditAction.PAYMENT_RECORDED, _label(payment, party), payment.id, {
        "amount_cents": payment.amount_cents, "currency": payment.currency, "received_on": payment.received_on,
        "method": payment.method, "reference": payment.reference, "replaces_payment_id": payment.replaces_payment_id,
        "allocations": {_invoice_name(i): a.amount_cents for a, i in rows}, "awaiting_check": check})
    _applied(db, actor, payment, rows, pending=check)
    repo.save()
    return payment


def allocate(db: Session, actor: User, payment_id: int, body: AllocationsIn) -> Payment:
    """Allocate what is left of a payment to more invoices."""
    payment = _payment(db, payment_id)
    if payment.status == PaymentStatus.VOID:
        raise Conflict("This payment is void")
    if payment.void_requested_at is not None:
        raise Conflict("A void of this payment is waiting for its check")
    pending = payment.status == PaymentStatus.AWAITING_CHECK or _check_on(db, actor.company_id)
    rows = _allocate(db, actor, payment, body.allocations, pending)
    party = party_or_404(db, payment.party_id)
    audit.record_policy(db, actor, AuditAction.PAYMENT_ALLOCATED, _label(payment, party), payment.id, {
        "allocations": {_invoice_name(i): a.amount_cents for a, i in rows}, "awaiting_check": pending})
    _applied(db, actor, payment, rows, pending)
    PaymentRepository(db).save()
    return payment


def _remove(db: Session, actor: User, a: PaymentAllocation, reason: str) -> None:
    counted = invoice_balance.counts(a)
    a.status, a.removed_by_email, a.removed_at, a.removal_reason = AllocationStatus.REMOVED, actor.email, _now(), reason
    invoice = InvoiceRepository(db).get(a.invoice_id)
    event(db, invoice, actor, f"{_cash(a.amount_cents, invoice.currency)} of payment #{a.payment_id} removed: {reason}")
    if counted:
        _settle(db, actor, invoice)


def remove_allocation(db: Session, actor: User, payment_id: int, allocation_id: int, body: PaymentReasonIn) -> Payment:
    """Take part of a payment off an invoice (it becomes unapplied). With the check on, removing one
    that counts waits for a second admin."""
    payment = _payment(db, payment_id)
    a = next((x for x in payment.allocations if x.id == allocation_id), None)
    if a is None:
        raise NotFound("Allocation not found")
    if payment.status == PaymentStatus.VOID:
        raise Conflict("This payment is void")
    if a.status == AllocationStatus.REMOVED:
        raise Conflict("This allocation was already removed")
    if a.removal_requested_at is not None:
        raise Conflict("Its removal is already waiting for a check")
    reason = body.reason.strip()
    waits = invoice_balance.counts(a) and _check_on(db, actor.company_id)
    invoice = InvoiceRepository(db).get(a.invoice_id)
    if waits:
        a.removal_requested_by_id, a.removal_requested_by_email = actor.id, actor.email
        a.removal_requested_at, a.removal_reason = _now(), reason
        event(db, invoice, actor, f"Asked to remove {_cash(a.amount_cents, invoice.currency)} of payment #{payment.id} "
              f"({reason}), waiting for a second admin's check")
    else:
        _remove(db, actor, a, reason)
    party = party_or_404(db, payment.party_id)
    audit.record_policy(db, actor, AuditAction.PAYMENT_ALLOCATION_REMOVED, _label(payment, party), payment.id, {
        "invoice": _invoice_name(invoice), "amount_cents": a.amount_cents, "reason": reason, "awaiting_check": waits})
    PaymentRepository(db).save()
    return payment


# ---------------------------------------------------------------- voiding
def _void(db: Session, actor: User, payment: Payment, reason: str) -> None:
    """Void it: nothing of it counts any more; invoices it paid are reopened."""
    was = {a.id for a in payment.allocations if invoice_balance.counts(a)}
    payment.status, payment.voided_by_email, payment.voided_at = PaymentStatus.VOID, actor.email, _now()
    payment.void_reason = reason
    for a in payment.allocations:
        if a.status == AllocationStatus.PENDING:
            a.status, a.removed_by_email, a.removed_at, a.removal_reason = (
                AllocationStatus.REMOVED, actor.email, _now(), "The payment was voided")
            invoice = InvoiceRepository(db).get(a.invoice_id)
            event(db, invoice, actor, f"Payment #{payment.id} voided before its check ({reason}): "
                  f"its {_cash(a.amount_cents, invoice.currency)} was never applied")
    for a in payment.allocations:
        if a.id in was:
            invoice = InvoiceRepository(db).get(a.invoice_id)
            event(db, invoice, actor, f"Payment #{payment.id} voided ({reason}): "
                  f"its {_cash(a.amount_cents, invoice.currency)} no longer counts")
            _settle(db, actor, invoice)


def void(db: Session, actor: User, payment_id: int, body: PaymentReasonIn) -> tuple[Payment, bool]:
    """Void a payment with a reason. One that counts waits for a second admin when the check is on;
    one still awaiting its own check is simply withdrawn. Also says whether the person who recorded
    it should be told: a payment awaiting its check, withdrawn by someone else."""
    payment = _payment(db, payment_id)
    if payment.status == PaymentStatus.VOID:
        raise Conflict("This payment is already void")
    if payment.void_requested_at is not None:
        raise Conflict("A void of this payment is already waiting for its check")
    reason = body.reason.strip()
    tell_recorder = payment.status == PaymentStatus.AWAITING_CHECK and payment.recorded_by_id != actor.id
    waits = payment.status == PaymentStatus.CONFIRMED and _check_on(db, actor.company_id)
    if waits:
        payment.void_requested_by_id, payment.void_requested_by_email = actor.id, actor.email
        payment.void_requested_at, payment.void_reason = _now(), reason
        for a in payment.allocations:
            if invoice_balance.counts(a):
                invoice = InvoiceRepository(db).get(a.invoice_id)
                event(db, invoice, actor, f"Asked to void payment #{payment.id} ({reason}), waiting for a second admin's check")
    else:
        _void(db, actor, payment, reason)
    party = party_or_404(db, payment.party_id)
    audit.record_policy(db, actor, AuditAction.PAYMENT_VOID_REQUESTED if waits else AuditAction.PAYMENT_VOIDED,
                        _label(payment, party), payment.id, {"reason": reason, "amount_cents": payment.amount_cents})
    PaymentRepository(db).save()
    return payment, tell_recorder


# ---------------------------------------------------------------- the second person's check
def _waiting(db: Session, payment: Payment) -> list[tuple[str, int | None]]:
    """(what waits, who asked for it) on this payment."""
    if payment.status == PaymentStatus.VOID:
        return []
    out: list[tuple[str, int | None]] = []
    if payment.status == PaymentStatus.AWAITING_CHECK:
        out.append((f"The payment of {_cash(payment.amount_cents, payment.currency)}, recorded by "
                    f"{payment.recorded_by_email}", payment.recorded_by_id))
    invoices = InvoiceRepository(db)
    for a in payment.allocations:
        name = _invoice_name(invoices.get(a.invoice_id))
        if a.status == AllocationStatus.PENDING:
            out.append((f"{_cash(a.amount_cents, payment.currency)} to {name}, by {a.created_by_email}", a.created_by_id))
        elif a.status == AllocationStatus.ACTIVE and a.removal_requested_at is not None:
            out.append((f"Removing {_cash(a.amount_cents, payment.currency)} from {name} ({a.removal_reason}), "
                        f"by {a.removal_requested_by_email}", a.removal_requested_by_id))
    if payment.void_requested_at is not None:
        out.append((f"Voiding the payment ({payment.void_reason}), by {payment.void_requested_by_email}",
                    payment.void_requested_by_id))
    return out


def _checker(db: Session, actor: User, payment: Payment) -> list[tuple[str, int | None]]:
    items = _waiting(db, payment)
    if not items:
        raise Conflict("Nothing on this payment is waiting for a check")
    if actor.id in {who for _, who in items}:
        raise Conflict("Second-person check: someone other than the admin who asked for this must check it")
    return items


def confirm(db: Session, actor: User, payment_id: int) -> Payment:
    """A different admin or owner confirms everything waiting on the payment; then it counts."""
    payment = _payment(db, payment_id)
    items = _checker(db, actor, payment)
    now = _now()
    touched: dict[int, Invoice] = {}
    if payment.status == PaymentStatus.AWAITING_CHECK:
        payment.status, payment.confirmed_by_email, payment.confirmed_at = PaymentStatus.CONFIRMED, actor.email, now
    for a in payment.allocations:
        invoice = InvoiceRepository(db).get(a.invoice_id)
        if a.status == AllocationStatus.PENDING:
            a.status, a.confirmed_by_email, a.confirmed_at = AllocationStatus.ACTIVE, actor.email, now
            event(db, invoice, actor, f"Checked: {_cash(a.amount_cents, payment.currency)} of payment #{payment.id} now counts")
            touched[invoice.id] = invoice
        elif a.status == AllocationStatus.ACTIVE and a.removal_requested_at is not None:
            _remove(db, actor, a, a.removal_reason)
    for invoice in touched.values():
        _settle(db, actor, invoice)
    party = party_or_404(db, payment.party_id)
    if payment.void_requested_at is not None:
        _void(db, actor, payment, payment.void_reason)
        audit.record_policy(db, actor, AuditAction.PAYMENT_VOIDED, _label(payment, party), payment.id, {
            "reason": payment.void_reason, "amount_cents": payment.amount_cents,
            "requested_by": payment.void_requested_by_email})
    audit.record_policy(db, actor, AuditAction.PAYMENT_CHECKED, _label(payment, party), payment.id,
                        {"confirmed": [text for text, _ in items]})
    PaymentRepository(db).save()
    return payment


def decline(db: Session, actor: User, payment_id: int, body: PaymentReasonIn) -> Payment:
    """The checker refuses what is waiting: a new payment is voided, new allocations removed, and
    removal or void requests withdrawn. Nothing that counted changes."""
    payment = _payment(db, payment_id)
    items = _checker(db, actor, payment)
    reason = f"Declined at the check: {body.reason.strip()}"
    if payment.status == PaymentStatus.AWAITING_CHECK:
        _void(db, actor, payment, reason)
    else:
        for a in payment.allocations:
            invoice = InvoiceRepository(db).get(a.invoice_id)
            if a.status == AllocationStatus.PENDING:
                _remove(db, actor, a, reason)
            elif a.status == AllocationStatus.ACTIVE and a.removal_requested_at is not None:
                a.removal_requested_by_id, a.removal_requested_by_email = None, ""
                a.removal_requested_at, a.removal_reason = None, ""
                event(db, invoice, actor, f"Removal from payment #{payment.id} not done. {reason}")
        if payment.void_requested_at is not None:
            payment.void_requested_by_id, payment.void_requested_by_email = None, ""
            payment.void_requested_at, payment.void_reason = None, ""
    party = party_or_404(db, payment.party_id)
    audit.record_policy(db, actor, AuditAction.PAYMENT_CHECK_DECLINED, _label(payment, party), payment.id,
                        {"declined": [text for text, _ in items], "reason": body.reason.strip()})
    PaymentRepository(db).save()
    return payment


# ---------------------------------------------------------------- reading
def to_out(db: Session, payment: Payment, viewer: User, party: Party | None = None) -> PaymentOut:
    party = party or party_or_404(db, payment.party_id)
    invoices = InvoiceRepository(db)
    allocated = sum(a.amount_cents for a in payment.allocations if a.status != AllocationStatus.REMOVED)
    waiting = _waiting(db, payment)
    return PaymentOut(
        id=payment.id, party_id=party.id, client_name=party.name, received_on=payment.received_on,
        amount_cents=payment.amount_cents, currency=payment.currency, method=payment.method,
        reference=payment.reference, note=payment.note, status=payment.status,
        void_requested=payment.void_requested_at is not None, void_reason=payment.void_reason,
        void_requested_by_email=payment.void_requested_by_email, replaces_payment_id=payment.replaces_payment_id,
        replaced_by_ids=[p.id for p in PaymentRepository(db).replacements(payment.id)],
        recorded_by_email=payment.recorded_by_email, recorded_at=payment.recorded_at,
        confirmed_by_email=payment.confirmed_by_email, confirmed_at=payment.confirmed_at,
        voided_by_email=payment.voided_by_email, voided_at=payment.voided_at, allocated_cents=allocated,
        unapplied_cents=0 if payment.status == PaymentStatus.VOID else payment.amount_cents - allocated,
        allocations=[AllocationOut(
            id=a.id, invoice_id=a.invoice_id, invoice_number=(i.number if (i := invoices.get(a.invoice_id)) else None),
            amount_cents=a.amount_cents, status=a.status, removal_requested=a.removal_requested_at is not None,
            removal_reason=a.removal_reason, created_by_email=a.created_by_email, created_at=a.created_at,
            removed_by_email=a.removed_by_email, removed_at=a.removed_at) for a in payment.allocations],
        waiting_for_check=[text for text, _ in waiting],
        can_check=bool(waiting) and viewer.id not in {who for _, who in waiting})


def list_payments(db: Session, viewer: User) -> list[PaymentOut]:
    parties: dict[int, Party] = {}
    return [to_out(db, p, viewer, parties.setdefault(p.party_id, party_or_404(db, p.party_id)))
            for p in PaymentRepository(db).all()]


def get(db: Session, viewer: User, payment_id: int) -> PaymentOut:
    return to_out(db, _payment(db, payment_id), viewer)
