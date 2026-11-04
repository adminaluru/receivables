"""HTTP layer for payments and aging (Phase 3 Step 8): admins and the owner only."""
from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import AgingOut, AllocationsIn, PaymentIn, PaymentOut, PaymentReasonIn
from app.security import require_admin
from app.services import aging, notifications, payments

router = APIRouter(prefix="/api/admin", tags=["payments"], dependencies=[Depends(require_admin)])


@router.get("/payments", response_model=list[PaymentOut])
def list_payments(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[PaymentOut]:
    return payments.list_payments(db, admin)


@router.post("/payments", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
def record_payment(body: PaymentIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PaymentOut:
    """Record a payment and allocate it to the client's invoices. With the second-person check on,
    it waits for another admin's check. Audited."""
    payment = payments.record(db, admin, body)
    return payments.get(db, admin, payment.id)


@router.get("/payments/{payment_id}", response_model=PaymentOut)
def get_payment(payment_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PaymentOut:
    return payments.get(db, admin, payment_id)


@router.post("/payments/{payment_id}/allocations", response_model=PaymentOut)
def allocate(payment_id: int, body: AllocationsIn, admin: User = Depends(require_admin),
             db: Session = Depends(get_db)) -> PaymentOut:
    """Allocate what is unapplied to more invoices."""
    payments.allocate(db, admin, payment_id, body)
    return payments.get(db, admin, payment_id)


@router.post("/payments/{payment_id}/allocations/{allocation_id}/remove", response_model=PaymentOut)
def remove_allocation(payment_id: int, allocation_id: int, body: PaymentReasonIn,
                      admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PaymentOut:
    payments.remove_allocation(db, admin, payment_id, allocation_id, body)
    return payments.get(db, admin, payment_id)


@router.post("/payments/{payment_id}/void", response_model=PaymentOut)
def void_payment(payment_id: int, body: PaymentReasonIn, background: BackgroundTasks,
                 admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PaymentOut:
    """Void it with a reason (record it again if needed). With the check on, a void waits for another admin.
    A payment awaiting its check that someone else withdraws: its recorder is emailed."""
    _, tell_recorder = payments.void(db, admin, payment_id, body)
    if tell_recorder:
        background.add_task(notifications.payment_withdrawn, admin.id, payment_id)
    return payments.get(db, admin, payment_id)


@router.post("/payments/{payment_id}/confirm", response_model=PaymentOut)
def confirm_payment(payment_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PaymentOut:
    """Second-person check: confirm what is waiting on the payment (not by whoever asked for it)."""
    payments.confirm(db, admin, payment_id)
    return payments.get(db, admin, payment_id)


@router.post("/payments/{payment_id}/decline", response_model=PaymentOut)
def decline_payment(payment_id: int, body: PaymentReasonIn, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)) -> PaymentOut:
    payments.decline(db, admin, payment_id, body)
    return payments.get(db, admin, payment_id)


@router.get("/aging/receivables", response_model=AgingOut)
def receivables_aging(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> AgingOut:
    return aging.receivables(db, admin)


@router.get("/aging/unbilled", response_model=AgingOut)
def unbilled_aging(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> AgingOut:
    return aging.unbilled(db, admin)
