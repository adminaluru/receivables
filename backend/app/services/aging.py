"""Receivables and unbilled aging (Phase 3 Step 8), per client and currency, as of today in the
company's time zone.

Receivables: what is left to pay on submitted and accepted invoices (confirmed payments only), by
days past the due date: not yet due, 1–30, 31–60, 61–90, over 90. Invoices still waiting for the
client's receipt date ("from receipt" terms) have no due date yet and are shown on their own.

Unbilled: work that isn't on an invoice sent to the client yet (drafts and Ready invoices still
count as unbilled), by days since its billing period ended, in the company's
unbilled_aging_alert_days buckets (e.g. under 30, 30–59, 60–89, 90+). Hours are those approved
internally, whether or not the client has confirmed them, at the bill rate of the day (hours with no
bill rate count in the hours only); billable expenses are added with their markup. Hours above a PO
cap are part of it and also shown on their own (held)."""
from collections import defaultdict
from datetime import date

from sqlalchemy.orm import Session

from app.models import InvoiceStatus, User
from app.policy.engine import line_amount
from app.policy.periods import Period
from app.policy.resolve import resolve_policy
from app.repositories.invoices import InvoiceRepository
from app.repositories.parties import PartyRepository
from app.repositories.payments import PaymentRepository
from app.schemas import AgingOut, AgingRowOut
from app.services import billable_expenses
from app.services.billing_hours import approved_pieces
from app.services.invoice_build import billing_period, party_or_404, people, plan
from app.services.policies import company_today

RECEIVABLE_LABELS = ["No due date yet", "Not yet due", "1–30 days", "31–60 days", "61–90 days", "Over 90 days"]


def _receivable_bucket(due: date | None, today: date) -> int:
    if due is None:
        return 0
    late = (today - due).days
    if late <= 0:
        return 1
    return 2 if late <= 30 else 3 if late <= 60 else 4 if late <= 90 else 5


def _totals(rows: list[AgingRowOut], width: int) -> list[AgingRowOut]:
    by: dict[str, AgingRowOut] = {}
    for r in rows:
        t = by.setdefault(r.currency, AgingRowOut(party_id=None, client_name="All clients", currency=r.currency,
                                                  cents=[0] * width, total_cents=0))
        t.cents = [a + b for a, b in zip(t.cents, r.cents)]
        t.total_cents += r.total_cents
        t.minutes += r.minutes
        t.held_cents += r.held_cents
    return [by[c] for c in sorted(by)]


def receivables(db: Session, actor: User) -> AgingOut:
    today = company_today(db, actor.company_id)
    paid = PaymentRepository(db).paid_by_invoice()
    cells: dict[tuple[int, str], list[int]] = defaultdict(lambda: [0] * len(RECEIVABLE_LABELS))
    for invoice in InvoiceRepository(db).all():
        if invoice.status not in (InvoiceStatus.SUBMITTED, InvoiceStatus.ACCEPTED):
            continue
        balance = invoice.total_cents - paid.get(invoice.id, 0)
        if balance > 0:
            cells[(invoice.party_id, invoice.currency)][_receivable_bucket(invoice.due_date, today)] += balance
    rows = [AgingRowOut(party_id=party_id, client_name=party_or_404(db, party_id).name, currency=currency,
                        cents=cents, total_cents=sum(cents)) for (party_id, currency), cents in cells.items()]
    rows.sort(key=lambda r: (r.client_name, r.currency))
    return AgingOut(as_of=today, labels=RECEIVABLE_LABELS, rows=rows, totals=_totals(rows, len(RECEIVABLE_LABELS)))


def unbilled_labels(thresholds: list[int]) -> list[str]:
    t = sorted(set(thresholds))
    if not t:
        return ["Not billed"]
    return [f"Under {t[0]} days", *(f"{a}–{b - 1} days" for a, b in zip(t, t[1:])), f"{t[-1]}+ days"]


def unbilled(db: Session, actor: User) -> AgingOut:
    today = company_today(db, actor.company_id)
    thresholds = sorted(set(resolve_policy(db, as_of=today).get("unbilled_aging_alert_days") or []))
    labels = unbilled_labels(thresholds)

    def bucket(period_end: date) -> int:
        age = max(0, (today - period_end).days)
        return sum(1 for t in thresholds if age >= t)

    repo = InvoiceRepository(db)
    open_ids = tuple(i.id for i in repo.all() if i.status in InvoiceStatus.OPEN)
    rows: list[AgingRowOut] = []
    for party in PartyRepository(db).list():
        by_id = people(db, party.id)
        if not by_id:
            continue
        first = min(a.start_date for a, _ in by_id.values())
        if first > today:
            continue
        cents, minutes, held = [0] * len(labels), 0, 0
        periods: set[Period] = set()
        sent = repo.billed_minutes(sorted(by_id), first, today, sent_only=True)
        for p in approved_pieces(db, sorted(by_id), first, today, basis="internal"):
            left = p.minutes - sent.get((p.assignment_id, p.work_date, p.kind), 0)
            if left <= 0:
                continue
            period = billing_period(db, party.id, p.work_date)
            periods.add(period)
            minutes += left
            if p.rate is not None:
                cents[bucket(period.end)] += line_amount(left, p.rate)
        for x in billable_expenses.unbilled(db, party.id, open_ids):
            cents[bucket(x.period_end)] += x.billed_cents
        for period in periods:
            held += sum(line_amount(m, piece.rate) for group in plan(db, party.id, period, open_ids).values()
                        for piece, m in group.held if piece.rate is not None)
        if minutes or any(cents):
            rows.append(AgingRowOut(
                party_id=party.id, client_name=party.name,
                currency=str(resolve_policy(db, party_id=party.id, as_of=today).get("currency")),
                cents=cents, total_cents=sum(cents), minutes=minutes, held_cents=held))
    rows.sort(key=lambda r: r.client_name)
    return AgingOut(as_of=today, labels=labels, rows=rows, totals=_totals(rows, len(labels)))
