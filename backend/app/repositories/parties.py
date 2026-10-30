"""Data access for parties and assignments. The only module that queries those tables."""
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models import Assignment, AssignmentBillRate, Party, User


class PartyRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, party_id: int) -> Party | None:
        return self.db.get(Party, party_id)

    def list(self) -> list[Party]:
        return list(self.db.scalars(select(Party).order_by(func.lower(Party.name), Party.id)))

    def find_by_name(self, name: str) -> Party | None:
        """Case-insensitive: "Contoso" and "contoso" are the same party."""
        return self.db.scalar(select(Party).where(func.lower(Party.name) == name.lower()))

    def add(self, party: Party) -> Party:
        self.db.add(party)
        self.db.commit()
        self.db.refresh(party)
        return party

    def save(self, party: Party) -> None:
        self.db.commit()
        self.db.refresh(party)

    def stage(self, party: Party) -> Party:
        """Adds the row without committing (the caller commits several changes together)."""
        self.db.add(party)
        self.db.flush()
        return party


class AssignmentRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, assignment_id: int) -> Assignment | None:
        return self.db.get(Assignment, assignment_id)

    def list_with_names(self) -> list[tuple[Assignment, User, Party]]:
        """Newest start first; ongoing assignments sort with the rest by start date."""
        rows = self.db.execute(
            select(Assignment, User, Party).join(User, Assignment.user_id == User.id)
            .join(Party, Assignment.party_id == Party.id)
            .order_by(Assignment.start_date.desc(), Assignment.id.desc())
        ).all()
        return [(a, u, p) for a, u, p in rows]

    def list_for_users(self, user_ids: list[int]) -> list[tuple[Assignment, Party]]:
        """These people's assignments with their clients, oldest start first."""
        if not user_ids:
            return []
        rows = self.db.execute(
            select(Assignment, Party).join(Party, Assignment.party_id == Party.id)
            .where(Assignment.user_id.in_(user_ids)).order_by(Assignment.start_date, Assignment.id)
        ).all()
        return [(a, p) for a, p in rows]

    def bill_rates(self, assignment_ids: list[int]) -> dict[int, list[AssignmentBillRate]]:
        """{assignment id: its rate rows, in the order they were added}."""
        out: dict[int, list[AssignmentBillRate]] = {a: [] for a in assignment_ids}
        if assignment_ids:
            for r in self.db.scalars(select(AssignmentBillRate).where(AssignmentBillRate.assignment_id.in_(assignment_ids))
                                     .order_by(AssignmentBillRate.id)):
                out[r.assignment_id].append(r)
        return out

    def add_bill_rate(self, rate: AssignmentBillRate) -> None:
        """Stages the row; the caller commits (with its audit entry, in one transaction)."""
        self.db.add(rate)
        self.db.flush()

    def user_has_bill_rates(self, user_id: int) -> bool:
        return bool(self.db.scalar(select(exists(
            select(AssignmentBillRate.id).join(Assignment, AssignmentBillRate.assignment_id == Assignment.id)
            .where(Assignment.user_id == user_id)))))

    def add(self, assignment: Assignment) -> Assignment:
        self.db.add(assignment)
        self.db.commit()
        self.db.refresh(assignment)
        return assignment

    def save(self, assignment: Assignment) -> None:
        self.db.commit()
        self.db.refresh(assignment)

    def stage(self, assignment: Assignment) -> None:
        """Adds the row without committing (the caller commits several changes together)."""
        self.db.add(assignment)
        self.db.flush()
