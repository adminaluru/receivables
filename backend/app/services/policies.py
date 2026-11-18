"""Policy use cases: read a scope's rules (with where each value comes from and its history), list
every scope, and save a new version.

Rules for saving (Phase 2 brief §3):
  * Only the owner changes company-level policy; admins change party and assignment policy.
  * A new version = the level's version in force on its start date + the user's changes, minus the
    fields explicitly reset to inherited. Changing one field never drops another.
  * It starts today or later (in the company's time zone). Only a level's FIRST version may start
    in the past (onboarding history). A version that starts on or before a scheduled one replaces it.
  * A reason is required, and every version is in the audit log (visible to the owner and admins).
"""
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app import clock
from app.errors import Conflict, Forbidden, InvalidInput, NotFound
from app.models import Assignment, AuditAction, Party, PolicyScope, PolicyVersion, Role, User
from app.policy import dryrun
from app.policy.fields import BY_NAME, FIELDS, GROUPS, clean
from app.policy.resolve import ResolvedPolicy, in_force, live_versions, resolve_policy, scope_key
from app.repositories.companies import CompanyRepository
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.policies import PolicyRepository
from app.repositories.users import UserRepository
from app.schemas import (
    PolicyChangeIn, PolicyChangeLine, PolicyDetailOut, PolicyFieldOut, PolicyPartySummary, PolicyPreviewOut,
    PolicyScopeSummary, PolicyScopesOut, PolicyValueOut, PolicyVersionIn, PolicyVersionOut,
)
from app.services import audit

_MISSING = object()


def company_today(db: Session, company_id: int) -> date:
    """Today in the company's time zone: every policy date is in it."""
    company = CompanyRepository(db).get(company_id)
    if company is None:
        raise NotFound("Company not found")
    return clock.now().astimezone(ZoneInfo(company.time_zone)).date()


def fields() -> list[PolicyFieldOut]:
    return [PolicyFieldOut(
        name=f.name, group=f.group, group_label=GROUPS[f.group], label=f.label, kind=f.kind, default=f.default,
        levels=list(f.levels), choices=list(f.choices), nullable=f.nullable,
        minimum=None if f.minimum is None else str(f.minimum), maximum=None if f.maximum is None else str(f.maximum),
        help=f.help, retired=f.retired,
    ) for f in FIELDS]


# ---------------------------------------------------------------- scopes
class _Scope:
    """One level being read or changed: the company, a party or an assignment (with its names)."""

    def __init__(self, db: Session, scope: str, scope_id: int | None) -> None:
        self.scope, self.scope_id = scope, scope_id
        self.party: Party | None = None
        self.assignment: Assignment | None = None
        if scope == PolicyScope.PARTY:
            self.party = PartyRepository(db).get(scope_id)
            if self.party is None:
                raise NotFound("Client not found")
            self.label = f"Client: {self.party.name}"
        elif scope == PolicyScope.ASSIGNMENT:
            self.assignment = AssignmentRepository(db).get(scope_id)
            if self.assignment is None:
                raise NotFound("Assignment not found")
            self.party = PartyRepository(db).get(self.assignment.party_id)
            person = UserRepository(db).get(self.assignment.user_id)
            self.label = f"Assignment: {person.full_name if person else 'someone'} at {self.party.name if self.party else '?'}"
        else:
            self.label = "Company policy"
        self.key = scope_key(scope, scope_id)

    def resolve(self, db: Session, as_of: date, pretend: PolicyVersion | None = None) -> ResolvedPolicy:
        return resolve_policy(db, party_id=self.party.id if self.scope == PolicyScope.PARTY else None,
                              assignment_id=self.scope_id if self.scope == PolicyScope.ASSIGNMENT else None,
                              as_of=as_of, pretend=pretend)


def can_edit(viewer: User, scope: str) -> bool:
    if scope == PolicyScope.COMPANY:
        return viewer.role == Role.OWNER
    return viewer.role in Role.ADMINS


def _history(versions: list[PolicyVersion], today: date) -> list[PolicyVersionOut]:
    live, replaced = live_versions(versions)
    current = in_force(versions, today)

    def status(v: PolicyVersion) -> str:
        if v.id in replaced:
            return "replaced"
        if current is not None and v.id == current.id:
            return "in_force"
        return "scheduled" if v.effective_from > today else "past"

    return [PolicyVersionOut(
        id=v.id, version=v.version, effective_from=v.effective_from, values=v.values, reason=v.reason,
        created_by_email=v.created_by_email, created_at=v.created_at, status=status(v),
        replaced_by_version=replaced[v.id].version if v.id in replaced else None,
    ) for v in reversed(versions)]


def detail(db: Session, viewer: User, scope: str, scope_id: int | None, as_of: date | None = None) -> PolicyDetailOut:
    target = _Scope(db, scope, scope_id)
    today = company_today(db, viewer.company_id)
    resolved = target.resolve(db, as_of or today)
    return PolicyDetailOut(
        scope=scope, scope_id=scope_id, label=target.label, today=today, as_of=resolved.as_of,
        values=[PolicyValueOut(name=f.name, value=resolved.values[f.name], source=resolved.sources[f.name])
                for f in FIELDS],
        version_ids=resolved.version_ids, versions=_history(PolicyRepository(db).for_scope(target.key), today),
        can_edit=can_edit(viewer, scope),
    )


# ---------------------------------------------------------------- one-line summaries
_FREQUENCY = {"weekly": "weekly", "biweekly": "every 2 weeks", "semi_monthly": "twice a month", "monthly": "monthly"}


def _terms(v: dict) -> str:
    return f"Net {v['payment_terms_days']}" + (" from receipt" if v["terms_counted_from"] == "receipt_date" else "")


def _company_line(v: dict) -> str:
    return " · ".join([_terms(v), f"OT after {v['overtime_weekly_threshold_hours']} h",
                       "PO required" if v["po_required"] else "PO optional"])


def _party_line(v: dict) -> str:
    window = v["submission_window_days"]
    return " · ".join([
        _terms(v), f"invoiced {_FREQUENCY[v['invoice_frequency']]}",
        "no deadline" if window is None else f"{window}-day window" + (", voids" if v["missed_window_effect"] == "void" else ""),
        "OT billable" if v["overtime_billable"] else "OT not billable",
    ])


def _assignment_line(own: dict) -> str:
    """An assignment shows only what it overrides."""
    if not own:
        return "Client’s rules"
    parts = []
    if "overtime_billable" in own:
        parts.append("OT billable" if own["overtime_billable"] else "OT not billable")
    if "overtime_multiplier" in own:
        parts.append(f"OT ×{own['overtime_multiplier']}")
    if "po_cap_type" in own:
        parts.append(f"PO cap: {own['po_cap_type'] or 'none'}")
    return " · ".join(parts)


def _summary(scope: str, scope_id: int | None, label: str, versions: list[PolicyVersion], today: date,
             line: str) -> PolicyScopeSummary:
    live, _ = live_versions(versions)
    current = in_force(versions, today)
    upcoming = [v.effective_from for v in live if v.effective_from > today]
    return PolicyScopeSummary(scope=scope, scope_id=scope_id, label=label, summary=line,
                              version=current.version if current else None,
                              scheduled_from=upcoming[0] if upcoming else None)


def scopes(db: Session, viewer: User) -> PolicyScopesOut:
    """The company, then every client with its assignments, each with a one-line summary of the
    rules in force today."""
    today = company_today(db, viewer.company_id)
    parties = PartyRepository(db).list()
    assignments = AssignmentRepository(db).list_with_names()
    keys = [scope_key(PolicyScope.COMPANY)] + [scope_key(PolicyScope.PARTY, p.id) for p in parties] \
        + [scope_key(PolicyScope.ASSIGNMENT, a.id) for a, _, _ in assignments]
    versions = PolicyRepository(db).for_scopes(keys)

    company_key = scope_key(PolicyScope.COMPANY)
    company = _summary(PolicyScope.COMPANY, None, "Company policy", versions[company_key], today,
                       _company_line(resolve_policy(db, as_of=today).values))
    out: list[PolicyPartySummary] = []
    for party in parties:
        key = scope_key(PolicyScope.PARTY, party.id)
        base = _summary(PolicyScope.PARTY, party.id, party.name, versions[key], today,
                        _party_line(resolve_policy(db, party_id=party.id, as_of=today).values))
        rows = []
        for a, user, _ in (row for row in assignments if row[2].id == party.id):
            akey = scope_key(PolicyScope.ASSIGNMENT, a.id)
            current = in_force(versions[akey], today)
            rows.append(_summary(PolicyScope.ASSIGNMENT, a.id, user.full_name or user.email, versions[akey], today,
                                 _assignment_line(current.values if current else {})))
        out.append(PolicyPartySummary(**base.model_dump(), assignments=rows))
    return PolicyScopesOut(company=company, parties=out)


# ---------------------------------------------------------------- saving
def _authorize(actor: User, scope: str) -> None:
    if not can_edit(actor, scope):
        raise Forbidden("Only the owner changes company-level policy" if scope == PolicyScope.COMPANY
                        else "Only admins change policies")


STALE_PREVIEW = "These rules changed since your preview. Preview again before confirming."


@dataclass
class _Draft:
    """A checked, unsaved new version: what the dry run shows and the save stores."""
    target: _Scope
    versions: list[PolicyVersion]
    old: dict
    new: dict
    replaces: list[PolicyVersion]
    version: PolicyVersion
    today: date
    # The newest version id across every level that feeds the preview (dryrun.feeding_keys): the
    # company, the client and the assignments reached. Any new version there makes a preview stale.
    token: int


def _prepare(db: Session, actor: User, scope: str, scope_id: int | None, body: PolicyChangeIn) -> _Draft:
    """Every check of a new version, shared by the dry run and the save, so the preview shows
    exactly what would be stored and refuses exactly what the save would refuse."""
    target = _Scope(db, scope, scope_id)
    _authorize(actor, scope)
    repo = PolicyRepository(db)
    versions = repo.for_scope(target.key)
    today = company_today(db, actor.company_id)
    if versions and body.effective_from < today:
        raise InvalidInput("A new version starts today or later. Only a scope’s first version can start in the past.")

    both = set(body.changes) & set(body.reset)
    if both:
        raise InvalidInput(f"Change or reset a field, not both: {', '.join(sorted(both))}")
    base = in_force(versions, body.effective_from)
    old = dict(base.values) if base else {}
    for name in body.reset:
        if name not in old:
            label = BY_NAME[name].label if name in BY_NAME else name
            raise InvalidInput(f"{label} isn’t set at this level, so there is nothing to reset")
    # A retired field is not carried into the new version: it can no longer be set (the old
    # version keeps its value).
    current = {k: v for k, v in old.items() if not (k in BY_NAME and BY_NAME[k].retired)}
    new = clean({**{k: v for k, v in current.items() if k not in body.reset}, **body.changes}, scope)

    live, _ = live_versions(versions)
    replaces = [v for v in live if v.effective_from >= body.effective_from]
    if new == current and not replaces:
        raise InvalidInput("Nothing changed")

    version = PolicyVersion(
        company_id=actor.company_id, scope=scope, scope_key=target.key,
        party_id=scope_id if scope == PolicyScope.PARTY else None,
        assignment_id=scope_id if scope == PolicyScope.ASSIGNMENT else None,
        version=repo.next_version(target.key), values=new, effective_from=body.effective_from,
        reason="", created_by_id=actor.id, created_by_email=actor.email,
    )
    token = repo.latest_id(dryrun.feeding_keys(db, scope, scope_id))
    return _Draft(target=target, versions=versions, old=old, new=new, replaces=replaces, version=version, today=today,
                  token=token)


def create_version(db: Session, actor: User, scope: str, scope_id: int | None, body: PolicyVersionIn) -> PolicyDetailOut:
    reason = body.reason.strip()
    if not reason:
        raise InvalidInput("Give a reason for the change")
    draft = _prepare(db, actor, scope, scope_id, body)
    if body.preview_token is not None and body.preview_token != draft.token:
        raise Conflict(STALE_PREVIEW)
    version, old, new = draft.version, draft.old, draft.new
    version.reason = reason
    PolicyRepository(db).add(version)
    audit.record_policy(db, actor, AuditAction.POLICY_VERSION_CREATED, draft.target.label, version.id, {
        "version": version.version, "effective_from": version.effective_from.isoformat(), "reason": reason,
        "set": {k: [old.get(k), v] for k, v in new.items() if old.get(k, _MISSING) != v},
        "reset": sorted(set(old) - set(new)),
        "replaces": [v.version for v in draft.replaces],
    })
    db.commit()
    return detail(db, actor, scope, scope_id)


def preview(db: Session, actor: User, scope: str, scope_id: int | None, body: PolicyChangeIn) -> PolicyPreviewOut:
    """The dry run: the change at this level and its effect on open items. Saves nothing."""
    draft = _prepare(db, actor, scope, scope_id, body)
    target, version = draft.target, draft.version
    on = max(draft.today, version.effective_from)
    before = target.resolve(db, on)
    after = target.resolve(db, on, pretend=version)
    lines = [PolicyChangeLine(name=f.name, label=f.label, before=before.values[f.name], after=after.values[f.name],
                              before_source=before.sources[f.name], after_source=after.sources[f.name])
             for f in FIELDS
             if (before.values[f.name], before.sources[f.name]) != (after.values[f.name], after.sources[f.name])]
    result = dryrun.run(db, scope, scope_id, version, draft.today)  # the draft is never added to the session
    return PolicyPreviewOut(
        scope=scope, scope_id=scope_id, label=target.label, effective_from=version.effective_from, evaluated_on=on,
        due_date_label=f"Due date if invoiced on {dryrun.long_date(on)}", preview_token=draft.token,
        replaces=[v.version for v in draft.replaces], changes=lines,
        open_items=result.open_items, affected_items=result.affected_items, approximate_items=result.approximate_items,
        items=result.items, period_changes=result.period_changes, hours_before=result.hours_before,
        hours_after=result.hours_after, notes=result.notes,
    )

