"""The rules in force for a scope on a date.

Order: platform default → company → party → assignment; the most specific level that sets a field
wins. Each level is one versioned set (sparse: only the fields set there).

Which version of a level applies on date D: among its versions that are not replaced, the one with
the latest effective_from on or before D. A new version replaces every earlier-created version of
its level that starts on or after its own effective_from. Because only a level's first version may
start in the past, those are versions that had not started yet (or start the same day: the newest
wins). "Replaced" is worked out here, never written: versions are immutable.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from app.errors import NotFound
from app.models import Assignment, PolicyScope, PolicyVersion
from app.policy.fields import BY_NAME, defaults, typed
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.policies import PolicyRepository

DEFAULT = "default"  # the source of a value no level sets


def scope_key(scope: str, scope_id: int | None = None) -> str:
    return PolicyScope.COMPANY if scope == PolicyScope.COMPANY else f"{scope}:{scope_id}"


def live_versions(versions: list[PolicyVersion]) -> tuple[list[PolicyVersion], dict[int, PolicyVersion]]:
    """(the level's versions still in effect or scheduled, by effective_from; replaced id → the
    version that replaced it). `versions` are one level's, oldest first."""
    live: list[PolicyVersion] = []
    replaced: dict[int, PolicyVersion] = {}
    for new in versions:
        for old in [v for v in live if v.effective_from >= new.effective_from]:
            live.remove(old)
            replaced[old.id] = new
        live.append(new)
    return live, replaced


def in_force(versions: list[PolicyVersion], as_of: date) -> PolicyVersion | None:
    """The level's version that applies on `as_of`, or None if none had started."""
    live, _ = live_versions(versions)
    started = [v for v in live if v.effective_from <= as_of]
    return started[-1] if started else None


@dataclass
class ResolvedPolicy:
    as_of: date
    values: dict[str, object]                 # every field, as stored (JSON-ready)
    sources: dict[str, str]                   # field → "default" | "company" | "party" | "assignment"
    version_ids: dict[str, int | None] = field(default_factory=dict)  # level → version used (None: none in force)

    def get(self, name: str) -> object:
        """A value as the engine computes with it (Decimal, date, …)."""
        return typed(name, self.values[name])


def levels_for_assignment(party_id: int, assignment_id: int) -> list[tuple[str, str]]:
    return [(PolicyScope.COMPANY, scope_key(PolicyScope.COMPANY)),
            (PolicyScope.PARTY, scope_key(PolicyScope.PARTY, party_id)),
            (PolicyScope.ASSIGNMENT, scope_key(PolicyScope.ASSIGNMENT, assignment_id))]


def resolve_levels(levels: list[tuple[str, str]], versions_by_key: dict[str, list[PolicyVersion]], as_of: date,
                   pretend: PolicyVersion | None = None) -> ResolvedPolicy:
    """Resolution over versions already loaded. `pretend` is an unsaved version treated as the newest
    of its level (the dry run's "after")."""
    values, sources = defaults(), {name: DEFAULT for name in BY_NAME}
    version_ids: dict[str, int | None] = {}
    for level, key in levels:
        versions = versions_by_key.get(key, [])
        if pretend is not None and pretend.scope_key == key:
            versions = [*versions, pretend]
        version = in_force(versions, as_of)
        version_ids[level] = version.id if version else None
        for name, value in (version.values if version else {}).items():
            values[name], sources[name] = value, level
    return ResolvedPolicy(as_of=as_of, values=values, sources=sources, version_ids=version_ids)


def _levels(db: Session, party_id: int | None, assignment_id: int | None) -> list[tuple[str, str]]:
    """[(level, scope_key)] from the company down to the most specific level asked for."""
    levels = [(PolicyScope.COMPANY, scope_key(PolicyScope.COMPANY))]
    if assignment_id is not None:
        assignment: Assignment | None = AssignmentRepository(db).get(assignment_id)
        if assignment is None:
            raise NotFound("Assignment not found")
        if party_id is not None and party_id != assignment.party_id:
            raise NotFound("That assignment is not with that client")
        party_id = assignment.party_id
    if party_id is not None:
        if PartyRepository(db).get(party_id) is None:
            raise NotFound("Client not found")
        levels.append((PolicyScope.PARTY, scope_key(PolicyScope.PARTY, party_id)))
    if assignment_id is not None:
        levels.append((PolicyScope.ASSIGNMENT, scope_key(PolicyScope.ASSIGNMENT, assignment_id)))
    return levels


def resolve_policy(db: Session, party_id: int | None = None, assignment_id: int | None = None, *,
                   as_of: date, pretend: PolicyVersion | None = None) -> ResolvedPolicy:
    """The rules for the signed-in company (`db` is scoped to it), a party and/or an assignment, as
    they applied on `as_of`. Given an assignment, its own party is used. Vendor chains (a party's
    parent) are not followed yet: that comes in Phase 3."""
    levels = _levels(db, party_id, assignment_id)
    return resolve_levels(levels, PolicyRepository(db).for_scopes([key for _, key in levels]), as_of, pretend)
