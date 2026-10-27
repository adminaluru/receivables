"""Advances: money an employee takes from the company ahead of time (salary, travel,
accommodation, expenses, ...).

    requested ──approve──▶ approved ──mark paid──▶ paid ──repayments cover it──▶ settled
        │                     │
        └──reject──▶ rejected ◀┘  (an approved advance can still be rejected before it is paid)

The employee requests (and may cancel while still requested). Admins approve, reject, mark paid and
record repayments; an admin can also record an advance that was already given. The balance is the
amount minus repayments, counted only once the advance is paid; at zero it becomes settled."""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import Advance, AdvanceRepayment, AdvanceStatus, User
from app.repositories.advances import AdvanceRepository
from app.schemas import (
    AdvanceOut, AdvancePaidIn, AdvanceRecordIn, AdvanceRequestIn, AdvanceSummary, RepaymentIn, RepaymentOut,
)
from app.services.users import get_managed_user

_OPEN = (AdvanceStatus.REQUESTED, AdvanceStatus.APPROVED)


def to_out(a: Advance, user: User) -> AdvanceOut:
    return AdvanceOut(
        id=a.id, user_id=user.id, user_email=user.email, user_name=user.full_name, category=a.category,
        amount_cents=a.amount_cents, reason=a.reason, needed_by=a.needed_by, status=a.status,
        requested_at=a.requested_at, recorded_by_admin=a.recorded_by_id is not None, decided_at=a.decided_at,
        admin_comment=a.admin_comment, paid_on=a.paid_on, payment_method=a.payment_method,
        payment_reference=a.payment_reference, repaid_cents=a.repaid_cents, balance_cents=a.balance_cents,
        repayments=[RepaymentOut.model_validate(r) for r in a.repayments],
    )


def _summary(advances: list[Advance], user: User) -> AdvanceSummary:
    paid = [a for a in advances if a.status in (AdvanceStatus.PAID, AdvanceStatus.SETTLED)]
    return AdvanceSummary(
        paid_cents=sum(a.amount_cents for a in paid),
        repaid_cents=sum(a.repaid_cents for a in paid),
        outstanding_cents=sum(a.balance_cents for a in paid),
        advances=[to_out(a, user) for a in advances],
    )


# ---------------------------------------------------------------- employee
def my_advances(db: Session, user: User) -> AdvanceSummary:
    return _summary(AdvanceRepository(db).list_for_user(user.id), user)


def request_advance(db: Session, user: User, body: AdvanceRequestIn) -> AdvanceOut:
    advance = AdvanceRepository(db).add(Advance(
        company_id=user.company_id, user_id=user.id, category=body.category, amount_cents=body.amount_cents, reason=body.reason,
        needed_by=body.needed_by, status=AdvanceStatus.REQUESTED, admin_comment="", payment_method="",
        payment_reference="",
    ))
    return to_out(advance, user)


def cancel_request(db: Session, user: User, advance_id: int) -> None:
    repo = AdvanceRepository(db)
    advance = repo.get(advance_id)
    if advance is None or advance.user_id != user.id:
        raise NotFound("Advance not found")
    if advance.status != AdvanceStatus.REQUESTED:
        raise Conflict("Only a request that hasn't been decided yet can be cancelled")
    repo.delete(advance)


# ---------------------------------------------------------------- admin
def _advance(db: Session, advance_id: int) -> tuple[Advance, User]:
    advance = AdvanceRepository(db).get(advance_id)
    if advance is None:
        raise NotFound("Advance not found")
    return advance, get_managed_user(db, advance.user_id)


def list_advances(db: Session, status: str | None = None, user_id: int | None = None) -> list[AdvanceOut]:
    """`status` is one of the advance statuses, or "outstanding" (paid and not yet repaid)."""
    statuses: tuple[str, ...] | None
    if status in (None, "", "all"):
        statuses = None
    elif status == "outstanding":
        statuses = (AdvanceStatus.PAID,)
    elif status in (AdvanceStatus.REQUESTED, AdvanceStatus.APPROVED, AdvanceStatus.REJECTED,
                    AdvanceStatus.PAID, AdvanceStatus.SETTLED):
        statuses = (status,)
    else:
        raise InvalidInput("Unknown status filter")
    if user_id is not None:
        get_managed_user(db, user_id)
    return [to_out(a, u) for a, u in AdvanceRepository(db).list_with_users(statuses, user_id)]


def user_summary(db: Session, user_id: int) -> AdvanceSummary:
    user = get_managed_user(db, user_id)
    return _summary(AdvanceRepository(db).list_for_user(user.id), user)


def approve(db: Session, admin: User, advance_id: int) -> AdvanceOut:
    advance, user = _advance(db, advance_id)
    if advance.status != AdvanceStatus.REQUESTED:
        raise Conflict(f"This advance is already {advance.status}")
    advance.status, advance.decided_at, advance.decided_by_id = AdvanceStatus.APPROVED, datetime.now(timezone.utc), admin.id
    AdvanceRepository(db).save(advance)
    return to_out(advance, user)


def reject(db: Session, admin: User, advance_id: int, comment: str) -> AdvanceOut:
    advance, user = _advance(db, advance_id)
    if advance.status not in _OPEN:
        raise Conflict(f"This advance is already {advance.status}")
    advance.status, advance.decided_at, advance.decided_by_id = AdvanceStatus.REJECTED, datetime.now(timezone.utc), admin.id
    advance.admin_comment = comment
    AdvanceRepository(db).save(advance)
    return to_out(advance, user)


def mark_paid(db: Session, admin: User, advance_id: int, body: AdvancePaidIn) -> AdvanceOut:
    advance, user = _advance(db, advance_id)
    if advance.status != AdvanceStatus.APPROVED:
        raise Conflict("Only an approved advance can be marked paid")
    advance.status = AdvanceStatus.PAID
    advance.paid_on, advance.payment_method, advance.payment_reference = body.paid_on, body.payment_method, body.payment_reference
    AdvanceRepository(db).save(advance)
    return to_out(advance, user)


def record_paid_advance(db: Session, admin: User, body: AdvanceRecordIn) -> AdvanceOut:
    """An advance agreed and paid outside the app: recorded straight as paid."""
    user = get_managed_user(db, body.user_id)
    now = datetime.now(timezone.utc)
    advance = AdvanceRepository(db).add(Advance(
        company_id=user.company_id, user_id=user.id, category=body.category, amount_cents=body.amount_cents, reason=body.reason,
        status=AdvanceStatus.PAID, recorded_by_id=admin.id, decided_at=now, decided_by_id=admin.id, admin_comment="",
        paid_on=body.paid_on, payment_method=body.payment_method, payment_reference=body.payment_reference,
    ))
    return to_out(advance, user)


def record_repayment(db: Session, admin: User, advance_id: int, body: RepaymentIn) -> AdvanceOut:
    advance, user = _advance(db, advance_id)
    if advance.status != AdvanceStatus.PAID:
        raise Conflict("Repayments can only be recorded on a paid advance that isn't settled yet")
    if body.amount_cents > advance.balance_cents:
        raise InvalidInput(f"That's more than the outstanding balance of ${advance.balance_cents / 100:,.2f}")
    if advance.paid_on and body.repaid_on < advance.paid_on:
        raise InvalidInput("A repayment can't be dated before the advance was paid")
    repo = AdvanceRepository(db)
    repo.add_repayment(AdvanceRepayment(
        company_id=advance.company_id, advance_id=advance.id, amount_cents=body.amount_cents, repaid_on=body.repaid_on, method=body.method,
        note=body.note, recorded_by_id=admin.id,
    ))
    db.flush()
    db.refresh(advance)
    if advance.balance_cents == 0:
        advance.status = AdvanceStatus.SETTLED
    repo.save(advance)
    return to_out(advance, user)
