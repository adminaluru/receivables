"""Clients and assignments (Phase 2, minimal): the parties a company bills or works through, and
which employee is placed with which party, when. Admins and the owner manage them; regular users
never see them.

A party may work through another (parent_party_id), e.g. an end client reached via a prime vendor.
Both must belong to the same company (row scoping makes another company's party "not found"),
and a chain may never loop back on itself. One person may have overlapping assignments.
Nothing is deleted: an assignment ends by getting an end date. Every change is in the activity log.
"""
from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import Assignment, Party, User
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.policies import PolicyRepository
from app.schemas import AssignmentIn, AssignmentOut, PartyIn
from app.services import activity
from app.services.users import get_managed_user

MAX_CHAIN = 10  # a vendor chain longer than this is a data mistake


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


def _unique_name(db: Session, name: str, party: Party | None) -> None:
    other = PartyRepository(db).find_by_name(name)
    if other is not None and (party is None or other.id != party.id):
        raise Conflict(f"There is already a client called {other.name}")


def list_parties(db: Session) -> list[Party]:
    return PartyRepository(db).list()


def create_party(db: Session, actor: User, body: PartyIn) -> Party:
    name, legal_name, address = _clean(body)
    _unique_name(db, name, None)
    _check_parent(db, None, body.parent_party_id)
    party = PartyRepository(db).add(Party(name=name, type=body.type, legal_name=legal_name, address=address,
                                          parent_party_id=body.parent_party_id))
    activity.record(actor.id, "party_created", party_id=party.id)
    return party


def update_party(db: Session, actor: User, party_id: int, body: PartyIn) -> Party:
    party = _party(db, party_id)
    name, legal_name, address = _clean(body)
    _unique_name(db, name, party)
    _check_parent(db, party, body.parent_party_id)
    party.name, party.type, party.legal_name, party.address = name, body.type, legal_name, address
    party.parent_party_id = body.parent_party_id
    PartyRepository(db).save(party)
    activity.record(actor.id, "party_updated", party_id=party.id)
    return party


def _out(assignment: Assignment, user: User, party: Party) -> AssignmentOut:
    return AssignmentOut(id=assignment.id, user_id=user.id, user_name=user.full_name, user_email=user.email,
                         party_id=party.id, party_name=party.name, start_date=assignment.start_date,
                         end_date=assignment.end_date)


def list_assignments(db: Session) -> list[AssignmentOut]:
    return [_out(*row) for row in AssignmentRepository(db).list_with_names()]


def _parts(db: Session, body: AssignmentIn) -> tuple[User, Party]:
    """The employee (a regular user of this company) and the party, or "not found"."""
    return get_managed_user(db, body.user_id), _party(db, body.party_id)


def create_assignment(db: Session, actor: User, body: AssignmentIn) -> AssignmentOut:
    user, party = _parts(db, body)
    assignment = AssignmentRepository(db).add(Assignment(user_id=user.id, party_id=party.id,
                                                         start_date=body.start_date, end_date=body.end_date))
    activity.record(actor.id, "assignment_created", assignment_id=assignment.id, target_user_id=user.id)
    return _out(assignment, user, party)


def update_assignment(db: Session, actor: User, assignment_id: int, body: AssignmentIn) -> AssignmentOut:
    repo = AssignmentRepository(db)
    assignment = repo.get(assignment_id)
    if assignment is None:
        raise NotFound("Assignment not found")
    user, party = _parts(db, body)
    moved = (user.id, party.id) != (assignment.user_id, assignment.party_id)
    if moved and PolicyRepository(db).assignment_has_versions(assignment.id):
        raise Conflict("This assignment has its own policy history, so its person and client can't change. "
                       "End it and add a new assignment instead.")
    assignment.user_id, assignment.party_id = user.id, party.id
    assignment.start_date, assignment.end_date = body.start_date, body.end_date
    repo.save(assignment)
    activity.record(actor.id, "assignment_updated", assignment_id=assignment.id, target_user_id=user.id)
    return _out(assignment, user, party)
