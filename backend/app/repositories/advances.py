"""Data access for advances and their repayments. The only module that queries those tables."""
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Advance, AdvanceRepayment, User


class AdvanceRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, advance_id: int) -> Advance | None:
        return self.db.get(Advance, advance_id)

    def list_for_user(self, user_id: int) -> list[Advance]:
        """Newest first, with repayments loaded."""
        return list(self.db.scalars(
            select(Advance).options(selectinload(Advance.repayments))
            .where(Advance.user_id == user_id).order_by(Advance.requested_at.desc(), Advance.id.desc())
        ))

    def list_with_users(self, statuses: tuple[str, ...] | None = None,
                        user_id: int | None = None) -> list[tuple[Advance, User]]:
        q = select(Advance, User).join(User, Advance.user_id == User.id).options(selectinload(Advance.repayments))
        if statuses:
            q = q.where(Advance.status.in_(statuses))
        if user_id is not None:
            q = q.where(Advance.user_id == user_id)
        rows = self.db.execute(q.order_by(Advance.requested_at.desc(), Advance.id.desc())).all()
        return [(a, u) for a, u in rows]

    def add(self, advance: Advance) -> Advance:
        self.db.add(advance)
        self.db.commit()
        self.db.refresh(advance)
        return advance

    def add_repayment(self, repayment: AdvanceRepayment) -> None:
        self.db.add(repayment)

    def delete(self, advance: Advance) -> None:
        self.db.delete(advance)
        self.db.commit()

    def save(self, advance: Advance | None = None) -> None:
        self.db.commit()
        if advance is not None:
            self.db.refresh(advance)
