"""Data access for the audit trail. Insert and read only — there is deliberately no update or
delete method (and the database refuses both; see migration 0004)."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditAction, AuditEntry, Role


class AuditRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, entry: AuditEntry) -> None:
        """Staged in the caller's transaction, so the entry commits together with the change it
        records — or not at all."""
        self.db.add(entry)

    def list_for_targets(self, target_roles: tuple[str, ...], limit: int) -> list[AuditEntry]:
        if not target_roles:
            return []
        return list(self.db.scalars(
            select(AuditEntry).where(AuditEntry.target_role.in_(target_roles))
            .order_by(AuditEntry.created_at.desc(), AuditEntry.id.desc()).limit(limit)
        ))

    def admin_creations(self, limit: int) -> list[AuditEntry]:
        return list(self.db.scalars(
            select(AuditEntry)
            .where(AuditEntry.action == AuditAction.CREATED, AuditEntry.target_role == Role.ADMIN)
            .order_by(AuditEntry.created_at.desc(), AuditEntry.id.desc()).limit(limit)
        ))
