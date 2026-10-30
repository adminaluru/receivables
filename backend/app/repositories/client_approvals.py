"""Data access for client approvals. The only module that queries client_approvals,
client_approval_days, client_approval_evidence and approval_links."""
from datetime import date, datetime

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models import ApprovalLink, ApprovalStatus, ClientApproval, ClientApprovalDay, ClientApprovalEvidence


class ClientApprovalRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, approval_id: int) -> ClientApproval | None:
        return self.db.get(ClientApproval, approval_id)

    def by_status(self, statuses: tuple[str, ...] = ApprovalStatus.ALL) -> list[ClientApproval]:
        """Newest range first."""
        return list(self.db.scalars(select(ClientApproval).where(ClientApproval.status.in_(statuses))
                                    .order_by(ClientApproval.start_date.desc(), ClientApproval.id.desc())))

    def for_assignments(self, assignment_ids: list[int]) -> list[ClientApproval]:
        if not assignment_ids:
            return []
        return list(self.db.scalars(select(ClientApproval).where(ClientApproval.assignment_id.in_(assignment_ids))))

    def overlapping(self, assignment_id: int, first: date, last: date) -> list[ClientApproval]:
        """This assignment's approvals, withdrawn ones aside, whose range overlaps first..last."""
        return list(self.db.scalars(select(ClientApproval).where(
            ClientApproval.assignment_id == assignment_id, ClientApproval.status != ApprovalStatus.WITHDRAWN,
            ClientApproval.start_date <= last, ClientApproval.end_date >= first)))

    def confirmed_overlapping(self, assignment_ids: list[int], first: date, last: date,
                              also_ids: tuple[int, ...] = ()) -> list[ClientApproval]:
        """Confirmed approvals of these assignments overlapping first..last, plus `also_ids` (counted
        as if confirmed)."""
        if not assignment_ids:
            return []
        counted = ClientApproval.status == ApprovalStatus.CONFIRMED
        if also_ids:
            counted = or_(counted, ClientApproval.id.in_(also_ids))
        return list(self.db.scalars(select(ClientApproval).where(
            ClientApproval.assignment_id.in_(assignment_ids), counted,
            ClientApproval.start_date <= last, ClientApproval.end_date >= first)))

    def days(self, approval_id: int) -> list[ClientApprovalDay]:
        return list(self.db.scalars(select(ClientApprovalDay).where(ClientApprovalDay.client_approval_id == approval_id)
                                    .order_by(ClientApprovalDay.work_date)))

    def evidence(self, approval_id: int) -> list[ClientApprovalEvidence]:
        return list(self.db.scalars(select(ClientApprovalEvidence)
                                    .where(ClientApprovalEvidence.client_approval_id == approval_id)
                                    .order_by(ClientApprovalEvidence.id)))

    def get_evidence(self, evidence_id: int) -> ClientApprovalEvidence | None:
        return self.db.get(ClientApprovalEvidence, evidence_id)

    # ---------------------------------------------------------------- links
    def link_by_hash(self, token_hash: str) -> ApprovalLink | None:
        return self.db.scalar(select(ApprovalLink).where(ApprovalLink.token_hash == token_hash))

    def cancel_links(self, approval_id: int, now: datetime) -> None:
        """Cancel the approval's unused links (a newer one replaces them). Not committed."""
        self.db.execute(update(ApprovalLink).where(
            ApprovalLink.client_approval_id == approval_id, ApprovalLink.used_at.is_(None),
            ApprovalLink.cancelled_at.is_(None)).values(cancelled_at=now))

    def use_link(self, link_id: int, now: datetime) -> bool:
        """Mark a link used, once: False if it was used or cancelled meanwhile. Not committed."""
        return self.db.execute(update(ApprovalLink).where(
            ApprovalLink.id == link_id, ApprovalLink.used_at.is_(None), ApprovalLink.cancelled_at.is_(None))
            .values(used_at=now)).rowcount == 1

    # ---------------------------------------------------------------- reminders
    def claim_reminder(self, approval_id: int, sent_so_far: int, now: datetime) -> bool:
        """Count one more reminder, once: False if another process sent it. Commits."""
        claimed = self.db.execute(update(ClientApproval).where(
            ClientApproval.id == approval_id, ClientApproval.reminders_sent == sent_so_far,
            ClientApproval.status.in_((ApprovalStatus.REQUESTED, ApprovalStatus.REMINDED)))
            .values(reminders_sent=sent_so_far + 1, last_sent_at=now, status=ApprovalStatus.REMINDED)).rowcount == 1
        self.db.commit()
        return claimed

    def stage(self, row: object) -> None:
        """Adds a row without committing (the caller commits it with the rest)."""
        self.db.add(row)
        self.db.flush()

    def save(self) -> None:
        self.db.commit()
