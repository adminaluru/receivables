"""Admin corrections to time entries that change billing, never pay (Phase 3 Step 1).

* Hours without a client: from the company's cutoff date, work entries need an assignment or
  "Internal". Work entries with hours and neither, on days the person had an assignment, are
  listed here for an admin to assign (or mark internal). Days before the cutoff are never listed.
* An admin may set an entry's assignment and its billable override, also on submitted and
  approved entries: pay uses each day's total, frozen at submission, so neither changes it (D-18).
  The assignment must be the person's own and active that day. Every change is audited.
"""
from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import AuditAction, Company, TimeEntry, User
from app.repositories.companies import CompanyRepository
from app.repositories.parties import AssignmentRepository
from app.repositories.timesheets import TimesheetRepository
from app.repositories.users import UserRepository
from app.schemas import MyAssignmentOut, TimeEntryAdminOut, TimeEntryEdit, UnassignedEntryOut
from app.services import audit
from app.services.timesheets import active_on, entry_out


def _company(db: Session, admin: User) -> Company:
    company = CompanyRepository(db).get(admin.company_id)
    if company is None:
        raise NotFound("Company not found")
    return company


def unassigned(db: Session, admin: User) -> list[UnassignedEntryOut]:
    """Work entries since the cutoff date with no client, oldest first, each with the assignments
    the person had that day."""
    rows = TimesheetRepository(db).unassigned_work_since(_company(db, admin).assignment_cutoff_date)
    assignments = AssignmentRepository(db).list_for_users(sorted({u.id for _, u in rows}))
    out = []
    for e, u in rows:
        choices = [MyAssignmentOut(id=a.id, client_name=p.name, start_date=a.start_date, end_date=a.end_date)
                   for a, p in assignments if a.user_id == u.id and active_on(a, e.work_date)]
        out.append(UnassignedEntryOut(id=e.id, user_id=u.id, user_name=u.full_name, user_email=u.email,
                                      work_date=e.work_date, minutes=e.minutes, note=e.note,
                                      submitted=e.submission_id is not None, choices=choices))
    return out


def _out(e: TimeEntry, clients: dict[int, str]) -> TimeEntryAdminOut:
    return TimeEntryAdminOut(**entry_out(e, clients).model_dump(), user_id=e.user_id, submission_id=e.submission_id)


def edit(db: Session, admin: User, entry_id: int, body: TimeEntryEdit) -> TimeEntryAdminOut:
    """Set the entry's assignment and/or billable override (only the fields sent). Audited;
    sending the current values changes nothing and records nothing."""
    repo = TimesheetRepository(db)
    entry = repo.get_entry(entry_id)
    employee = UserRepository(db).get(entry.user_id) if entry else None
    if entry is None or employee is None:
        raise NotFound("Time entry not found")
    own = {a.id: (a, p.name) for a, p in AssignmentRepository(db).list_for_users([employee.id])}
    clients = {aid: name for aid, (_, name) in own.items()}

    def label(assignment_id: int | None, internal: bool) -> str:
        if assignment_id is not None:
            return clients.get(assignment_id, "Assignment")
        return "Internal" if internal else "Not assigned"

    changes: dict[str, dict[str, object]] = {}
    to_internal = body.assignment_id is None
    if "assignment_id" in body.model_fields_set and (body.assignment_id, to_internal) != (
            entry.assignment_id, entry.internal):
        if body.assignment_id is not None:
            found = own.get(body.assignment_id)
            if found is None:
                raise InvalidInput("Pick one of this person's assignments")
            if not active_on(found[0], entry.work_date):
                raise InvalidInput(f"The assignment with {found[1]} isn't active on {entry.work_date}")
        if repo.slot_taken(entry, body.assignment_id):
            raise Conflict("This person already has a line of the same type for that client on that day. "
                           "Ask them to combine the two lines")
        changes["assignment"] = {"from": label(entry.assignment_id, entry.internal),
                                 "to": label(body.assignment_id, to_internal)}
        entry.assignment_id, entry.internal = body.assignment_id, to_internal
    if "billable_override" in body.model_fields_set and body.billable_override != entry.billable_override:
        changes["billable_override"] = {"from": entry.billable_override, "to": body.billable_override}
        entry.billable_override = body.billable_override

    if changes:
        action = (AuditAction.TIME_ENTRY_ASSIGNED if "assignment" in changes
                  else AuditAction.TIME_ENTRY_BILLABLE_SET)
        audit.record(db, admin, action, employee,
                     {"entry_id": entry.id, "work_date": entry.work_date.isoformat(), **changes})
        repo.save(entry)
    return _out(entry, clients)
