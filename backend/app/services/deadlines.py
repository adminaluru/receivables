"""What the Deadline guard watches (P6-02, Step 7): billing periods close to or past a client's
submission deadline, approved hours not billed for too long, and POs that end while someone is still
assigned past their end. Read only: nothing here writes.

The rules are in evals/scenarios/deadline-guard/SCENARIOS.md. In short:

    * only ended periods with approved, billable hours count. Held hours (over a PO cap) are not
      billable, so they count for nothing here (the PO watcher's job);
    * submitted = an invoice for the period in Submitted, Accepted or Paid; billed = Ready too;
    * days left = the deadline minus today, both in the CLIENT's time zone (else the company's);
    * submission_due at step N (2 to N days left) and step 1 (1 or 0 days left); submission_overdue
      after the deadline; unbilled_aging at each bucket the period has reached, only for clients with
      NO submission window (for a windowed client the due and overdue flags are the warning; owner
      2026-11-19); po_ending when a PO ends within its lead time and someone is assigned past its end;
    * whether an invoice has expired is the app's own state (services/invoices.expired).

upcoming() lists what to flag today, in urgency order. facts() describes one record whatever its state,
so a flag can be checked again when it is accepted: its stable facts (deadline, period, PO end, PO
number, client, issuer) must not have changed. The counts (days left, days overdue, age) are worked
out from those dates when the flag is viewed (agents/core/placeholders.py, counted facts).
"""
from collections import defaultdict
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.agents.core.placeholders import render
from app.errors import NotFound
from app.models import (Company, Invoice, InvoiceLine, InvoiceLineDay, InvoiceStatus, Party, PoStatus, PurchaseOrder,
                        PurchaseOrderAssignment, PurchaseOrderVersion)
from app.policy.engine import aging_status, submission_deadline
from app.policy.periods import Period
from app.policy.resolve import resolve_policy
from app.repositories.parties import AssignmentRepository
from app.services import invoices
from app.services.billing_hours import approved_pieces
from app.services.invoice_build import billing_period, people, plan
from app.tenancy import company_of

Kind = Literal["submission_due", "submission_overdue", "unbilled_aging", "po_ending"]
# What a late invoice means for the client, with no names ({{late_effect}}; RUBRIC.md v1 clarification).
LATE_EFFECTS = {"void": "the client will not pay an invoice submitted late",
                "none": "the contract sets no penalty for a late invoice"}
DUE, OVERDUE, AGING, PO_ENDING = "submission_due", "submission_overdue", "unbilled_aging", "po_ending"
_URGENCY = {"submission_overdue": 0, "due_1": 1, "due_n": 2, "po_ending": 3, "unbilled_aging": 4}


class DeadlineItemOut(BaseModel):
    """One thing to flag today."""
    kind: Kind
    step: str  # the flag's step key: one flag per record per step
    party_id: int
    po_id: int | None = None
    invoice_id: int | None = None  # the period's open invoice, if there is one
    period_start: date | None = None
    period_end: date | None = None
    days: int  # days left (due), days overdue (overdue), age (ageing), days to the PO end (PO ending)
    bucket: int | None = None  # ageing: the bucket reached
    deadline: date | None = None
    expired: bool = False  # the period's open invoice has expired (the app's own state)


class DeadlineFactsOut(BaseModel):
    """One record's facts, whatever its state: what a flag's placeholders are filled from."""
    party_id: int
    po_id: int | None = None
    client_name: str
    time_zone: str  # "today" for this record's counts
    period: str = ""
    period_start: date | None = None
    period_end: date | None = None
    deadline: date | None = None
    late_effect: str = ""
    submitted: bool = False
    expired: bool = False
    unbilled_minutes: int = 0
    po_number: str = ""
    po_issuer: str = ""
    po_end: date | None = None
    people_past_end: int = 0


def _now() -> datetime:
    return clock.now()


def _company(db: Session) -> Company:
    company = db.get(Company, company_of(db)) if company_of(db) is not None else None  # the session's own
    if company is None:
        raise NotFound("Company not found")
    return company


def _zone(party: Party, company: Company) -> str:
    return party.time_zone or company.time_zone


def _today(zone: str) -> date:
    return _now().astimezone(ZoneInfo(zone)).date()


def period_text(start: date, end: date) -> str:
    """ "Nov 1 – Nov 15, 2026" (the year once when both ends share it)."""
    first, last = render(start.isoformat(), "date"), render(end.isoformat(), "date")
    return f"{first.rsplit(',', 1)[0] if start.year == end.year else first} – {last}"


# ------------------------------------------------------------------ billing periods
class _Period(BaseModel):
    party_id: int
    start: date
    end: date
    billable_minutes: int  # approved, billable, not held: what the period's invoice should bill
    unbilled_minutes: int  # of those, not yet on a Ready, Submitted, Accepted or Paid invoice
    submitted: bool
    open_invoice: int | None
    expired: bool


def _billed_minutes(db: Session, assignment_ids: list[int], first: date, last: date) -> dict[tuple, int]:
    """Minutes on invoices that count as billed (Ready, Submitted, Accepted, Paid), per slot."""
    out: dict[tuple, int] = defaultdict(int)
    if not assignment_ids:
        return out
    rows = db.execute(
        select(InvoiceLineDay.assignment_id, InvoiceLineDay.work_date, InvoiceLineDay.kind, InvoiceLineDay.minutes)
        .join(InvoiceLine, InvoiceLineDay.invoice_line_id == InvoiceLine.id)
        .join(Invoice, InvoiceLine.invoice_id == Invoice.id)
        .where(InvoiceLineDay.assignment_id.in_(assignment_ids), InvoiceLineDay.work_date >= first,
               InvoiceLineDay.work_date <= last, Invoice.status.in_(InvoiceStatus.BILLED)))
    for a, d, kind, minutes in rows:
        out[(a, d, kind)] += minutes
    return out


def _periods(db: Session, party: Party, today: date, company_today: date, only: date | None = None) -> list[_Period]:
    """The party's ended billing periods that have approved, billable hours (`only`: the one that
    starts that day)."""
    by_id = people(db, party.id)
    if not by_id:
        return []
    ids = sorted(by_id)
    first = min(a.start_date for a, _ in by_id.values())
    approved: dict[Period, int] = defaultdict(int)
    unbilled: dict[Period, int] = defaultdict(int)
    billed = _billed_minutes(db, ids, first, today)
    for p in approved_pieces(db, ids, first, today, basis="internal"):
        if p.rate is None:
            continue  # not billable
        period = billing_period(db, party.id, p.work_date)
        if (only is not None and period.start != only) or period.end >= today:
            continue
        approved[period] += p.minutes
        unbilled[period] += max(0, p.minutes - billed.get((p.assignment_id, p.work_date, p.kind), 0))
    found = list(db.scalars(select(Invoice).where(Invoice.company_id == party.company_id, Invoice.party_id == party.id)))
    out = []
    for period in sorted(approved, key=lambda x: x.start):
        held = sum(m for group in plan(db, party.id, period).values() for _, m in group.held)
        mine = [i for i in found if (i.period_start, i.period_end) == (period.start, period.end)]
        open_ = [i for i in mine if i.status in InvoiceStatus.OPEN]
        out.append(_Period(
            party_id=party.id, start=period.start, end=period.end, billable_minutes=max(0, approved[period] - held),
            unbilled_minutes=max(0, unbilled[period] - held),
            submitted=any(i.status in InvoiceStatus.SENT and not i.supplements_invoice_id for i in mine),
            open_invoice=open_[0].id if open_ else None,
            expired=any(invoices.expired(db, i, company_today) for i in open_)))
    return out


def _submission(db: Session, party: Party, period: _Period, today: date) -> tuple[date | None, str]:
    """(the deadline, what a late invoice means) from the client's rules on the period's last day."""
    policy = resolve_policy(db, party_id=party.id, as_of=period.end)
    effect = str(policy.get("missed_window_effect") or "none")
    return submission_deadline(period.end, policy), LATE_EFFECTS.get(effect, LATE_EFFECTS["none"])


def days_left(deadline: date, today: date) -> int:
    """Days left before a deadline (0 = today is the last day; under 0 = it has passed)."""
    return (deadline - today).days


def ages(deadline: date | None) -> bool:
    """Whether a period's unbilled hours get ageing flags: only with no submission window (no deadline)."""
    return deadline is None


def _period_items(db: Session, company: Company, party: Party, company_today: date) -> list[DeadlineItemOut]:
    today = _today(_zone(party, company))
    now_policy = resolve_policy(db, party_id=party.id, as_of=today)
    n = int(now_policy.get("deadline_warning_days") or 7)
    items = []
    for period in _periods(db, party, today, company_today):
        base = {"party_id": party.id, "invoice_id": period.open_invoice, "period_start": period.start,
                "period_end": period.end, "expired": period.expired}
        key = period.start.strftime("%Y%m%d")
        deadline, _ = _submission(db, party, period, today)
        if deadline is not None and not period.submitted and period.billable_minutes > 0:  # a Ready invoice still flags
            left = days_left(deadline, today)
            if left < 0:
                items.append(DeadlineItemOut(kind=OVERDUE, step=f"{key}-overdue", days=-left,
                                             deadline=deadline, **base))
            elif left <= 1:
                items.append(DeadlineItemOut(kind=DUE, step=f"{key}-1", days=left, deadline=deadline,
                                             **base))
            elif left <= n:
                items.append(DeadlineItemOut(kind=DUE, step=f"{key}-{n}", days=left,
                                             deadline=deadline, **base))
        if period.unbilled_minutes > 0 and ages(deadline):
            bucket = aging_status(period.end, today, now_policy)
            if bucket is not None:
                items.append(DeadlineItemOut(kind=AGING, step=f"{key}-aging-{bucket}",
                                             days=(today - period.end).days, bucket=bucket, deadline=deadline, **base))
    return items


# ------------------------------------------------------------------ POs
def _latest(db: Session, po: PurchaseOrder) -> PurchaseOrderVersion:
    return db.scalar(select(PurchaseOrderVersion).where(PurchaseOrderVersion.purchase_order_id == po.id)
                     .order_by(PurchaseOrderVersion.version.desc()))


def _past_end(db: Session, po: PurchaseOrder, end: date) -> int:
    """How many people are assigned under the PO past its end (no end date, or a later one)."""
    linked = db.scalars(select(PurchaseOrderAssignment.assignment_id)
                        .where(PurchaseOrderAssignment.purchase_order_id == po.id)).all()
    by_id = people(db, po.party_id)
    return sum(1 for a_id in set(linked) if a_id in by_id
               and (by_id[a_id][0].end_date is None or by_id[a_id][0].end_date > end))


def _po_items(db: Session, company: Company) -> list[DeadlineItemOut]:
    items = []
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.company_id == company.id,
                                                     PurchaseOrder.status == PoStatus.OPEN)):
        party = db.get(Party, po.party_id)
        today = _today(_zone(party, company))
        end = _latest(db, po).end_date
        left = (end - today).days
        lead = po_lead_days(db, party.id)
        if 0 <= left <= lead and _past_end(db, po, end):
            items.append(DeadlineItemOut(kind=PO_ENDING, step="ending", party_id=party.id, po_id=po.id, days=left))
    return items


def today_for(db: Session, party_id: int) -> date:
    """Today in the party's time zone (else the company's)."""
    return _today(_zone(db.get(Party, party_id), _company(db)))


def po_lead_days(db: Session, party_id: int) -> int:
    """How many days before a PO's end it is flagged (po_end_warning_days, the client's or the company's)."""
    return int(resolve_policy(db, party_id=party_id, as_of=today_for(db, party_id)).get("po_end_warning_days") or 14)


# ------------------------------------------------------------------ the two reads
def _urgency(i: DeadlineItemOut) -> tuple:
    group = i.kind if i.kind != "submission_due" else ("due_1" if i.step.split("-", 1)[1] == "1" else "due_n")
    most_first = -i.days if i.kind in ("submission_overdue", "unbilled_aging") else i.days
    return _URGENCY[group], most_first, i.party_id, i.period_start or date.min, i.po_id or 0


def upcoming(db: Session) -> list[DeadlineItemOut]:
    """Everything to flag today, most urgent first: overdue, 1 day left, N days left, PO ending,
    then unbilled ageing (oldest first)."""
    company = _company(db)
    company_today = _today(company.time_zone)
    items = []
    for party_id in sorted({a.party_id for a, _, p in AssignmentRepository(db).list_with_names()
                            if p.company_id == company.id}):
        items += _period_items(db, company, db.get(Party, party_id), company_today)
    items += _po_items(db, company)
    return sorted(items, key=_urgency)


def facts(db: Session, *, party_id: int | None = None, period_start: date | None = None,
          po_id: int | None = None) -> DeadlineFactsOut:
    """One record's facts: a client's billing period (party_id + period_start), or a PO (po_id)."""
    company = _company(db)
    if po_id is not None:
        po = db.get(PurchaseOrder, po_id)
        if po is None or po.company_id != company.id:
            raise NotFound("PO not found")
        party = db.get(Party, po.party_id)
        issuer = db.get(Party, party.parent_party_id) if party.parent_party_id else party
        end = _latest(db, po).end_date
        return DeadlineFactsOut(party_id=party.id, po_id=po.id, client_name=party.name, time_zone=_zone(party, company),
                                po_number=po.number, po_issuer=issuer.name, po_end=end,
                                people_past_end=_past_end(db, po, end))
    party = db.get(Party, party_id) if party_id is not None else None
    if party is None or party.company_id != company.id or period_start is None:
        raise NotFound("Billing period not found")
    zone = _zone(party, company)
    today = _today(zone)
    found = _periods(db, party, today, _today(company.time_zone), only=period_start)
    period = billing_period(db, party.id, period_start)
    if period.start != period_start:
        raise NotFound("Billing period not found")
    record = found[0] if found else None
    deadline, late = _submission(db, party, _Period(party_id=party.id, start=period.start, end=period.end,
                                                    billable_minutes=0, unbilled_minutes=0, submitted=False,
                                                    open_invoice=None,
                                                    expired=False), today)
    return DeadlineFactsOut(
        party_id=party.id, client_name=party.name, time_zone=zone, period=period_text(period.start, period.end),
        period_start=period.start, period_end=period.end, deadline=deadline, late_effect=late,
        submitted=bool(record and record.submitted), expired=bool(record and record.expired),
        unbilled_minutes=record.unbilled_minutes if record else 0)
