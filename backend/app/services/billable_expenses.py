"""Expenses reimbursable or billable to a client (Phase 3 Step 6).

* Every receipt is reimbursable (paid back to the employee). A billable one is ALSO billed to the
  client of one of the employee's assignments (receipts.bill_assignment_id).
* The employee tags it when confirming; the review screen pre-fills the tag from the client's
  policy (options()). An admin may change the tag of a submitted receipt, with a reason; audited.
  Once the expense is on an invoice that isn't void, its tag is locked.
* The client's policy, as of the receipt's date, decides the billable part: everything
  (expenses_billable "yes"), the items in billable_expense_categories ("some"), or nothing ("no",
  refused). The markup (expense_markup_pct) is added on top. Allocated item amounts are used, so
  tax and tip are shared in. One currency per invoice: the receipt's must be the client's.
* Expenses never count toward PO caps (caps are labour only).
* receipt_required_above stays inactive: every expense is a receipt today (manual entry is Deferred).
"""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import Assignment, AuditAction, ExpenseKind, Party, Receipt, User
from app.policy.engine import billable_expense_cents, expense_markup_cents
from app.policy.periods import period_containing
from app.policy.resolve import ResolvedPolicy, resolve_policy
from app.repositories.invoices import InvoiceRepository
from app.repositories.parties import AssignmentRepository
from app.repositories.receipts import ReceiptRepository
from app.repositories.users import UserRepository
from app.schemas import BillableExpenseOut, ExpenseBillingOption, ExpenseTagIn, ReceiptBillingOut
from app.services import audit
from app.services.timesheets import active_on


@dataclass(frozen=True)
class Billing:
    cost_cents: int
    markup_pct: str
    markup_cents: int

    @property
    def billed_cents(self) -> int:
        return self.cost_cents + self.markup_cents


def _policy(db: Session, assignment_id: int, day: date) -> ResolvedPolicy:
    return resolve_policy(db, assignment_id=assignment_id, as_of=day)


def billing(items: Iterable[tuple[str, int]], policy: ResolvedPolicy) -> Billing:
    cost = billable_expense_cents(items, policy)
    return Billing(cost, str(policy.get("expense_markup_pct")), expense_markup_cents(cost, policy))


def _active(db: Session, user_id: int, day: date) -> list[tuple[Assignment, Party]]:
    return [(a, p) for a, p in AssignmentRepository(db).list_for_users([user_id]) if active_on(a, day)]


def _option(db: Session, a: Assignment, p: Party, day: date) -> ExpenseBillingOption:
    policy = _policy(db, a.id, day)
    return ExpenseBillingOption(assignment_id=a.id, client_name=p.name, project_name=a.project_name,
                                expenses_billable=str(policy.get("expenses_billable")),
                                billable_categories=list(policy.get("billable_expense_categories") or []))


def options(db: Session, user_id: int, day: date) -> list[ExpenseBillingOption]:
    """The user's assignments active on `day`, each with its client's expense rules."""
    return [_option(db, a, p, day) for a, p in _active(db, user_id, day)]


def check(db: Session, user_id: int, day: date, items: list[tuple[str, int]], currency: str,
          assignment_id: int | None) -> None:
    """Refuse a billable tag the rules don't allow. None (reimbursable) is always allowed."""
    if assignment_id is None:
        return
    found = next(((a, p) for a, p in AssignmentRepository(db).list_for_users([user_id]) if a.id == assignment_id), None)
    if found is None:
        raise InvalidInput("Pick one of this person's assignments")
    a, p = found
    if not active_on(a, day):
        raise InvalidInput(f"The assignment with {p.name} isn't active on {day}")
    policy = _policy(db, a.id, day)
    if policy.get("expenses_billable") == "no":
        raise InvalidInput(f"{p.name} doesn't pay for expenses. Keep it reimbursable")
    if billable_expense_cents(items, policy) == 0:
        raise InvalidInput(f"None of this receipt's categories are billable to {p.name}. Keep it reimbursable")
    if currency != policy.get("currency"):
        raise InvalidInput(f"{p.name} is billed in {policy.get('currency')}; this receipt is in {currency}")


def _submitted(db: Session, user_id: int, receipt_id: int) -> Receipt:
    receipt = ReceiptRepository(db).get_submitted_for_user(receipt_id, user_id)
    if receipt is None:
        raise NotFound("Receipt not found")
    return receipt


def _items(receipt: Receipt) -> list[tuple[str, int]]:
    return [(li.category, li.allocated_cents) for li in receipt.line_items]


def _client_name(db: Session, receipt: Receipt) -> str:
    if receipt.bill_assignment_id is None:
        return ""
    found = [p.name for a, p in AssignmentRepository(db).list_for_users([receipt.user_id])
             if a.id == receipt.bill_assignment_id]
    return found[0] if found else "Assignment"


def _label(client_name: str) -> str:
    return f"Billable to {client_name}" if client_name else "Reimbursable"


def receipt_billing(db: Session, user_id: int, receipt_id: int) -> ReceiptBillingOut:
    """A submitted receipt's billing, for the admin."""
    receipt = _submitted(db, user_id, receipt_id)
    day = receipt.receipt_date
    opts = options(db, user_id, day) if day else []
    result = Billing(0, "0", 0)
    if receipt.bill_assignment_id is not None and day is not None:
        result = billing(_items(receipt), _policy(db, receipt.bill_assignment_id, day))
    return ReceiptBillingOut(expense_kind=receipt.expense_kind, bill_assignment_id=receipt.bill_assignment_id,
                             client_name=_client_name(db, receipt), cost_cents=result.cost_cents,
                             markup_pct=result.markup_pct, markup_cents=result.markup_cents,
                             billed_cents=result.billed_cents, currency=receipt.currency, options=opts)


def change_tag(db: Session, admin: User, user_id: int, receipt_id: int, body: ExpenseTagIn) -> ReceiptBillingOut:
    """An admin sets a submitted receipt reimbursable or billable, with a reason. Audited; sending
    the current tag changes nothing and records nothing."""
    receipt = _submitted(db, user_id, receipt_id)
    if receipt.id in InvoiceRepository(db).billed_receipt_ids():
        raise Conflict("This expense is on an invoice: void or rebuild the invoice to change it")
    employee = UserRepository(db).get(user_id)
    if employee is None or receipt.receipt_date is None:
        raise NotFound("Receipt not found")
    if body.bill_assignment_id != receipt.bill_assignment_id:
        check(db, user_id, receipt.receipt_date, _items(receipt), receipt.currency, body.bill_assignment_id)
        before = _label(_client_name(db, receipt))
        receipt.bill_assignment_id = body.bill_assignment_id
        receipt.expense_kind = ExpenseKind.REIMBURSABLE if body.bill_assignment_id is None else ExpenseKind.BILLABLE
        audit.record(db, admin, AuditAction.EXPENSE_TAG_CHANGED, employee, {
            "receipt_id": receipt.id, "merchant": receipt.merchant, "receipt_date": receipt.receipt_date.isoformat(),
            "tag": {"from": before, "to": _label(_client_name(db, receipt))}, "reason": body.reason.strip(),
        })
        ReceiptRepository(db).save(receipt)
    return receipt_billing(db, user_id, receipt_id)


def unbilled(db: Session, party_id: int | None = None,
             except_invoice_ids: tuple[int, ...] = ()) -> list[BillableExpenseOut]:
    """Submitted billable expenses not on an invoice that isn't void (other than
    `except_invoice_ids`, being rebuilt), each in its client's billing period as of the receipt's
    date. Oldest first; invoices build their expense lines from these."""
    rows = {a.id: (a, u, p) for a, u, p in AssignmentRepository(db).list_with_names()
            if party_id is None or p.id == party_id}
    billed = InvoiceRepository(db).billed_receipt_ids(except_invoice_ids)
    out = []
    for r in ReceiptRepository(db).list_billable_submitted(list(rows)):
        if r.id in billed:
            continue
        a, u, p = rows[r.bill_assignment_id]
        policy = _policy(db, a.id, r.receipt_date)
        period = period_containing(r.receipt_date, str(policy.get("invoice_frequency")), policy.get("period_anchor_date"))
        b = billing(_items(r), policy)
        out.append(BillableExpenseOut(
            receipt_id=r.id, user_id=u.id, user_name=u.full_name or u.email, merchant=r.merchant,
            receipt_date=r.receipt_date, assignment_id=a.id, party_id=p.id, client_name=p.name,
            period_start=period.start, period_end=period.end, cost_cents=b.cost_cents, markup_pct=b.markup_pct,
            markup_cents=b.markup_cents, billed_cents=b.billed_cents, currency=r.currency))
    return out
