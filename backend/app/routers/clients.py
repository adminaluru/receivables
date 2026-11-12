"""HTTP layer for clients (parties), their contacts, default recipients and client email,
assignments and the time entries assigned to them: admins and the owner only."""
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Party, PartyContact, User
from app.schemas import (
    AssignmentIn, AssignmentOut, BillRateIn, BillRateOut, ClientEmailCreate, ClientEmailEdit, ClientEmailOut, ContactIn,
    ContactOut, InternalBccIn, InternalBccOut, PartyIn, PartyOut, ProfileClientsConfirm, ProfileClientsPreview,
    ProfileClientsResult, RecipientDefaultsIn, RecipientDefaultsOut, TimeEntryAdminOut, TimeEntryEdit,
    UnassignedEntryOut, WaitingMessageOut,
)
from app.security import require_admin
from app.services import client_emails, clients, contacts, daily_messages, profile_clients, time_entries

router = APIRouter(prefix="/api/admin", tags=["clients"], dependencies=[Depends(require_admin)])


@router.get("/parties", response_model=list[PartyOut])
def list_parties(db: Session = Depends(get_db)) -> list[Party]:
    return clients.list_parties(db)


@router.post("/parties", response_model=PartyOut, status_code=status.HTTP_201_CREATED)
def create_party(body: PartyIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> Party:
    return clients.create_party(db, admin, body)


@router.put("/parties/{party_id}", response_model=PartyOut)
def update_party(party_id: int, body: PartyIn, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)) -> Party:
    return clients.update_party(db, admin, party_id, body)


@router.get("/parties/{party_id}/contacts", response_model=list[ContactOut])
def list_contacts(party_id: int, db: Session = Depends(get_db)) -> list[PartyContact]:
    return contacts.list_contacts(db, party_id)


@router.post("/parties/{party_id}/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
def add_contact(party_id: int, body: ContactIn, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)) -> PartyContact:
    return contacts.add_contact(db, admin, party_id, body)


@router.put("/contacts/{contact_id}", response_model=ContactOut)
def update_contact(contact_id: int, body: ContactIn, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)) -> PartyContact:
    """Edit or (de)activate a contact; a deactivated one drops out of the default recipients."""
    return contacts.update_contact(db, admin, contact_id, body)


@router.get("/parties/{party_id}/recipients", response_model=RecipientDefaultsOut)
def recipient_defaults(party_id: int, db: Session = Depends(get_db)) -> RecipientDefaultsOut:
    return contacts.recipient_defaults(db, party_id)


@router.put("/parties/{party_id}/recipients", response_model=RecipientDefaultsOut)
def set_recipient_defaults(party_id: int, body: RecipientDefaultsIn, admin: User = Depends(require_admin),
                           db: Session = Depends(get_db)) -> RecipientDefaultsOut:
    """Default To and CC per message type (the whole set). BCC is the internal list."""
    return contacts.set_recipient_defaults(db, admin, party_id, body)


@router.get("/internal-bcc", response_model=InternalBccOut)
def internal_bcc(db: Session = Depends(get_db)) -> InternalBccOut:
    return contacts.internal_bcc(db)


@router.put("/internal-bcc", response_model=InternalBccOut)
def set_internal_bcc(body: InternalBccIn, admin: User = Depends(require_admin),
                     db: Session = Depends(get_db)) -> InternalBccOut:
    """Staff copied in BCC on client-facing email: company accounts only, never a client contact."""
    return contacts.set_internal_bcc(db, admin, body)


@router.get("/parties/{party_id}/emails", response_model=list[ClientEmailOut])
def list_client_emails(party_id: int, db: Session = Depends(get_db)) -> list[ClientEmailOut]:
    return client_emails.list_for_party(db, party_id)


@router.post("/parties/{party_id}/emails", response_model=ClientEmailOut, status_code=status.HTTP_201_CREATED)
def create_client_email(party_id: int, body: ClientEmailCreate, admin: User = Depends(require_admin),
                        db: Session = Depends(get_db)) -> ClientEmailOut:
    """A draft addressed with the party's defaults for the message type."""
    return client_emails.create_draft(db, admin, party_id, body)


@router.put("/client-emails/{email_id}", response_model=ClientEmailOut)
def edit_client_email(email_id: int, body: ClientEmailEdit, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> ClientEmailOut:
    """Edit a draft's To, CC, BCC, subject and body. A client contact is refused in BCC."""
    return client_emails.edit_draft(db, admin, email_id, body)


@router.get("/parties/{party_id}/waiting-emails", response_model=list[WaitingMessageOut])
def list_waiting_emails(party_id: int, db: Session = Depends(get_db)) -> list[WaitingMessageOut]:
    """The app's own client emails waiting for the client's daily send (P6-18)."""
    return daily_messages.list_for_party(db, party_id)


@router.post("/waiting-emails/{item_id}/cancel", response_model=WaitingMessageOut)
def cancel_waiting_email(item_id: int, admin: User = Depends(require_admin),
                         db: Session = Depends(get_db)) -> WaitingMessageOut:
    """Cancel one waiting email (audited). A cancelled approval reminder skips that one only."""
    return daily_messages.cancel(db, admin, item_id)


@router.post("/client-emails/{email_id}/send", response_model=ClientEmailOut)
def send_client_email(email_id: int, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> ClientEmailOut:
    return client_emails.send(db, admin, email_id)


@router.post("/profile-clients/preview", response_model=ProfileClientsPreview)
def preview_profile_clients(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> ProfileClientsPreview:
    """What converting the profiles' client details would create. Saves nothing."""
    return profile_clients.preview(db, admin)


@router.post("/profile-clients/confirm", response_model=ProfileClientsResult)
def confirm_profile_clients(body: ProfileClientsConfirm, admin: User = Depends(require_admin),
                            db: Session = Depends(get_db)) -> ProfileClientsResult:
    """Create what the preview showed (one time; audited). The profile client fields become read-only."""
    return profile_clients.confirm(db, admin, body.preview_token)


@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(db: Session = Depends(get_db)) -> list[AssignmentOut]:
    return clients.list_assignments(db)


@router.post("/assignments", response_model=AssignmentOut, status_code=status.HTTP_201_CREATED)
def create_assignment(body: AssignmentIn, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> AssignmentOut:
    return clients.create_assignment(db, admin, body)


@router.put("/assignments/{assignment_id}", response_model=AssignmentOut)
def update_assignment(assignment_id: int, body: AssignmentIn, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> AssignmentOut:
    return clients.update_assignment(db, admin, assignment_id, body)


@router.get("/assignments/{assignment_id}/bill-rates", response_model=list[BillRateOut])
def list_bill_rates(assignment_id: int, db: Session = Depends(get_db)) -> list[BillRateOut]:
    """The assignment's bill-rate history, newest first. Admins and the owner only."""
    return clients.bill_rates(db, assignment_id)


@router.post("/assignments/{assignment_id}/bill-rates", response_model=list[BillRateOut],
             status_code=status.HTTP_201_CREATED)
def add_bill_rate(assignment_id: int, body: BillRateIn, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)) -> list[BillRateOut]:
    """Add a dated rate (a same-date row replaces the earlier one; both kept). Audited."""
    return clients.add_bill_rate(db, admin, assignment_id, body)


@router.get("/time-entries/unassigned", response_model=list[UnassignedEntryOut])
def unassigned_time_entries(admin: User = Depends(require_admin),
                            db: Session = Depends(get_db)) -> list[UnassignedEntryOut]:
    """Hours without a client: work entries since the company's cutoff date with no assignment."""
    return time_entries.unassigned(db, admin)


@router.patch("/time-entries/{entry_id}", response_model=TimeEntryAdminOut)
def edit_time_entry(entry_id: int, body: TimeEntryEdit, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)) -> TimeEntryAdminOut:
    """Set an entry's assignment and/or billable override. Changes billing, never pay; audited."""
    return time_entries.edit(db, admin, entry_id, body)
