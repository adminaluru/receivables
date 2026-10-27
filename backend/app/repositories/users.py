"""Data access for users. The only module that queries the users table."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Receipt, Role, TimesheetAttachment, TimesheetSubmission, User


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        return self.db.scalar(select(User).where(User.email == email))

    def get_owner(self, company_id: int | None = None) -> User | None:
        """The owner of the request's company, or of `company_id` (system code that has no scope)."""
        q = select(User).where(User.role == Role.OWNER)
        if company_id is not None:
            q = q.where(User.company_id == company_id)
        return self.db.scalar(q)

    def list_by_role(self, role: str) -> list[User]:
        return list(self.db.scalars(select(User).where(User.role == role).order_by(User.full_name, User.email)))

    def list_admins(self, company_id: int | None = None) -> list[User]:
        """Admins and the owner, owner first: of the request's company, or of `company_id`."""
        q = select(User).where(User.role.in_(Role.ADMINS))
        if company_id is not None:
            q = q.where(User.company_id == company_id)
        rows = self.db.scalars(q.order_by(User.full_name, User.email))
        return sorted(rows, key=lambda u: u.role != Role.OWNER)

    def list_rate_requests(self) -> list[User]:
        return list(self.db.scalars(
            select(User).where(User.role == Role.USER, User.requested_hourly_rate_cents.is_not(None))
            .order_by(User.rate_requested_at, User.id)
        ))

    def stored_file_paths(self, user_id: int) -> list[str]:
        """Every uploaded file belonging to the user (receipt photos, timesheet screenshots)."""
        receipts = self.db.scalars(select(Receipt.image_path).where(Receipt.user_id == user_id))
        shots = self.db.scalars(
            select(TimesheetAttachment.image_path)
            .join(TimesheetSubmission, TimesheetAttachment.submission_id == TimesheetSubmission.id)
            .where(TimesheetSubmission.user_id == user_id)
        )
        return [*receipts, *shots]

    def add(self, user: User) -> User:
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def stage(self, user: User) -> User:
        """Add without committing (flushes, so `user.id` is known) — for changes that must commit
        together with their audit entry."""
        self.db.add(user)
        self.db.flush()
        return user

    def delete(self, user: User) -> None:
        """Not committed. Receipts go through the ORM cascade; timesheets, screenshots and other
        rows follow the database's ON DELETE rules (CASCADE / SET NULL)."""
        self.db.delete(user)

    def save(self) -> None:
        self.db.commit()
