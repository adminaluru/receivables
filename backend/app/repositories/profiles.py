"""Data access for employee profiles. The only module that queries the employee_profiles table."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import EmployeeProfile, User


class ProfileRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, user_id: int) -> EmployeeProfile | None:
        return self.db.get(EmployeeProfile, user_id)

    def get_by_employee_code(self, code: str) -> EmployeeProfile | None:
        """Case-insensitive, so "E-12" and "e-12" count as the same ID."""
        return self.db.scalar(select(EmployeeProfile).where(func.lower(EmployeeProfile.employee_code) == code.lower()))

    def get_or_new(self, user: User) -> EmployeeProfile:
        """The saved profile, or a new empty one (in the user's company) staged in the session."""
        profile = self.get(user.id)
        if profile is None:
            # Apply column defaults now (SQLAlchemy only does it at INSERT), so an empty field reads
            # as "" rather than None and audit diffs see no change where there is none.
            defaults = {c.key: c.default.arg for c in EmployeeProfile.__table__.columns
                        if c.default is not None and not callable(c.default.arg)}
            profile = EmployeeProfile(user_id=user.id, company_id=user.company_id, **defaults)
            self.db.add(profile)
        return profile

    def save(self) -> None:
        self.db.commit()
