"""Client contacts, default recipients and the internal BCC list (Phase 3 Step 3, P3-16).

Contacts are party data, not policy: name, email, role and phone, plus two flags. "Can approve"
replaces the retired authorised_approvers policy field; the escalation contact is copied in on a
reminder once escalation_after_days pass without action (`reminder_recipients`). Contacts are never
deleted: a deactivated contact drops out of the default recipients. A contact with no email (an
approver carried over from the old policy field) stays inactive until one is added.

Default recipients: per party and message type, To and CC, chosen from the party's active contacts.
BCC is never a client contact: it is the company's internal list, staff accounts only, copied on
every client-facing email. Admins and the owner manage all of it; every change is in the activity log.
"""
from datetime import date

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import Party, PartyContact, PartyRecipientDefault, RecipientSlot, User
from app.repositories.contacts import ContactRepository
from app.repositories.parties import PartyRepository
from app.repositories.users import UserRepository
from app.schemas import ContactIn, InternalBccIn, InternalBccOut, RecipientDefaultsIn, RecipientDefaultsOut, RecipientLine
from app.services import activity

STAFF_ONLY = "BCC is for your own staff only"


def _party(db: Session, party_id: int) -> Party:
    party = PartyRepository(db).get(party_id)
    if party is None:
        raise NotFound("Client not found")
    return party


def _contact(db: Session, contact_id: int) -> PartyContact:
    contact = ContactRepository(db).get(contact_id)
    if contact is None:
        raise NotFound("Contact not found")
    return contact


def normalise(email: str) -> str:
    return email.strip().lower()


# ---------------------------------------------------------------- contacts
def list_contacts(db: Session, party_id: int) -> list[PartyContact]:
    _party(db, party_id)
    return ContactRepository(db).for_party(party_id)


def _apply(db: Session, contact: PartyContact, body: ContactIn) -> None:
    """Checks and copies the fields. An email is unique within the party and can't be one of the
    company's staff on the internal BCC list (a client contact is never copied in BCC)."""
    repo = ContactRepository(db)
    name = body.name.strip()
    if not name:
        raise InvalidInput("Enter the contact's name")
    email = normalise(body.email) or None
    if body.active and email is None:
        raise InvalidInput("Add an email to make this contact active")
    if email is not None:
        same = repo.find_by_email(contact.party_id, email)
        if same is not None and same.id != contact.id:
            raise Conflict(f"{same.name} already has the email {email}")
        if email in {u.email.lower() for u in repo.internal_bcc()}:
            raise InvalidInput(f"{email} is on your internal BCC list, so it can't be a client contact")
    contact.name, contact.email, contact.role = name, email, body.role.strip()
    contact.phone, contact.can_approve, contact.is_escalation = body.phone, body.can_approve, body.is_escalation
    contact.active = body.active
    if not contact.active and contact.id is not None:
        repo.drop_contact_from_defaults(contact.id)


def stage_contact(db: Session, party_id: int, body: ContactIn) -> PartyContact:
    """Check and stage a new contact; the caller commits (or rolls back)."""
    _party(db, party_id)
    contact = PartyContact(party_id=party_id)
    _apply(db, contact, body)
    return ContactRepository(db).add(contact)


def add_contact(db: Session, actor: User, party_id: int, body: ContactIn) -> PartyContact:
    contact = stage_contact(db, party_id, body)
    ContactRepository(db).save()
    activity.record(actor.id, "contact_added", party_id=party_id, contact_id=contact.id)
    return contact


def update_contact(db: Session, actor: User, contact_id: int, body: ContactIn) -> PartyContact:
    """Edit or (de)activate a contact. Deactivating takes it off the default recipients."""
    contact = _contact(db, contact_id)
    _apply(db, contact, body)
    ContactRepository(db).save()
    activity.record(actor.id, "contact_updated", party_id=contact.party_id, contact_id=contact.id)
    return contact


# ---------------------------------------------------------------- default recipients
def _internal_bcc_emails(db: Session) -> list[str]:
    return [u.email for u in ContactRepository(db).internal_bcc() if u.is_active]


def recipient_defaults(db: Session, party_id: int) -> RecipientDefaultsOut:
    _party(db, party_id)
    lines: dict[str, RecipientLine] = {}
    for row in ContactRepository(db).defaults(party_id):
        line = lines.setdefault(row.message_type, RecipientLine())
        (line.to if row.slot == RecipientSlot.TO else line.cc).append(row.contact_id)
    return RecipientDefaultsOut(defaults=lines, internal_bcc=_internal_bcc_emails(db))


def set_recipient_defaults(db: Session, actor: User, party_id: int, body: RecipientDefaultsIn) -> RecipientDefaultsOut:
    """Replace the party's whole set. Each contact must be one of its active contacts with an email,
    and on To or CC, not both. BCC is not set here: it is the internal list."""
    _party(db, party_id)
    repo = ContactRepository(db)
    usable = {c.id: c for c in repo.for_party(party_id) if c.active and c.email}
    rows: list[PartyRecipientDefault] = []
    for message_type, line in body.defaults.items():
        if set(line.to) & set(line.cc):
            raise InvalidInput("A contact can be on To or CC, not both")
        for slot, ids in ((RecipientSlot.TO, line.to), (RecipientSlot.CC, line.cc)):
            for contact_id in dict.fromkeys(ids):
                if contact_id not in usable:
                    raise InvalidInput("Pick active contacts of this client that have an email")
                rows.append(PartyRecipientDefault(party_id=party_id, message_type=message_type,
                                                  contact_id=contact_id, slot=slot))
    repo.replace_defaults(party_id, rows)
    repo.save()
    activity.record(actor.id, "recipient_defaults_set", party_id=party_id)
    return recipient_defaults(db, party_id)


def stage_added_defaults(db: Session, contact: PartyContact, slots: dict[str, str]) -> None:
    """Add one contact to its party's default recipients ({message type: "to" | "cc"}), keeping
    every default already there. The contact must be active with an email. The caller commits."""
    if not slots:
        return
    if not (contact.active and contact.email):
        raise InvalidInput("Only an active contact with an email can be a default recipient")
    repo = ContactRepository(db)
    taken = {(r.message_type, r.contact_id) for r in repo.defaults(contact.party_id)}
    repo.add_defaults([PartyRecipientDefault(party_id=contact.party_id, message_type=message_type, contact_id=contact.id,
                                             slot=slot)
                       for message_type, slot in slots.items() if (message_type, contact.id) not in taken])


def default_addresses(db: Session, party_id: int, message_type: str) -> tuple[list[str], list[str], list[str]]:
    """(To, CC, BCC) for a new client-facing email: the party's defaults and the internal list."""
    contacts = {c.id: c for c in ContactRepository(db).for_party(party_id) if c.active and c.email}
    to: list[str] = []
    cc: list[str] = []
    for row in ContactRepository(db).defaults(party_id):
        if row.message_type == message_type and row.contact_id in contacts:
            (to if row.slot == RecipientSlot.TO else cc).append(contacts[row.contact_id].email or "")
    return to, cc, _internal_bcc_emails(db)


# ---------------------------------------------------------------- internal BCC
def internal_bcc(db: Session) -> InternalBccOut:
    return InternalBccOut(emails=[u.email for u in ContactRepository(db).internal_bcc()])


def check_bcc(db: Session, emails: list[str]) -> None:
    """Refuse any client contact's address (of any client) in BCC."""
    client = ContactRepository(db).client_emails()
    for email in emails:
        if normalise(email) in client:
            raise InvalidInput(f"{email} is a client contact. {STAFF_ONLY}")


def set_internal_bcc(db: Session, actor: User, body: InternalBccIn) -> InternalBccOut:
    """Replace the list. Each address must be an active account of this company and never a client
    contact."""
    emails = list(dict.fromkeys(normalise(e) for e in body.emails))
    check_bcc(db, emails)
    users: list[User] = []
    for email in emails:
        user = UserRepository(db).get_by_email(email)
        if user is None or not user.is_active:
            raise InvalidInput(f"{email} isn't an active account of your company. {STAFF_ONLY}")
        users.append(user)
    repo = ContactRepository(db)
    repo.replace_internal_bcc(users)
    repo.save()
    activity.record(actor.id, "internal_bcc_set", count=len(users))
    return internal_bcc(db)


# ---------------------------------------------------------------- reminders (used by approvals, Step 5)
def reminder_recipients(to: list[str], escalation: list[str], first_sent_on: date | None, today: date,
                        escalation_after_days: int) -> tuple[list[str], list[str]]:
    """(To, CC) of an approval reminder. The first one (nothing sent yet) goes To only. Once
    `escalation_after_days` have passed since the first without action, the escalation contacts
    are copied in (unless already on To)."""
    if first_sent_on is None or (today - first_sent_on).days < escalation_after_days:
        return list(to), []
    on_to = {normalise(e) for e in to}
    return list(to), [e for e in escalation if normalise(e) not in on_to]

