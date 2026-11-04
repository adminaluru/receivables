"""Data access for payments (Phase 3 Step 8). The only module that queries payments and
payment_allocations."""
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AllocationStatus, Payment, PaymentAllocation, PaymentStatus


class PaymentRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, payment_id: int) -> Payment | None:
        return self.db.get(Payment, payment_id)

    def all(self) -> list[Payment]:
        """Newest first."""
        return list(self.db.scalars(select(Payment).order_by(Payment.received_on.desc(), Payment.id.desc())))

    def replacements(self, payment_id: int) -> list[Payment]:
        return list(self.db.scalars(select(Payment).where(Payment.replaces_payment_id == payment_id)
                                    .order_by(Payment.id)))

    def for_invoice(self, invoice_id: int) -> list[PaymentAllocation]:
        """Every allocation to the invoice (removed ones and those of void payments included), oldest first."""
        return list(self.db.scalars(select(PaymentAllocation).where(PaymentAllocation.invoice_id == invoice_id)
                                    .order_by(PaymentAllocation.id)))

    def paid_by_invoice(self) -> dict[int, int]:
        """{invoice id: cents paid}: active allocations of confirmed payments."""
        out: dict[int, int] = defaultdict(int)
        q = (select(PaymentAllocation.invoice_id, PaymentAllocation.amount_cents)
             .join(Payment, PaymentAllocation.payment_id == Payment.id)
             .where(PaymentAllocation.status == AllocationStatus.ACTIVE, Payment.status == PaymentStatus.CONFIRMED))
        for invoice_id, cents in self.db.execute(q):
            out[invoice_id] += cents
        return out

    def stage(self, row: object) -> None:
        self.db.add(row)
        self.db.flush()

    def save(self) -> None:
        self.db.commit()
