"""Aggregate queries for reporting. Only CONFIRMED receipts are ever counted.

`week_start` is stored on each receipt when confirmed, so grouping is plain portable SQL
(no dialect-specific date functions) and works the same on SQLite and PostgreSQL.
"""
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LineItem, Receipt, ReceiptStatus

_UNCONFIRMED = (ReceiptStatus.PROCESSING, ReceiptStatus.NEEDS_REVIEW, ReceiptStatus.FAILED)


class ReportRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def _confirmed_in_week(user_id: int, week_start: date) -> tuple:
        return (
            Receipt.user_id == user_id,
            Receipt.status == ReceiptStatus.CONFIRMED,
            Receipt.week_start == week_start,
        )

    def week_total_and_count(self, user_id: int, week_start: date) -> tuple[int, int]:
        total, count = self.db.execute(
            select(func.coalesce(func.sum(Receipt.total_cents), 0), func.count(Receipt.id))
            .where(*self._confirmed_in_week(user_id, week_start))
        ).one()
        return int(total), int(count)

    def week_by_category(self, user_id: int, week_start: date) -> list[tuple[str, int]]:
        rows = self.db.execute(
            select(LineItem.category, func.sum(LineItem.allocated_cents))
            .join(Receipt, LineItem.receipt_id == Receipt.id)
            .where(*self._confirmed_in_week(user_id, week_start))
            .group_by(LineItem.category)
            .order_by(func.sum(LineItem.allocated_cents).desc())
        ).all()
        return [(c, int(a)) for c, a in rows]

    def week_by_day(self, user_id: int, week_start: date) -> dict[date, int]:
        rows = self.db.execute(
            select(Receipt.receipt_date, func.sum(Receipt.total_cents))
            .where(*self._confirmed_in_week(user_id, week_start))
            .group_by(Receipt.receipt_date)
        ).all()
        return {d: int(a) for d, a in rows}

    def totals_by_week(self, user_id: int, first_week: date, last_week: date) -> dict[date, int]:
        rows = self.db.execute(
            select(Receipt.week_start, func.sum(Receipt.total_cents))
            .where(
                Receipt.user_id == user_id,
                Receipt.status == ReceiptStatus.CONFIRMED,
                Receipt.week_start >= first_week,
                Receipt.week_start <= last_week,
            )
            .group_by(Receipt.week_start)
        ).all()
        return {ws: int(t) for ws, t in rows}

    def all_weeks(self, user_id: int) -> list[tuple[date, int, int]]:
        rows = self.db.execute(
            select(Receipt.week_start, func.sum(Receipt.total_cents), func.count(Receipt.id))
            .where(Receipt.user_id == user_id, Receipt.status == ReceiptStatus.CONFIRMED,
                   Receipt.week_start.is_not(None))
            .group_by(Receipt.week_start)
            .order_by(Receipt.week_start.desc())
        ).all()
        return [(ws, int(t), int(n)) for ws, t, n in rows]

    # ---- date ranges (monthly overview): confirmed receipts dated first..last inclusive
    @staticmethod
    def _confirmed_between(user_id: int, first: date, last: date) -> tuple:
        return (
            Receipt.user_id == user_id,
            Receipt.status == ReceiptStatus.CONFIRMED,
            Receipt.receipt_date >= first,
            Receipt.receipt_date <= last,
        )

    def totals_by_week_between(self, user_id: int, first: date, last: date) -> dict[date, tuple[int, int]]:
        """week_start -> (total cents, receipt count)."""
        rows = self.db.execute(
            select(Receipt.week_start, func.sum(Receipt.total_cents), func.count(Receipt.id))
            .where(*self._confirmed_between(user_id, first, last))
            .group_by(Receipt.week_start)
        ).all()
        return {ws: (int(t), int(n)) for ws, t, n in rows}

    def by_category_between(self, user_id: int, first: date, last: date) -> list[tuple[str, int]]:
        rows = self.db.execute(
            select(LineItem.category, func.sum(LineItem.allocated_cents))
            .join(Receipt, LineItem.receipt_id == Receipt.id)
            .where(*self._confirmed_between(user_id, first, last))
            .group_by(LineItem.category)
            .order_by(func.sum(LineItem.allocated_cents).desc())
        ).all()
        return [(c, int(a)) for c, a in rows]

    def unsubmitted_count(self, user_id: int, week_start: date) -> int:
        return int(self.db.scalar(
            select(func.count(Receipt.id))
            .where(*self._confirmed_in_week(user_id, week_start), Receipt.submitted_at.is_(None))
        ) or 0)

    def unconfirmed_count(self, user_id: int) -> int:
        return int(self.db.scalar(
            select(func.count(Receipt.id)).where(Receipt.user_id == user_id, Receipt.status.in_(_UNCONFIRMED))
        ) or 0)
