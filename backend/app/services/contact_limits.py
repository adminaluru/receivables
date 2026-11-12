"""How many chasing emails each client contact got (Phase 6 Step 4, P6-01b; D-25 and the owner's
decisions of 2026-11-10; tracker P6-17, P6-18).

    Limits      at most 1 chasing email a day and 4 a week per client contact, across every sender.
                Days and weeks are in the CLIENT's time zone (the company's when the client has
                none: P6-18). Limit weeks run Monday to Sunday. Billing weeks run Sunday to
                Saturday. The difference is ON PURPOSE (owner, 2026-11-12): do not "fix" it.
    What counts chasing emails only (app/email_kinds.py): reminders, escalations, requests to
                approve, to pay or to issue a PO. Transactional ones (invoice delivery, receipts,
                confirmations, sign-in emails) are recorded but never count.
    Who counts  by contact id, never by the address text. An address that isn't a saved contact of
                the client isn't counted (agents can't write to one anyway).
    Who is held every automatic sender (P6-18): the app's own approval reminders and accepted
                agent proposals wait for the daily send (services/daily_messages.py), which holds
                a contact's items while the contact is at the limit (`hold`). An agent is also
                refused when it proposes to a contact at the limit (`check_agent`). A person's
                email is counted but never held back; one that puts a contact at or over the
                limit is sent anyway, with a note that agents pause for that contact.
    Only emails sent through Hourwisely are counted.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import email_kinds
from app.models import ClientEmail, Company, ContactMessage, MessageSource, Party, PartyContact

PER_DAY = 1
PER_WEEK = 4


class LimitReached(Exception):
    """An agent's email would go over a contact's limit: held back."""


@dataclass(frozen=True)
class ContactCount:
    contact_id: int
    name: str
    today: int
    this_week: int

    @property
    def day_full(self) -> bool:
        return self.today >= PER_DAY

    @property
    def week_full(self) -> bool:
        return self.this_week >= PER_WEEK


def _zone(db: Session, company_id: int) -> ZoneInfo:
    company = db.scalar(select(Company).where(Company.id == company_id))
    return ZoneInfo(company.time_zone) if company else ZoneInfo("UTC")


def client_zone(db: Session, company_id: int, party_id: int | None) -> ZoneInfo:
    """The client's time zone, else the company's (P6-18)."""
    party = db.scalar(select(Party).where(Party.id == party_id)) if party_id is not None else None
    return ZoneInfo(party.time_zone) if party is not None and party.time_zone else _zone(db, company_id)


def _bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime, datetime]:
    """(start of the day, start of the next day, start of the week), in UTC."""
    start = datetime.combine(day, time.min, zone)
    week = datetime.combine(day - timedelta(days=day.weekday()), time.min, zone)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc), week.astimezone(timezone.utc)


def contacts_for(db: Session, party_id: int, addresses: Iterable[str]) -> list[PartyContact]:
    """The saved contacts of this client behind these addresses (case doesn't matter), once each."""
    wanted = {a.strip().lower() for a in addresses if a and a.strip()}
    if not wanted:
        return []
    rows = db.scalars(select(PartyContact).where(PartyContact.party_id == party_id,
                                                 func.lower(PartyContact.email).in_(wanted))).all()
    return sorted({c.id: c for c in rows}.values(), key=lambda c: c.id)


def counts(db: Session, company_id: int, contact_ids: Iterable[int], now: datetime | None = None) -> list[ContactCount]:
    """Chasing emails each contact got today and this week (the client's time zone, else the company's)."""
    ids = sorted(set(contact_ids))
    if not ids:
        return []
    now = now or datetime.now(timezone.utc)
    contacts = {c.id: c for c in db.scalars(select(PartyContact).where(PartyContact.id.in_(ids)))}
    zones: dict[int | None, ZoneInfo] = {}
    out = []
    for cid in ids:
        party_id = contacts[cid].party_id if cid in contacts else None
        if party_id not in zones:
            zones[party_id] = client_zone(db, company_id, party_id)
        zone = zones[party_id]
        day_start, day_end, week_start = _bounds(now.astimezone(zone).date(), zone)
        sent = [s if s.tzinfo else s.replace(tzinfo=timezone.utc) for s in db.scalars(
            select(ContactMessage.sent_at).where(
                ContactMessage.contact_id == cid, ContactMessage.category == email_kinds.CHASING,
                ContactMessage.sent_at >= week_start, ContactMessage.sent_at < week_start + timedelta(days=7)))]
        name = contacts[cid].name if cid in contacts else ""
        out.append(ContactCount(cid, name, sum(day_start <= s < day_end for s in sent), len(sent)))
    return out


def hold(db: Session, company_id: int, contact_ids: Iterable[int], today: date,
         now: datetime | None = None) -> dict[int, tuple[str, date]]:
    """For the daily send (P6-18): the contacts at the limit, with why and the first client-zone day
    they are free again (tomorrow, or next Monday). `today` is the client-zone day of the send."""
    held: dict[int, tuple[str, date]] = {}
    for c in counts(db, company_id, contact_ids, now):
        who = c.name or "This contact"
        if c.week_full:
            monday = today + timedelta(days=7 - today.weekday())
            held[c.contact_id] = (f"{who} already had {PER_WEEK} chasing emails this week", monday)
        elif c.day_full:
            held[c.contact_id] = (f"{who} was already sent a chasing email today", today + timedelta(days=1))
    return held


def check_agent(db: Session, company_id: int, contact_ids: Iterable[int], category: str,
                now: datetime | None = None) -> None:
    """Hold back an agent's chasing email to a contact at the limit. Transactional ones pass."""
    if category != email_kinds.CHASING:
        return
    for c in counts(db, company_id, contact_ids, now):
        if c.day_full:
            raise LimitReached(f"{c.name or 'This contact'} was already sent a chasing email today")
        if c.week_full:
            raise LimitReached(f"{c.name or 'This contact'} already had {PER_WEEK} chasing emails this week")


def record(db: Session, email: ClientEmail, source: str, proposal_id: int | None = None,
           now: datetime | None = None, category: str | None = None) -> list[PartyContact]:
    """Count a client email that was just queued: one row per saved contact on To or CC. Staged in
    the caller's transaction. Returns the contacts it counted. `category`: for a combined email,
    chasing when any item in it chases (else its message type's)."""
    assert source in MessageSource.ALL
    category = category or email_kinds.CLIENT_MESSAGE_CATEGORY[email.message_type]
    reached = contacts_for(db, email.party_id, [*email.to_addresses, *email.cc_addresses])
    for c in reached:
        db.add(ContactMessage(company_id=email.company_id, contact_id=c.id, party_id=email.party_id,
                              client_email_id=email.id, proposal_id=proposal_id, category=category, source=source,
                              sent_at=now or datetime.now(timezone.utc)))
    return reached


def person_note(db: Session, email: ClientEmail, reached: list[PartyContact]) -> str:
    """After a person's chasing email: a note when it put a contact at or over the weekly limit (it
    was sent anyway; agents pause for that contact this week). Empty when there is nothing to say."""
    if email_kinds.CLIENT_MESSAGE_CATEGORY[email.message_type] != email_kinds.CHASING or not reached:
        return ""
    db.flush()
    full = [c.name for c in counts(db, email.company_id, [c.id for c in reached]) if c.week_full]
    if not full:
        return ""
    return (f"{_names(full)} now {'has' if len(full) == 1 else 'have'} {PER_WEEK} or more chasing emails this week. "
            f"Agents will pause emails to {'this contact' if len(full) == 1 else 'these contacts'} until next week.")


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
