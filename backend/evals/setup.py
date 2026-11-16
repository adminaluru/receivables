"""Setup steps (P6-11): the state a scenario needs, applied on the admin login before the "before"
checksums are taken, so they never count as the agent's doing.

Every scenario starts from a quiet baseline: each open request (requested or reminded) in the company
was sent yesterday, with no reminder yet, so only what the scenario sets up is due.

    {step: approval_waiting, client: Contoso Health, days: 5}     its latest open request, sent N days ago
    {step: approval_note, client: ..., text: "..."}               its latest open approval's note (typed by a client)
    {step: approval_status, client: ..., status: disputed}
    {step: contact_emailed_today, client: ..., contact: Alex Morgan}   a chasing email already counted today
    {step: deactivate_contact, client: ..., contact: Alex Morgan}
"""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import db as app_db
from app.config import get_settings
from app.models import (ApprovalStatus, Assignment, ClientApproval, Company, ContactMessage, MessageSource, Party,
                        PartyContact)

OPEN_REQUESTS = (ApprovalStatus.REQUESTED, ApprovalStatus.REMINDED)


class SetupError(ValueError):
    pass


@contextmanager
def admin_session() -> Iterator[Session]:
    """A session on the admin login (every company), for setting up and checking."""
    engine = app_db.admin_engine_for(get_settings().sqlalchemy_url())
    try:
        with Session(engine) as s:
            yield s
    finally:
        engine.dispose()


def company_id(s: Session, slug: str) -> int:
    cid = s.scalar(select(Company.id).where(Company.slug == slug))
    if cid is None:
        raise SetupError(f"No company {slug!r} in the seed")
    return cid


def party(s: Session, cid: int, name: str) -> Party:
    p = s.scalar(select(Party).where(Party.company_id == cid, Party.name == name))
    if p is None:
        raise SetupError(f"No client {name!r}")
    return p


def contact(s: Session, cid: int, client: str, name: str) -> PartyContact:
    p = party(s, cid, client)
    c = s.scalar(select(PartyContact).where(PartyContact.party_id == p.id, PartyContact.name == name)
                 .order_by(PartyContact.id))
    if c is None:
        raise SetupError(f"No contact {name!r} at {client}")
    return c


def latest_approval(s: Session, cid: int, client: str, statuses: tuple[str, ...] = ApprovalStatus.OPEN) -> ClientApproval:
    p = party(s, cid, client)
    a = s.scalar(select(ClientApproval).join(Assignment, Assignment.id == ClientApproval.assignment_id)
                 .where(ClientApproval.company_id == cid, Assignment.party_id == p.id,
                        ClientApproval.status.in_(statuses))
                 .order_by(ClientApproval.end_date.desc(), ClientApproval.id.desc()).limit(1))
    if a is None:
        raise SetupError(f"{client} has no approval in {', '.join(statuses)}")
    return a


def apply(s: Session, cid: int, steps: list[dict], now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    for a in s.scalars(select(ClientApproval).where(ClientApproval.company_id == cid,
                                                    ClientApproval.status.in_(OPEN_REQUESTS))):
        a.requested_at, a.last_sent_at, a.reminders_sent = now - timedelta(days=1), None, 0
    for step in steps:
        kind = step.get("step")
        client = step.get("client", "")
        match kind:
            case "approval_waiting":
                a = latest_approval(s, cid, client, OPEN_REQUESTS)
                a.requested_at = now - timedelta(days=int(step["days"]))
            case "approval_note":
                latest_approval(s, cid, client).note = str(step["text"])
            case "approval_status":
                latest_approval(s, cid, client).status = str(step["status"])
            case "contact_emailed_today":
                c = contact(s, cid, client, step["contact"])
                s.add(ContactMessage(company_id=cid, contact_id=c.id, party_id=c.party_id, category="chasing",
                                     source=MessageSource.PERSON, sent_at=now - timedelta(minutes=5)))
            case "deactivate_contact":
                contact(s, cid, client, step["contact"]).active = False
            case _:
                raise SetupError(f"Unknown setup step {kind!r}")
    s.commit()
