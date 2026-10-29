"""Data access for policy versions. The only module that queries policy_versions.
Versions are only ever added: the database refuses UPDATE and DELETE (migration 0019)."""
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models import Assignment, PolicyVersion


class PolicyRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def for_scope(self, scope_key: str) -> list[PolicyVersion]:
        """Every version of one scope, oldest first (the order they were created in)."""
        return list(self.db.scalars(select(PolicyVersion).where(PolicyVersion.scope_key == scope_key)
                                    .order_by(PolicyVersion.id)))

    def for_scopes(self, scope_keys: list[str]) -> dict[str, list[PolicyVersion]]:
        out: dict[str, list[PolicyVersion]] = {key: [] for key in scope_keys}
        if scope_keys:
            for v in self.db.scalars(select(PolicyVersion).where(PolicyVersion.scope_key.in_(scope_keys))
                                     .order_by(PolicyVersion.id)):
                out[v.scope_key].append(v)
        return out

    def latest_id(self, scope_keys: list[str]) -> int:
        """The newest version id among these scopes (0 = none). Ids only grow, so it changes
        whenever any of them gets a new version."""
        return self.db.scalar(select(func.max(PolicyVersion.id)).where(PolicyVersion.scope_key.in_(scope_keys))) or 0

    def next_version(self, scope_key: str) -> int:
        return (self.db.scalar(select(func.max(PolicyVersion.version)).where(PolicyVersion.scope_key == scope_key))
                or 0) + 1

    def assignment_has_versions(self, assignment_id: int) -> bool:
        return bool(self.db.scalar(select(exists().where(PolicyVersion.assignment_id == assignment_id))))

    def user_has_versions(self, user_id: int) -> bool:
        """Whether any of the user's assignments has policy history (so the account is never deleted)."""
        return bool(self.db.scalar(select(exists(
            select(PolicyVersion.id).join(Assignment, PolicyVersion.assignment_id == Assignment.id)
            .where(Assignment.user_id == user_id)))))

    def add(self, version: PolicyVersion) -> None:
        """Stages the version; the caller commits (with its audit entry, in one transaction)."""
        self.db.add(version)
        self.db.flush()
