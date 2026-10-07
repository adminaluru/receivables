"""Data access for users. The only module that queries the users table."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Role, User


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        return self.db.scalar(select(User).where(User.email == email))

    def list_by_role(self, role: str) -> list[User]:
        return list(self.db.scalars(select(User).where(User.role == role).order_by(User.full_name, User.email)))

    def list_rate_requests(self) -> list[User]:
        return list(self.db.scalars(
            select(User).where(User.role == Role.USER, User.requested_hourly_rate_cents.is_not(None))
            .order_by(User.rate_requested_at, User.id)
        ))

    def admin_exists(self) -> bool:
        return self.db.scalar(select(User.id).where(User.role == Role.ADMIN).limit(1)) is not None

    def add(self, user: User) -> User:
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def save(self) -> None:
        self.db.commit()
