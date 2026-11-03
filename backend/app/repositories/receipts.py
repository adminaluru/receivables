"""Data access for receipts and line items. The only module that queries those tables
(except aggregate reporting, which lives in ReportRepository)."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ExpenseKind, LineItem, Receipt, ReceiptStatus


class ReceiptRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, receipt_id: int) -> Receipt | None:
        return self.db.get(Receipt, receipt_id)

    def get_for_user(self, receipt_id: int, user_id: int) -> Receipt | None:
        receipt = self.db.get(Receipt, receipt_id)
        return receipt if receipt is not None and receipt.user_id == user_id else None

    def find_by_image_hash(self, user_id: int, sha256: str) -> Receipt | None:
        return self.db.scalar(select(Receipt).where(Receipt.user_id == user_id, Receipt.image_sha256 == sha256))

    def list_for_user(self, user_id: int, status: str | None = None) -> list[Receipt]:
        q = select(Receipt).where(Receipt.user_id == user_id)
        if status:
            q = q.where(Receipt.status == status)
        q = q.order_by(Receipt.receipt_date.desc().nulls_first(), Receipt.created_at.desc())
        return list(self.db.scalars(q))

    def list_confirmed_in_week(self, user_id: int, week_start: date, submitted: bool) -> list[Receipt]:
        q = select(Receipt).where(
            Receipt.user_id == user_id,
            Receipt.status == ReceiptStatus.CONFIRMED,
            Receipt.week_start == week_start,
            Receipt.submitted_at.is_not(None) if submitted else Receipt.submitted_at.is_(None),
        )
        return list(self.db.scalars(q.order_by(Receipt.receipt_date, Receipt.id)))

    def get_submitted_for_user(self, receipt_id: int, user_id: int) -> Receipt | None:
        receipt = self.get_for_user(receipt_id, user_id)
        return receipt if receipt is not None and receipt.submitted_at is not None else None

    def list_billable_submitted(self, assignment_ids: list[int] | None = None) -> list[Receipt]:
        """Submitted receipts billable to a client (to these assignments, if given), oldest first."""
        q = select(Receipt).where(Receipt.expense_kind == ExpenseKind.BILLABLE, Receipt.submitted_at.is_not(None))
        if assignment_ids is not None:
            q = q.where(Receipt.bill_assignment_id.in_(assignment_ids))
        return list(self.db.scalars(q.order_by(Receipt.receipt_date, Receipt.id)))

    def add(self, receipt: Receipt) -> Receipt:
        self.db.add(receipt)
        self.db.commit()
        self.db.refresh(receipt)
        return receipt

    def replace_line_items(self, receipt: Receipt, items: list[LineItem]) -> None:
        receipt.line_items.clear()
        self.db.flush()
        receipt.line_items.extend(items)

    def delete(self, receipt: Receipt) -> None:
        self.db.delete(receipt)
        self.db.commit()

    def save(self, receipt: Receipt | None = None) -> None:
        self.db.commit()
        if receipt is not None:
            self.db.refresh(receipt)

    def list_processing(self) -> list[Receipt]:
        return list(self.db.scalars(
            select(Receipt).where(Receipt.status == ReceiptStatus.PROCESSING).order_by(Receipt.created_at, Receipt.id)
        ))
