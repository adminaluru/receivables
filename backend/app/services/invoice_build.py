"""Building invoices from confirmed hours and billable expenses (Phase 3 Step 7).

An admin builds one bill-to party's invoices for one billing period (the party's invoice_frequency)
once the period has ended. They are grouped:
  * one invoice per PO: the hours of the days the PO covers (an assignment is on at most one PO on
    any day) and the expenses of those days;
  * one invoice for everything with no PO, one line per consultant and kind.
Only confirmed hours count (client-confirmed where require_client_approval, otherwise internally
approved: services/billing_hours.py). Hours above a PO cap are held (shown, never billed) until the
PO is amended; then the next build bills them. Each hour is billed once: what is already on an
invoice that isn't void (drafts included) is skipped.

The period must be complete: every hour approved and, where required, client-confirmed. Billing a
period that isn't is an explicit admin action with a reason, audited ("partial").
Building again rebuilds the group's open invoice (draft or ready) from scratch; if the group's
invoice was already submitted, what is left goes on a supplementary invoice linked to it.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import (
    Assignment, AuditAction, Invoice, InvoiceEvent, InvoiceLine, InvoiceLineDay, InvoiceLineKind, InvoiceStatus,
    Party, PurchaseOrder, PurchaseOrderVersion, User,
)
from app.policy.engine import can_raise_invoice, earliest_invoice_date, line_amount
from app.policy.periods import Period, period_containing
from app.policy.resolve import resolve_policy
from app.repositories.invoices import InvoiceRepository, Slot
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.purchase_orders import PurchaseOrderRepository
from app.repositories.timesheets import TimesheetRepository
from app.schemas import BillableExpenseOut, PeriodToBuildOut
from app.services import audit, billable_expenses
from app.services.billing_hours import KIND_ORDER, Piece, approved_pieces
from app.services.po_usage import consume
from app.services.policies import company_today

KIND_LABELS = {"regular": "Regular hours", "overtime": "Overtime", "holiday": "Holiday hours",
               "time_off": "Time-off hours", "expense": "Expense"}


@dataclass
class Plan:
    """What one group (a PO, or None) would bill now."""
    billable: list[tuple[Piece, int]] = field(default_factory=list)  # piece, its unbilled minutes inside the cap
    held: list[tuple[Piece, int]] = field(default_factory=list)      # piece, its minutes above the cap
    expenses: list[BillableExpenseOut] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.billable or self.expenses)


Cover = dict[int, list[tuple[PurchaseOrder, PurchaseOrderVersion]]]


def party_or_404(db: Session, party_id: int) -> Party:
    party = PartyRepository(db).get(party_id)
    if party is None:
        raise NotFound("Client not found")
    return party


def people(db: Session, party_id: int) -> dict[int, tuple[Assignment, User]]:
    """{assignment id: (assignment, consultant)} of the party's assignments."""
    return {a.id: (a, u) for a, u, p in AssignmentRepository(db).list_with_names() if p.id == party_id}


def _cover(db: Session, assignment_ids: list[int]) -> Cover:
    """{assignment id: [(PO, its latest version)]}."""
    repo = PurchaseOrderRepository(db)
    links = repo.pos_of_assignments(assignment_ids)
    po_ids = sorted({p for ids in links.values() for p in ids})
    versions = repo.versions(po_ids)
    pos = {i: repo.get(i) for i in po_ids}
    return {a: [(pos[i], versions[i][-1]) for i in ids] for a, ids in links.items()}


def po_on(cover: Cover, assignment_id: int, day: date) -> tuple[PurchaseOrder, PurchaseOrderVersion] | None:
    return next(((po, v) for po, v in cover.get(assignment_id, []) if v.start_date <= day <= v.end_date), None)


def _fits(db: Session, cover: Cover) -> dict[Slot, int]:
    """Minutes of each piece inside its PO's cap (the cap is shared, used up in date order)."""
    repo = PurchaseOrderRepository(db)
    pos = {po.id: (po, v) for links in cover.values() for po, v in links}
    linked = repo.assignment_ids(list(pos))
    out: dict[Slot, int] = {}
    for po_id, (_, v) in pos.items():
        usage = consume(approved_pieces(db, linked[po_id], v.start_date, v.end_date), v.cap_minutes, v.cap_cents)
        out |= {(p.assignment_id, p.work_date, p.kind): fit for p, fit in usage.fitted}
    return out


def plan(db: Session, party_id: int, period: Period, except_invoice_ids: tuple[int, ...] = ()) -> dict[int | None, Plan]:
    """{PO id or None: what it would bill for the period}, leaving out what is on invoices that
    aren't void, except `except_invoice_ids` (the open invoices being rebuilt)."""
    assignment_ids = sorted(people(db, party_id))
    pieces = approved_pieces(db, assignment_ids, period.start, period.end)
    billed = InvoiceRepository(db).billed_minutes(assignment_ids, period.start, period.end, except_invoice_ids)
    cover = _cover(db, assignment_ids)
    fits = _fits(db, cover)
    groups: dict[int | None, Plan] = defaultdict(Plan)
    for p in pieces:
        slot = (p.assignment_id, p.work_date, p.kind)
        hit = po_on(cover, p.assignment_id, p.work_date)
        group = groups[hit[0].id if hit else None]
        fit = fits.get(slot, p.minutes) if hit else p.minutes
        if (new := fit - billed.get(slot, 0)) > 0:
            group.billable.append((p, new))
        if p.minutes > fit:
            group.held.append((p, p.minutes - fit))
    for x in billable_expenses.unbilled(db, party_id, except_invoice_ids):
        if (x.period_start, x.period_end) == (period.start, period.end):
            hit = po_on(cover, x.assignment_id, x.receipt_date)
            groups[hit[0].id if hit else None].expenses.append(x)
    return dict(groups)


def missing(db: Session, party_id: int, period: Period) -> list[str]:
    """Why the period isn't complete yet: hours not approved, or not confirmed by the client."""
    assignment_ids = sorted(people(db, party_id))
    unapproved = TimesheetRepository(db).unapproved_days(assignment_ids, period.start, period.end)
    internal = {(p.assignment_id, p.work_date)
                for p in approved_pieces(db, assignment_ids, period.start, period.end, basis="internal")}
    confirmed = {(p.assignment_id, p.work_date) for p in approved_pieces(db, assignment_ids, period.start, period.end)}
    out = []
    if unapproved:
        out.append(f"{_days(len(unapproved))} with hours not approved yet")
    if waiting := internal - confirmed:
        out.append(f"{_days(len(waiting))} waiting for the client's approval")
    return out


def _days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


def _hours_lines(people_by_id: dict[int, tuple[Assignment, User]], parts: list[tuple[Piece, int]],
                 held: bool) -> list[InvoiceLine]:
    """One line per consultant, kind and rate; billed lines carry their days."""
    grouped: dict[tuple[int, str, Decimal | None], list[tuple[Piece, int]]] = defaultdict(list)
    for p, minutes in parts:
        grouped[(p.assignment_id, p.kind, p.rate)].append((p, minutes))

    def order(key: tuple[int, str, Decimal | None]) -> tuple:
        assignment_id, kind, rate = key
        return (_name(people_by_id, assignment_id), assignment_id, KIND_ORDER.index(kind), rate is None, rate or 0)

    lines = []
    for key in sorted(grouped, key=order):
        assignment_id, kind, rate = key
        minutes = sum(m for _, m in grouped[key])
        label = KIND_LABELS[kind] + (" — held: above PO cap (awaiting amendment)" if held else "")
        line = InvoiceLine(kind=kind, assignment_id=assignment_id, minutes=minutes, rate_cents=rate, held=held,
                           description=f"{_name(people_by_id, assignment_id)} · {label}",
                           amount_cents=line_amount(minutes, rate) if rate is not None else 0)
        if not held:
            line.days = [InvoiceLineDay(assignment_id=assignment_id, work_date=p.work_date, kind=kind, minutes=m)
                         for p, m in grouped[key]]
        lines.append(line)
    return lines


def _name(people_by_id: dict[int, tuple[Assignment, User]], assignment_id: int) -> str:
    _, u = people_by_id[assignment_id]
    return u.full_name or u.email


def consultant_names(db: Session, party_id: int) -> dict[int, str]:
    """{assignment id: the consultant's name} of the party's assignments."""
    by_id = people(db, party_id)
    return {a: _name(by_id, a) for a in by_id}


def _expense_lines(people_by_id: dict[int, tuple[Assignment, User]], expenses: list[BillableExpenseOut]) -> list[InvoiceLine]:
    return [InvoiceLine(kind=InvoiceLineKind.EXPENSE, assignment_id=x.assignment_id, minutes=0, rate_cents=None,
                        amount_cents=x.billed_cents, held=False, receipt_id=x.receipt_id, cost_cents=x.cost_cents,
                        markup_pct=x.markup_pct,
                        description=f"{_name(people_by_id, x.assignment_id)} · Expense: {x.merchant or 'receipt'} "
                                    f"({x.receipt_date.isoformat()})")
            for x in sorted(expenses, key=lambda x: (x.receipt_date, x.receipt_id))]


def billing_period(db: Session, party_id: int, day: date) -> Period:
    policy = resolve_policy(db, party_id=party_id, as_of=day)
    return period_containing(day, str(policy.get("invoice_frequency")), policy.get("period_anchor_date"))


def label(invoice: Invoice, party: Party) -> str:
    return f"Invoice {invoice.number or '#' + str(invoice.id)} ({party.name})"


def event(db: Session, invoice: Invoice, actor: User | str, text: str) -> None:
    InvoiceRepository(db).stage(InvoiceEvent(invoice_id=invoice.id, text=text,
                                             actor_email=actor.email if isinstance(actor, User) else actor))


def build(db: Session, actor: User, party_id: int, period_start: date, partial: bool = False,
          reason: str = "") -> list[Invoice]:
    """Build (or rebuild) the party's invoices for the period starting `period_start`."""
    party = party_or_404(db, party_id)
    period = billing_period(db, party_id, period_start)
    if period.start != period_start:
        raise InvalidInput(f"{period_start} isn't the first day of a billing period: the period is "
                           f"{period.start} to {period.end}")
    if not can_raise_invoice(period.end, company_today(db, actor.company_id)):
        raise Conflict(f"The period ends on {period.end}: its invoices can be built from "
                       f"{earliest_invoice_date(period.end)}")
    gaps = missing(db, party_id, period)
    if gaps and not partial:
        raise Conflict("Not every day of the period is confirmed: " + "; ".join(gaps) +
                       ". To bill what is confirmed now, build a partial invoice and give the reason")
    if gaps and len(reason.strip()) < 3:
        raise InvalidInput("Give the reason for invoicing before every day is confirmed")

    repo = InvoiceRepository(db)
    open_invoices = [i for po_id in _group_keys(db, party_id, period)
                     for i in repo.of_group(party_id, po_id, period.start, period.end) if i.status in InvoiceStatus.OPEN]
    plans = plan(db, party_id, period, tuple(i.id for i in open_invoices))
    people_by_id = people(db, party_id)
    currency = str(resolve_policy(db, party_id=party_id, as_of=period.end).get("currency"))
    built: list[Invoice] = []
    for po_id, p in plans.items():
        if not p:
            continue
        group = repo.of_group(party_id, po_id, period.start, period.end)
        invoice = next((i for i in group if i.status in InvoiceStatus.OPEN), None)
        if invoice is None:
            invoice = Invoice(party_id=party_id, purchase_order_id=po_id, period_start=period.start,
                              period_end=period.end, status=InvoiceStatus.DRAFT, currency=currency,
                              supplements_invoice_id=group[0].id if group else None)
            repo.stage(invoice)
            what = "Supplementary invoice built" if group else "Built"
        else:
            invoice.lines.clear()
            db.flush()
            what = "Rebuilt"
        invoice.lines = _hours_lines(people_by_id, p.billable, held=False) + _expense_lines(people_by_id, p.expenses) \
            + _hours_lines(people_by_id, p.held, held=True)
        for position, line in enumerate(invoice.lines):
            line.position = position
        invoice.status, invoice.currency = InvoiceStatus.DRAFT, currency
        invoice.total_cents = sum(line.amount_cents for line in invoice.lines if not line.held)
        invoice.partial, invoice.partial_reason = bool(gaps), reason.strip() if gaps else ""
        invoice.prepared_by_id, invoice.prepared_by_email = actor.id, actor.email
        repo.stage(invoice)
        note = f" (partial: {invoice.partial_reason})" if invoice.partial else ""
        event(db, invoice, actor, f"{what}: {len(invoice.lines)} lines{note}")
        audit.record_policy(db, actor, AuditAction.INVOICE_BUILT, label(invoice, party), invoice.id, {
            "period": f"{period.start} to {period.end}", "total_cents": invoice.total_cents, "lines": len(invoice.lines),
            **({"partial": invoice.partial_reason} if invoice.partial else {})})
        built.append(invoice)
    voided = [i for i in open_invoices if i not in built]
    if voided:
        from app.services.invoices import record_expiry  # invoices imports this module
        for invoice in voided:  # an expiry is kept, even once voided
            record_expiry(db, invoice, company_today(db, actor.company_id))
    for invoice in voided:  # nothing of its group is left to bill
            invoice.status = InvoiceStatus.VOID
            event(db, invoice, actor, "Voided: nothing of its group is left to bill")
            audit.record_policy(db, actor, AuditAction.INVOICE_VOIDED, label(invoice, party), invoice.id,
                                {"reason": "nothing left to bill"})
    if not built and not voided:
        db.rollback()
        raise Conflict("Nothing in this period is left to bill")
    repo.save()
    return built


def _group_keys(db: Session, party_id: int, period: Period) -> list[int | None]:
    """None (no PO) and every PO of the party's assignments."""
    links = PurchaseOrderRepository(db).pos_of_assignments(sorted(people(db, party_id)))
    return [None, *sorted({p for ids in links.values() for p in ids})]


def to_build(db: Session, actor: User) -> list[PeriodToBuildOut]:
    """Ended periods with approved hours or expenses not billed yet, per client: what can be billed
    now, and whether every day is confirmed (ready to build) or not (with what's missing). Periods
    with only held hours left aren't listed. Oldest first."""
    today = company_today(db, actor.company_id)
    out: list[PeriodToBuildOut] = []
    for party in PartyRepository(db).list():
        by_id = people(db, party.id)
        if not by_id:
            continue
        first, last = min(a.start_date for a, _ in by_id.values()), today - timedelta(days=1)
        if first > last:
            continue
        periods: set[Period] = set()
        whose: dict[Period, set[int]] = defaultdict(set)  # assignment ids with something unbilled
        billed = InvoiceRepository(db).billed_minutes(sorted(by_id), first, last)
        for p in approved_pieces(db, sorted(by_id), first, last, basis="internal"):
            if p.minutes > billed.get((p.assignment_id, p.work_date, p.kind), 0):
                period = billing_period(db, party.id, p.work_date)
                periods.add(period)
                whose[period].add(p.assignment_id)
        for x in billable_expenses.unbilled(db, party.id):
            periods.add(Period(x.period_start, x.period_end))
            whose[Period(x.period_start, x.period_end)].add(x.assignment_id)
        for period in sorted(periods, key=lambda x: x.start):
            if not can_raise_invoice(period.end, today):
                continue
            plans = [p for p in plan(db, party.id, period).values() if p]
            gaps = missing(db, party.id, period)
            if not plans and not gaps:
                continue  # only held hours left
            out.append(PeriodToBuildOut(
                party_id=party.id, client_name=party.name, period_start=period.start, period_end=period.end,
                minutes=sum(m for p in plans for _, m in p.billable),
                people=sorted({_name(by_id, a) for a in whose[period] if a in by_id}),
                amount_cents=sum(line_amount(m, x.rate) for p in plans for x, m in p.billable if x.rate is not None),
                expense_cents=sum(x.billed_cents for p in plans for x in p.expenses),
                complete=not gaps, missing=gaps))
    return sorted(out, key=lambda r: (r.period_end, r.client_name))
