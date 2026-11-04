"""Data access for party contacts, default recipients and the internal BCC list. The only module
that queries party_contacts, party_recipient_defaults and company_internal_bcc."""
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import CompanyInternalBcc, PartyContact, PartyRecipientDefault, User


class ContactRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, contact_id: int) -> PartyContact | None:
        return self.db.get(PartyContact, contact_id)

    def for_party(self, party_id: int) -> list[PartyContact]:
        """Active first, then by name."""
        return list(self.db.scalars(select(PartyContact).where(PartyContact.party_id == party_id)
                                    .order_by(PartyContact.active.desc(), func.lower(PartyContact.name), PartyContact.id)))

    def find_by_email(self, party_id: int, email: str) -> PartyContact | None:
        return self.db.scalar(select(PartyContact).where(PartyContact.party_id == party_id,
                                                         PartyContact.email == email.lower()))

    def client_emails(self) -> set[str]:
        """Every client contact's email in the company (any party, active or not), lower case."""
        return set(self.db.scalars(select(PartyContact.email).where(PartyContact.email.is_not(None))))

    def add(self, contact: PartyContact) -> PartyContact:
        """Stages the row; the caller commits."""
        self.db.add(contact)
        self.db.flush()
        return contact

    # ---------------------------------------------------------------- default recipients
    def defaults(self, party_id: int) -> list[PartyRecipientDefault]:
        return list(self.db.scalars(select(PartyRecipientDefault).where(PartyRecipientDefault.party_id == party_id)
                                    .order_by(PartyRecipientDefault.id)))

    def replace_defaults(self, party_id: int, rows: list[PartyRecipientDefault]) -> None:
        """Stages the new set in place of the old; the caller commits."""
        self.db.execute(delete(PartyRecipientDefault).where(PartyRecipientDefault.party_id == party_id))
        self.db.add_all(rows)
        self.db.flush()

    def add_defaults(self, rows: list[PartyRecipientDefault]) -> None:
        """Stages rows next to the party's existing defaults; the caller commits."""
        self.db.add_all(rows)
        self.db.flush()

    def drop_contact_from_defaults(self, contact_id: int) -> None:
        self.db.execute(delete(PartyRecipientDefault).where(PartyRecipientDefault.contact_id == contact_id))

    # ---------------------------------------------------------------- internal BCC
    def internal_bcc(self) -> list[User]:
        return list(self.db.scalars(select(User).join(CompanyInternalBcc, CompanyInternalBcc.user_id == User.id)
                                    .order_by(func.lower(User.email))))

    def replace_internal_bcc(self, users: list[User]) -> None:
        """Stages the new list in place of the old; the caller commits."""
        self.db.execute(delete(CompanyInternalBcc))
        self.db.add_all([CompanyInternalBcc(user_id=u.id) for u in users])
        self.db.flush()

    def save(self) -> None:
        self.db.commit()
