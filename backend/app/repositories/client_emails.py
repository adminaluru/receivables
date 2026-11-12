"""Data access for client-facing emails. The only module that queries client_emails and
client_email_actions."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ClientEmail, ClientEmailAction, ClientEmailActionKind, WaitingMessage, WaitingStatus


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

    def _combined_ids(self, related_kind: str, related_id: int) -> list[int]:
        """Emails that carried this record inside a combined daily email (P6-18): the waiting item
        that went out keeps their ids."""
        ids: list[int] = []
        for row in self.db.scalars(select(WaitingMessage.client_email_ids).where(
                WaitingMessage.related_kind == related_kind, WaitingMessage.related_id == related_id,
                WaitingMessage.status == WaitingStatus.SENT)):
            ids.extend(int(i) for i in row or [])
        return ids

    def latest_related(self, related_kind: str, related_id: int) -> ClientEmail | None:
        """The last email sent about this record (e.g. a client approval), a combined one included."""
        return next(iter(self.related(related_kind, related_id)), None)

    def related(self, related_kind: str, related_id: int) -> list[ClientEmail]:
        """Every email about this record, newest first, combined daily emails included."""
        condition = (ClientEmail.related_kind == related_kind) & (ClientEmail.related_id == related_id)
        combined = self._combined_ids(related_kind, related_id)
        if combined:
            condition = condition | ClientEmail.id.in_(combined)
        return list(self.db.scalars(select(ClientEmail).where(condition).order_by(ClientEmail.id.desc())))

    def has_actions(self, email_id: int) -> bool:
        return self.db.scalar(select(ClientEmailAction.id).where(ClientEmailAction.client_email_id == email_id)
                              .limit(1)) is not None

    def replies(self, email_id: int) -> list[ClientEmailAction]:
        """The client's replies recorded on this email, newest first."""
        return list(self.db.scalars(select(ClientEmailAction).where(
            ClientEmailAction.client_email_id == email_id,
            ClientEmailAction.action == ClientEmailActionKind.REPLY_RECORDED).order_by(ClientEmailAction.id.desc())))

    def add_action(self, action: ClientEmailAction) -> None:
        """Stages the row; the caller commits."""
        self.db.add(action)
        self.db.flush()

    def save(self, email: ClientEmail) -> None:
        self.db.commit()
        self.db.refresh(email)
