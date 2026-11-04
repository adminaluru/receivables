"""The one-time helper that turns the employee profiles' client details into clients, contacts and
assignments (Phase 3 Step 3).

Preview: from every profile that names a client, what confirming would create. A client is matched
by name (ignoring case), a contact by email within the client. The client manager becomes a contact
that can approve; one with no email is added inactive ("needs an email"). An employee with no
assignment at that client gets one from the profile's assignment dates (engagement type not set,
for an admin to fill in); with no start date they are listed as skipped. A new client whose name
is very like an existing one (services/clients.similar_names) carries a "looks like" warning; only
the same name ignoring case is merged. The preview saves nothing.

Confirm: an admin sends back the preview's token (refused if the profiles or clients changed
since), everything is created in one transaction with one audit entry, and the company is marked
converted. From then on the profile's client fields are read-only (services/profiles.py).
"""
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.errors import Conflict, NotFound
from app.models import Assignment, AuditAction, Company, Party, PartyContact, PartyType, User
from app.repositories.companies import CompanyRepository
from app.repositories.contacts import ContactRepository
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.profiles import ProfileRepository
from app.schemas import (
    ProfileClientAssignment, ProfileClientContact, ProfileClientParty, ProfileClientSkipped, ProfileClientsPreview,
    ProfileClientsResult,
)
from app.services import activity, audit
from app.services.clients import similar_names
from app.services.contacts import normalise

ALREADY_DONE = "The profiles' client details have already been converted"
STALE = "The profiles or clients changed since the preview. Preview again before confirming"
MANAGER_ROLE = "Client manager"


@dataclass
class _Plan:
    parties: dict[str, ProfileClientParty] = field(default_factory=dict)        # by lower-case name
    contacts: dict[tuple[str, str], ProfileClientContact] = field(default_factory=dict)
    assignments: list[ProfileClientAssignment] = field(default_factory=list)
    skipped: list[ProfileClientSkipped] = field(default_factory=list)
    party_ids: dict[str, int] = field(default_factory=dict)                      # existing parties
    contact_ids: dict[tuple[str, str], int] = field(default_factory=dict)        # existing contacts to flag

    def preview(self, converted_at: datetime | None) -> ProfileClientsPreview:
        body = {"parties": list(self.parties.values()), "contacts": list(self.contacts.values()),
                "assignments": self.assignments, "skipped": self.skipped}
        digest = json.dumps({k: [x.model_dump(mode="json") for x in v] for k, v in body.items()}, sort_keys=True)
        return ProfileClientsPreview(converted_at=converted_at, **body,
                                     preview_token=hashlib.sha256(digest.encode()).hexdigest()[:32])


def _company(db: Session, company_id: int) -> Company:
    company = CompanyRepository(db).get(company_id)
    if company is None:
        raise NotFound("Company not found")
    return company


def _plan(db: Session) -> _Plan:
    plan = _Plan()
    existing = {p.name.lower(): p for p in PartyRepository(db).list()}
    names = [p.name for p in existing.values()]
    profiles = ProfileRepository(db).with_client_details()
    placed = {(a.user_id, a.party_id) for a, _ in AssignmentRepository(db).list_for_users([u.id for _, u in profiles])}
    contacts = ContactRepository(db)
    planned: set[tuple[int, str]] = set()
    for profile, user in profiles:
        client = profile.client_name.strip()
        key = client.lower()
        party = existing.get(key)
        if key not in plan.parties:
            plan.parties[key] = ProfileClientParty(name=party.name if party else client,
                                                   address=party.address if party else profile.client_address.strip(),
                                                   new=party is None,
                                                   looks_like=[] if party else similar_names(client, names))
            if party is not None:
                plan.party_ids[key] = party.id
        party_name = plan.parties[key].name

        email = normalise(profile.client_manager_email) or None
        name = profile.client_manager_name.strip() or (email or "")
        if name:
            ckey = (key, email or f"name:{name.lower()}")
            found = contacts.find_by_email(party.id, email) if party is not None and email else None
            if ckey not in plan.contacts and not (found is not None and found.can_approve):
                plan.contacts[ckey] = ProfileClientContact(
                    party_name=party_name, name=found.name if found else name, email=email,
                    phone=found.phone if found else profile.client_manager_phone, new=found is None,
                    needs_email=email is None, sets_can_approve=True)
                if found is not None:
                    plan.contact_ids[ckey] = found.id

        who = user.full_name or user.email
        if (party is not None and (user.id, party.id) in placed) or (user.id, key) in planned:
            continue
        if profile.assignment_start is None:
            plan.skipped.append(ProfileClientSkipped(
                user_name=who, reason=f"No assignment start date on the profile: add the assignment at {party_name} "
                                      "on the Clients page"))
        elif profile.assignment_end is not None and profile.assignment_end < profile.assignment_start:
            plan.skipped.append(ProfileClientSkipped(
                user_name=who, reason="The profile's assignment ends before it starts: add it on the Clients page"))
        else:
            planned.add((user.id, key))
            plan.assignments.append(ProfileClientAssignment(
                user_id=user.id, user_name=who, party_name=party_name, start_date=profile.assignment_start,
                end_date=profile.assignment_end, project_name=profile.client_project.strip()[:200]))
    return plan


def preview(db: Session, actor: User) -> ProfileClientsPreview:
    """What confirming would do. Saves nothing."""
    return _plan(db).preview(_company(db, actor.company_id).profile_clients_converted_at)


def confirm(db: Session, actor: User, token: str) -> ProfileClientsResult:
    company = _company(db, actor.company_id)
    if company.profile_clients_converted_at is not None:
        raise Conflict(ALREADY_DONE)
    plan = _plan(db)
    shown = plan.preview(None)
    if token != shown.preview_token:
        raise Conflict(STALE)

    parties = PartyRepository(db)
    ids = dict(plan.party_ids)
    for key, p in plan.parties.items():
        if p.new:
            ids[key] = parties.stage(Party(name=p.name, type=PartyType.CLIENT, address=p.address)).id
    contacts = ContactRepository(db)
    flagged = 0
    for ckey, c in plan.contacts.items():
        if c.new:
            contacts.add(PartyContact(party_id=ids[ckey[0]], name=c.name, email=c.email, role=MANAGER_ROLE,
                                      phone=c.phone, can_approve=True, is_escalation=False, active=c.email is not None))
        else:
            existing = contacts.get(plan.contact_ids[ckey])
            assert existing is not None
            existing.can_approve = True
            flagged += 1
    assignments = AssignmentRepository(db)
    for a in plan.assignments:
        assignments.stage(Assignment(user_id=a.user_id, party_id=ids[a.party_name.lower()], start_date=a.start_date,
                                     end_date=a.end_date, engagement_type=None, project_name=a.project_name))

    now = datetime.now(timezone.utc)
    company.profile_clients_converted_at = now
    result = ProfileClientsResult(
        converted_at=now, parties_created=sum(p.new for p in plan.parties.values()),
        contacts_created=sum(c.new for c in plan.contacts.values()), contacts_marked_can_approve=flagged,
        assignments_created=len(plan.assignments))
    audit.record_policy(db, actor, AuditAction.PROFILE_CLIENTS_CONVERTED, "Profile client details", None, {
        **result.model_dump(mode="json", exclude={"converted_at"}),
        "parties": [p.name for p in plan.parties.values() if p.new],
        "contacts": [f"{c.name} <{c.email or 'no email'}> at {c.party_name}" for c in plan.contacts.values()],
        "assignments": [f"{a.user_name} at {a.party_name} from {a.start_date.isoformat()}" for a in plan.assignments],
        "skipped": [f"{s.user_name}: {s.reason}" for s in plan.skipped],
    })
    db.commit()
    activity.record(actor.id, "profile_clients_converted", assignments=result.assignments_created)
    return result
