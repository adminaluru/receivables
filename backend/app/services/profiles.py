"""Employee profiles: who the employee is, their role and responsibilities, and the client they
work for. Admins maintain the role and client details (audited, like other account edits); the
employee maintains their own contact details."""
from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import AuditAction, EmployeeProfile, Role, User
from app.permissions import Perm, authorize
from app.repositories.profiles import ProfileRepository
from app.repositories.users import UserRepository
from app.schemas import EmployeeProfileOut, ProfileAssignmentIn, ProfilePersonalIn
from app.services import audit

_PERSONAL = tuple(ProfilePersonalIn.model_fields)
_ASSIGNMENT = tuple(ProfileAssignmentIn.model_fields)


def _out(user: User, profile: EmployeeProfile | None) -> EmployeeProfileOut:
    values = {f: getattr(profile, f) for f in (*_PERSONAL, *_ASSIGNMENT)} if profile else {}
    return EmployeeProfileOut(
        **values, user_id=user.id, email=user.email, full_name=user.full_name, role=user.role,
        updated_at=profile.updated_at if profile else None,
    )


def _clean(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _user(db: Session, user_id: int) -> User:
    user = UserRepository(db).get(user_id)
    if user is None:
        raise NotFound("User not found")
    return user


def my_profile(db: Session, user: User) -> EmployeeProfileOut:
    return _out(user, ProfileRepository(db).get(user.id))


def update_my_contact(db: Session, user: User, body: ProfilePersonalIn) -> EmployeeProfileOut:
    repo = ProfileRepository(db)
    profile = repo.get_or_new(user.id)
    for field in _PERSONAL:
        setattr(profile, field, _clean(getattr(body, field)))
    repo.save()
    return _out(user, profile)


def profile_for_admin(db: Session, viewer: User, user_id: int) -> EmployeeProfileOut:
    """Any account's profile, except that only the super admin can see the super admin's."""
    user = _user(db, user_id)
    if user.role == Role.SUPER_ADMIN and viewer.role != Role.SUPER_ADMIN:
        raise NotFound("User not found")
    return _out(user, ProfileRepository(db).get(user.id))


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
    profile = repo.get_or_new(target.id)
    changes = audit.diff(**{f: (getattr(profile, f), _clean(getattr(body, f))) for f in _ASSIGNMENT})
    if changes:
        for field in _ASSIGNMENT:
            setattr(profile, field, _clean(getattr(body, field)))
        audit.record(db, actor, AuditAction.EDITED, target, {f"profile.{k}": v for k, v in changes.items()})
        repo.save()
    return _out(target, profile)
