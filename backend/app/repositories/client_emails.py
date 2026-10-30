"""Data access for client-facing emails. The only module that queries client_emails and
client_email_actions."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ClientEmail


class ClientEmailRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, email_id: int) -> ClientEmail | None:
        return self.db.get(ClientEmail, email_id)

    def for_party(self, party_id: int) -> list[ClientEmail]:
        """Newest first."""
        return list(self.db.scalars(select(ClientEmail).where(ClientEmail.party_id == party_id)
                                    .order_by(ClientEmail.id.desc())))

    def add(self, email: ClientEmail) -> ClientEmail:
        self.db.add(email)
        self.db.commit()
        self.db.refresh(email)
        return email

    def save(self, email: ClientEmail) -> None:
        self.db.commit()
        self.db.refresh(email)
