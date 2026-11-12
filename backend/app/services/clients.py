"""Clients and assignments (Phase 2, minimal): the parties a company bills or works through, and
which employee is placed with which party, when. Admins and the owner manage them; regular users
never see them.

A party may work through another (parent_party_id), e.g. an end client reached via a prime vendor.
Both must belong to the same company (row scoping makes another company's party "not found"),
and a chain may never loop back on itself. One person may have overlapping assignments.
Nothing is deleted: an assignment ends by getting an end date. Every change is in the activity log.

Phase 3 Step 2: every new or edited assignment needs an engagement type (W2 / C2C / 1099; older
ones read "not set" until edited); C2C needs a pay-to sub-vendor. Bill rates are dated rows added
here (services/billing_rates.py), each one audited.

Likely duplicates (`similar_names`): names that match once case, punctuation, spaces and endings
such as Inc or LLC are set aside, or are about 85% alike. Only a warning: the bulk import and the
profile helper show it; nothing is merged on a near match.
"""
import re
from datetime import date
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import Assignment, AssignmentBillRate, AuditAction, EngagementType, Party, PartyType, User
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.policies import PolicyRepository
from app.schemas import AssignmentIn, AssignmentOut, BillRateIn, BillRateOut, PartyIn
from app.services import activity, audit, billing_rates
from app.services.policies import company_today
from app.services.users import get_managed_user
from app.timeutil import as_utc

MAX_CHAIN = 10  # a vendor chain longer than this is a data mistake
SIMILAR = 0.85  # names at least this alike (after name_key) are flagged as likely duplicates
_ENDINGS = {"inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company", "plc", "llp", "lp"}


def name_key(name: str) -> str:
    """A party name reduced for matching: lower case, letters and digits only, company endings dropped."""
    words = re.sub(r"[^a-z0-9]+", " ", name.lower()).split()
    while len(words) > 1 and words[-1] in _ENDINGS:
        words.pop()
    return "".join(words)


def similar_names(name: str, others: list[str]) -> list[str]:
    """The names in `others` that look like the same party as `name` (a warning, never a merge).
    The same name ignoring case is left out: that is an exact match, not a likely one."""
    key = name_key(name)
    return [o for o in others if o.lower() != name.lower()
            and (name_key(o) == key or SequenceMatcher(None, key, name_key(o)).ratio() >= SIMILAR)]


def _party(db: Session, party_id: int) -> Party:
    party = PartyRepository(db).get(party_id)
    if party is None:
        raise NotFound("Client not found")
    return party


def _check_parent(db: Session, party: Party | None, parent_id: int | None) -> None:
    """The parent exists in this company, and following parents from it never reaches `party`."""
    if parent_id is None:
        return
    seen: set[int] = set()
    current: Party | None = _party(db, parent_id)
    while current is not None:
        if party is not None and current.id == party.id:
            raise InvalidInput("A client can't work through itself, directly or through its chain")
        if current.id in seen or len(seen) >= MAX_CHAIN:
            raise InvalidInput(f"A vendor chain can have at most {MAX_CHAIN} links")
        seen.add(current.id)
        current = _party(db, current.parent_party_id) if current.parent_party_id is not None else None


def _clean(body: PartyIn) -> tuple[str, str, str]:
    name = body.name.strip()
    if not name:
        raise InvalidInput("Enter the client's name")
    return name, body.legal_name.strip(), body.address.strip()


def _time_zone(body: PartyIn) -> str | None:
    """The client's own time zone for the daily client emails (P6-18); None = the company's."""
    from app.services.company_settings import valid_time_zone
    zone = (body.time_zone or "").strip()
    if zone and not valid_time_zone(zone):
        raise InvalidInput(f"{zone} is not a time zone: use a name like America/New_York")
    return zone or None


def _unique_name(db: Session, name: str, party: Party | None) -> None:
    other = PartyRepository(db).find_by_name(name)
    if other is not None and (party is None or other.id != party.id):
        raise Conflict(f"There is already a client called {other.name}")


def list_parties(db: Session) -> list[Party]:
    return PartyRepository(db).list()


def stage_party(db: Session, body: PartyIn) -> Party:
    """Check and stage a new party; the caller commits (or rolls back)."""
    name, legal_name, address = _clean(body)
    _unique_name(db, name, None)
    _check_parent(db, None, body.parent_party_id)
    return PartyRepository(db).stage(Party(name=name, type=body.type, legal_name=legal_name, address=address,
                                           parent_party_id=body.parent_party_id, time_zone=_time_zone(body)))


def create_party(db: Session, actor: User, body: PartyIn) -> Party:
    party = stage_party(db, body)
    PartyRepository(db).save(party)
    activity.record(actor.id, "party_created", party_id=party.id)
    return party


def update_party(db: Session, actor: User, party_id: int, body: PartyIn) -> Party:
    party = _party(db, party_id)
    name, legal_name, address = _clean(body)
    _unique_name(db, name, party)
    _check_parent(db, party, body.parent_party_id)
    party.name, party.type, party.legal_name, party.address = name, body.type, legal_name, address
    party.parent_party_id, party.time_zone = body.parent_party_id, _time_zone(body)
    PartyRepository(db).save(party)
    activity.record(actor.id, "party_updated", party_id=party.id)
    return party


def _out(db: Session, assignment: Assignment, user: User, party: Party,
         rates: list[AssignmentBillRate] | None = None) -> AssignmentOut:
    if rates is None:
        rates = AssignmentRepository(db).bill_rates([assignment.id])[assignment.id]
    current = billing_rates.rate_on(rates, company_today(db, assignment.company_id))
    rate = current.rate_cents if current else None
    spread, status = billing_rates.spread(assignment, rate, user)
    pay_to = _party(db, assignment.pay_to_party_id) if assignment.pay_to_party_id is not None else None
    return AssignmentOut(id=assignment.id, user_id=user.id, user_name=user.full_name, user_email=user.email,
                         party_id=party.id, party_name=party.name, start_date=assignment.start_date,
                         end_date=assignment.end_date, engagement_type=assignment.engagement_type,
                         pay_to_party_id=assignment.pay_to_party_id, pay_to_party_name=pay_to.name if pay_to else "",
                         project_name=assignment.project_name,
                         bill_rate_cents=rate, spread_cents=spread, spread_status=status)


def list_assignments(db: Session) -> list[AssignmentOut]:
    repo = AssignmentRepository(db)
    rows = repo.list_with_names()
    rates = repo.bill_rates([a.id for a, _, _ in rows])
    return [_out(db, a, u, p, rates[a.id]) for a, u, p in rows]


def _parts(db: Session, body: AssignmentIn) -> tuple[User, Party, int | None]:
    """The employee (a regular user of this company), the party and the pay-to party, or "not
    found". C2C needs a pay-to sub-vendor; W2 and 1099 have none."""
    pay_to = None
    if body.engagement_type == EngagementType.C2C:
        if body.pay_to_party_id is None:
            raise InvalidInput("A C2C assignment needs the sub-vendor that is paid for the work")
        pay_to = _party(db, body.pay_to_party_id)
        if pay_to.type != PartyType.SUB_VENDOR:
            raise InvalidInput(f"{pay_to.name} isn't a sub-vendor. Pick the sub-vendor that is paid for the work")
    elif body.pay_to_party_id is not None:
        raise InvalidInput("Only a C2C assignment has a pay-to sub-vendor")
    return get_managed_user(db, body.user_id), _party(db, body.party_id), pay_to.id if pay_to else None


def stage_assignment(db: Session, body: AssignmentIn) -> tuple[Assignment, User, Party]:
    """Check and stage a new assignment; the caller commits (or rolls back)."""
    user, party, pay_to = _parts(db, body)
    assignment = Assignment(user_id=user.id, party_id=party.id, start_date=body.start_date, end_date=body.end_date,
                            engagement_type=body.engagement_type, pay_to_party_id=pay_to,
                            project_name=body.project_name.strip())
    AssignmentRepository(db).stage(assignment)
    return assignment, user, party


def create_assignment(db: Session, actor: User, body: AssignmentIn) -> AssignmentOut:
    assignment, user, party = stage_assignment(db, body)
    AssignmentRepository(db).save(assignment)
    activity.record(actor.id, "assignment_created", assignment_id=assignment.id, target_user_id=user.id)
    return _out(db, assignment, user, party)


def update_assignment(db: Session, actor: User, assignment_id: int, body: AssignmentIn) -> AssignmentOut:
    repo = AssignmentRepository(db)
    assignment = repo.get(assignment_id)
    if assignment is None:
        raise NotFound("Assignment not found")
    user, party, pay_to = _parts(db, body)
    moved = (user.id, party.id) != (assignment.user_id, assignment.party_id)
    if moved and PolicyRepository(db).assignment_has_versions(assignment.id):
        raise Conflict("This assignment has its own policy history, so its person and client can't change. "
                       "End it and add a new assignment instead.")
    if moved and repo.bill_rates([assignment.id])[assignment.id]:
        raise Conflict("This assignment has bill rates, so its person and client can't change. "
                       "End it and add a new assignment instead.")
    assignment.user_id, assignment.party_id = user.id, party.id
    assignment.start_date, assignment.end_date = body.start_date, body.end_date
    assignment.engagement_type, assignment.pay_to_party_id = body.engagement_type, pay_to
    assignment.project_name = body.project_name.strip()
    repo.save(assignment)
    activity.record(actor.id, "assignment_updated", assignment_id=assignment.id, target_user_id=user.id)
    return _out(db, assignment, user, party)


# ---------------------------------------------------------------- bill rates
def _assignment(db: Session, assignment_id: int) -> tuple[Assignment, User, Party]:
    found = next((row for row in AssignmentRepository(db).list_with_names() if row[0].id == assignment_id), None)
    if found is None:
        raise NotFound("Assignment not found")
    return found


def _history(db: Session, assignment: Assignment, rows: list[AssignmentBillRate]) -> list[BillRateOut]:
    """Newest first, each with the row it replaces and whether it is in force today."""
    current = billing_rates.rate_on(rows, company_today(db, assignment.company_id))
    replaces = billing_rates.replaced(rows)
    return [BillRateOut(id=r.id, rate_cents=r.rate_cents, effective_from=r.effective_from, reason=r.reason,
                        created_by_email=r.created_by_email, created_at=as_utc(r.created_at), replaces=replaces.get(r.id),
                        in_force=current is not None and current.id == r.id)
            for r in reversed(rows)]


def bill_rates(db: Session, assignment_id: int) -> list[BillRateOut]:
    assignment, _, _ = _assignment(db, assignment_id)
    return _history(db, assignment, AssignmentRepository(db).bill_rates([assignment.id])[assignment.id])


def add_bill_rate(db: Session, actor: User, assignment_id: int, body: BillRateIn) -> list[BillRateOut]:
    """Add a dated rate. A row on a date that already has one replaces it (a correction); both stay
    in the history. Audited, in the same transaction.
    Once invoices exist (Step 7), a rate already used on a submitted invoice can't be replaced for
    those dates: corrections go through the invoice (tracker P3-04a note)."""
    assignment, user, party = _assignment(db, assignment_id)
    rows = AssignmentRepository(db).bill_rates([assignment.id])[assignment.id]
    rate = stage_bill_rate(db, actor, assignment, user, party, body.rate_cents, body.effective_from, body.reason)
    db.commit()
    activity.record(actor.id, "bill_rate_added", assignment_id=assignment.id)
    return _history(db, assignment, rows + [rate])


def stage_bill_rate(db: Session, actor: User, assignment: Assignment, user: User, party: Party, rate_cents: int,
                    effective_from: date, reason: str) -> AssignmentBillRate:
    """Check and stage a dated rate with its audit entry; the caller commits (or rolls back)."""
    reason = reason.strip()
    if not reason:
        raise InvalidInput("Say why the rate is set or changed, e.g. \"Contract signed\"")
    repo = AssignmentRepository(db)
    rows = repo.bill_rates([assignment.id])[assignment.id]
    replaces = next((r for r in reversed(rows) if r.effective_from == effective_from), None)
    rate = AssignmentBillRate(company_id=assignment.company_id, assignment_id=assignment.id, rate_cents=rate_cents,
                              effective_from=effective_from, reason=reason, created_by_id=actor.id,
                              created_by_email=actor.email)
    repo.add_bill_rate(rate)
    audit.record_policy(db, actor, AuditAction.BILL_RATE_ADDED,
                        f"Bill rate: {user.full_name or user.email} at {party.name}", rate.id, {
                            "assignment_id": assignment.id, "rate_cents": rate_cents,
                            "effective_from": effective_from.isoformat(), "reason": reason,
                            "replaces_rate_cents": replaces.rate_cents if replaces else None})
    return rate
