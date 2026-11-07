"""Employee profiles: who the employee is, their role and responsibilities, and the client they
work for. Admins maintain the role and client details (audited, like other account edits); the
employee maintains their own contact details.

Once the company has converted the profiles' client details into clients, contacts and assignments
(services/profile_clients.py), the client fields are read-only: they are shown from the employee's
assignment (today's, else the latest started, else the next) and its contacts, and changed on the
Clients page."""
from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import AuditAction, EmployeeProfile, Role, User
from app.permissions import Perm, authorize
from app.repositories.companies import CompanyRepository
from app.repositories.contacts import ContactRepository
from app.repositories.parties import AssignmentRepository
from app.repositories.profiles import ProfileRepository
from app.repositories.users import UserRepository
from app.schemas import EmployeeProfileOut, ProfileAssignmentIn, ProfilePersonalIn
from app.services import audit, demo_rules
from app.services.policies import company_today

_PERSONAL = tuple(ProfilePersonalIn.model_fields)
_ASSIGNMENT = tuple(ProfileAssignmentIn.model_fields)
CLIENT_FIELDS = ("client_name", "client_project", "client_address", "client_manager_name", "client_manager_email",
                 "client_manager_phone", "assignment_start", "assignment_end")
READ_ONLY = "Client details now come from the employee's assignment: change them on the Clients page"


def clients_converted(db: Session, company_id: int) -> bool:
    company = CompanyRepository(db).get(company_id)
    return company is not None and company.profile_clients_converted_at is not None


def _from_assignment(db: Session, user: User) -> dict[str, object]:
    """The client fields as the employee's assignment and its contacts give them. The manager is
    the first active contact that can approve, else the first active one."""
    rows = AssignmentRepository(db).list_for_users([user.id])  # oldest start first
    today = company_today(db, user.company_id)
    current = ([r for r in rows if r[0].start_date <= today and (r[0].end_date is None or r[0].end_date >= today)]
               or [r for r in rows if r[0].start_date <= today])
    picked = current[-1] if current else (rows[0] if rows else None)
    if picked is None:
        return {f: None if f.startswith("assignment_") else "" for f in CLIENT_FIELDS}
    assignment, party = picked
    people = [c for c in ContactRepository(db).for_party(party.id) if c.active]
    manager = next((c for c in people if c.can_approve), people[0] if people else None)
    return {
        "client_name": party.name, "client_project": assignment.project_name, "client_address": party.address,
        "client_manager_name": manager.name if manager else "", "client_manager_email": (manager.email or "") if manager else "",
        "client_manager_phone": manager.phone if manager else "",
        "assignment_start": assignment.start_date, "assignment_end": assignment.end_date,
    }


def _out(db: Session, user: User, profile: EmployeeProfile | None) -> EmployeeProfileOut:
    values = {f: getattr(profile, f) for f in (*_PERSONAL, *_ASSIGNMENT)} if profile else {}
    converted = clients_converted(db, user.company_id)
    if converted:
        values.update(_from_assignment(db, user))
    return EmployeeProfileOut(
        **values, user_id=user.id, email=user.email, full_name=user.full_name, role=user.role,
        updated_at=profile.updated_at if profile else None, client_from_assignment=converted,
    )


def _clean(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _user(db: Session, user_id: int) -> User:
    user = UserRepository(db).get(user_id)
    if user is None:
        raise NotFound("User not found")
    return user


def my_profile(db: Session, user: User) -> EmployeeProfileOut:
    return _out(db, user, ProfileRepository(db).get(user.id))


def update_my_contact(db: Session, user: User, body: ProfilePersonalIn) -> EmployeeProfileOut:
    demo_rules.refuse_for_shared_accounts()
    repo = ProfileRepository(db)
    profile = repo.get_or_new(user)
    for field in _PERSONAL:
        setattr(profile, field, _clean(getattr(body, field)))
    repo.save()
    return _out(db, user, profile)


def profile_for_admin(db: Session, viewer: User, user_id: int) -> EmployeeProfileOut:
    """Any account's profile, except that only the owner can see the owner's."""
    user = _user(db, user_id)
    if user.role == Role.OWNER and viewer.role != Role.OWNER:
        raise NotFound("User not found")
    return _out(db, user, ProfileRepository(db).get(user.id))


def update_assignment(db: Session, actor: User, user_id: int, body: ProfileAssignmentIn) -> EmployeeProfileOut:
    """An admin sets the employee's role, responsibilities and client. Same permission as editing
    the account's name and email; the changed fields go into the audit trail."""
    target = _user(db, user_id)
    authorize(actor, Perm.EDIT, target)
    repo = ProfileRepository(db)
    code = _clean(body.employee_code)
    if target.role == Role.USER and not code:
        raise InvalidInput("Employee ID is required")
    if code and (holder := repo.get_by_employee_code(code)) is not None and holder.user_id != target.id:
        raise Conflict("Another account already has this employee ID")
    fields = _ASSIGNMENT
    if clients_converted(db, target.company_id):
        shown = _from_assignment(db, target)
        # Left blank (as the profile form sends them) or unchanged: fine. Anything else is a change.
        if any(_clean(getattr(body, f)) not in ("", None, shown[f]) for f in CLIENT_FIELDS):
            raise InvalidInput(READ_ONLY)
        fields = tuple(f for f in _ASSIGNMENT if f not in CLIENT_FIELDS)
    profile = repo.get_or_new(target)
    changes = audit.diff(**{f: (getattr(profile, f), _clean(getattr(body, f))) for f in fields})
    if changes:
        for field in fields:
            setattr(profile, field, _clean(getattr(body, field)))
        audit.record(db, actor, AuditAction.EDITED, target, {f"profile.{k}": v for k, v in changes.items()})
        repo.save()
    return _out(db, target, profile)
