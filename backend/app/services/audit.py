"""Audit trail: record privileged account actions and read them back, filtered by who is asking.

Unlike the usage log (services/activity.py), recording is NOT best-effort: the entry is written in
the same transaction as the change, so a change is never committed without its audit entry.
"""
import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import AUDIT_POLICY_TARGET, AuditEntry, User
from app.permissions import visible_audit_roles
from app.repositories.audit import AuditRepository
from app.schemas import AuditEntryOut, NewAdminAlert
from app.timeutil import as_utc

MAX_ENTRIES = 500
SYSTEM_STARTUP = "system (startup)"
SYSTEM_RECOVERY_SCRIPT = "system (recover_owner.py)"


@dataclass(frozen=True)
class AgentStamp:
    """Set on a session by an agent context (app/tools/context.py): every audit entry staged in that
    session records the run, and for a delegated run the person it acted for."""
    run_id: str
    on_behalf_of_id: int | None = None
    on_behalf_of_email: str = ""


AGENT_STAMP = "agent_stamp"  # the key in Session.info


def _stamped(db: Session, entry: AuditEntry) -> AuditEntry:
    stamp: AgentStamp | None = db.info.get(AGENT_STAMP)
    if stamp is not None:
        entry.run_id, entry.on_behalf_of_id, entry.on_behalf_of_email = (
            stamp.run_id, stamp.on_behalf_of_id, stamp.on_behalf_of_email)
    return entry


def record(db: Session, actor: User | str, action: str, target: User, changes: dict | None = None) -> None:
    """Stage one entry in `db`'s transaction (the caller commits). `actor` is the acting user, or a
    label for the system. `changes` holds changed fields only — never passwords or hashes."""
    AuditRepository(db).add(_stamped(db, AuditEntry(
        company_id=target.company_id,  # an entry belongs to the company of the account it is about
        actor_id=actor.id if isinstance(actor, User) else None,
        actor_email=actor.email if isinstance(actor, User) else actor,
        action=action,
        target_id=target.id,
        target_email=target.email,
        target_role=target.role,
        changes=json.dumps(changes or {}, default=str),
    )))


def diff(**fields: tuple[object, object]) -> dict[str, dict[str, object]]:
    """{"field": {"from": old, "to": new}} for each field whose value actually changed."""
    return {k: {"from": old, "to": new} for k, (old, new) in fields.items() if old != new}


def _out(e: AuditEntry) -> AuditEntryOut:
    try:
        changes = json.loads(e.changes or "{}")
    except json.JSONDecodeError:
        changes = {}
    return AuditEntryOut(id=e.id, created_at=as_utc(e.created_at), actor_id=e.actor_id, actor_email=e.actor_email,
                         action=e.action, target_id=e.target_id, target_email=e.target_email,
                         target_role=e.target_role, changes=changes,
                         on_behalf_of_email=e.on_behalf_of_email or "", run_id=e.run_id or "")


def record_policy(db: Session, actor: User | str, action: str, label: str, version_id: int | None, changes: dict,
                  company_id: int | None = None) -> None:
    """Stage a policy change (the caller commits). The target is a policy scope, not an account:
    target_role is AUDIT_POLICY_TARGET, target_email holds the scope's label (e.g. "Client: Contoso")
    and target_id the new version's id. `actor` may be a label (e.g. a client approving through a
    one-click link); then `company_id` says whose trail it goes in."""
    AuditRepository(db).add(_stamped(db, AuditEntry(
        company_id=actor.company_id if isinstance(actor, User) else company_id,
        actor_id=actor.id if isinstance(actor, User) else None,
        actor_email=actor.email if isinstance(actor, User) else actor, action=action,
        target_id=version_id, target_email=label[:255], target_role=AUDIT_POLICY_TARGET,
        changes=json.dumps(changes, default=str),
    )))


def entries_for(db: Session, viewer: User, limit: int = 200) -> list[AuditEntryOut]:
    """Newest first. Filtered on the server by the TARGET of each action (see permissions)."""
    limit = max(1, min(limit, MAX_ENTRIES))
    return [_out(e) for e in AuditRepository(db).list_for_targets(visible_audit_roles(viewer), limit)]


def new_admins(db: Session, limit: int = 50) -> list[NewAdminAlert]:
    """Admin accounts that were created: who created whom, and when. Owner only."""
    return [
        NewAdminAlert(audit_id=e.id, created_at=as_utc(e.created_at), admin_id=e.target_id,
                      admin_email=e.target_email, created_by_email=e.actor_email)
        for e in AuditRepository(db).admin_creations(limit)
    ]
