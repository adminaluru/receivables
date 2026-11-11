"""Reliable notification email: every email is saved to the outbox first, then sent. If sending
fails (mail server down, network problem, restart mid-send) it stays queued and the mail worker
tries again with growing gaps — 1 min, 5 min, 15 min, 1 h, 3 h, 6 h, 12 h, 24 h — before giving up
and marking it FAILED (with the error, for the logs and the database).

Callers use `queue_and_send`: the email goes out straight away when the server is reachable,
and is retried later when it isn't. Nothing here ever raises into the caller.
"""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from app import email_kinds, mailer, storage
from app.branding import sender_name
from app.db import session_factory
from app.images import mime_for
from app.models import AgentProposal, OutboxStatus, OutgoingEmail, ProposalStatus
from app.repositories.companies import CompanyRepository
from app.repositories.email_outbox import EmailOutboxRepository
from app.services import company_settings
from app.timeutil import as_utc

logger = logging.getLogger(__name__)

# Wait before attempt n+1 after n failures. One entry per retry: the last failure gives up.
RETRY_GAPS = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1),
              timedelta(hours=3), timedelta(hours=6), timedelta(hours=12), timedelta(hours=24)]
MAX_ATTEMPTS = len(RETRY_GAPS) + 1
# A SENDING row older than this belongs to a process that stopped mid-send.
_STUCK_AFTER = timedelta(minutes=10)
# What a contains_secret email's stored body becomes once it is sent or given up.
SECRET_REMOVED = "(Removed: this email contained a temporary password.)"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def queue(to: list[str], subject: str, body: str, kind: str, *, company_id: int | None,
          contains_secret: bool = False, reply_to: str = "", cc: list[str] | None = None,
          bcc: list[str] | None = None, attachment_key: str = "", attachment_name: str = "",
          db: Session | None = None) -> int | None:
    """Save the email for sending. None (and nothing saved) when SMTP isn't configured.
    `company_id`: the company the email is about (None only for platform emails).
    `contains_secret`: the body holds a temporary password; it is wiped once sent or given up.
    `reply_to`: where replies should go (e.g. the visitor who filled in a form).
    `cc` / `bcc`: copies (client-facing email); BCC never shows in a header.
    `attachment_key` / `attachment_name`: a stored file sent with it (an invoice's PDF), read at
    each attempt, so the exact stored file goes out.
    `kind` must be tagged chasing or transactional (app/email_kinds.py): an untagged kind is refused.
    `db`: stage it in the caller's transaction (the caller commits; the id is known after a flush)
    instead of saving it in a session of its own. The mail worker sends it."""
    category = email_kinds.category(kind)  # raises before anything is saved
    if not to or not mailer.is_configured():
        return None
    email = OutgoingEmail(
        company_id=company_id, kind=kind, category=category, to_addresses=", ".join(to), subject=subject, body=body,
        reply_to=reply_to, contains_secret=contains_secret, status=OutboxStatus.PENDING, next_attempt_at=_now(),
        cc_addresses=", ".join(cc or []), bcc_addresses=", ".join(bcc or []),
        attachment_key=attachment_key, attachment_name=attachment_name,
    )
    if db is not None:
        db.add(email)
        db.flush()
        return email.id
    with session_factory()() as own:
        return EmailOutboxRepository(own).add(email).id


def _split(addresses: str) -> list[str]:
    return [a.strip() for a in addresses.split(",") if a.strip()]


def _forget_secret(email: OutgoingEmail) -> None:
    """Once an email has gone out or been given up, a password in it has no reason to stay stored."""
    if email.contains_secret:
        email.body = SECRET_REMOVED


def _from_name(db: Session, company_id: int | None) -> str:
    """"Acme Inc via Hourwisely" for a company's email; the product's name alone for a platform email."""
    company = CompanyRepository(db).get(company_id) if company_id is not None else None
    return sender_name(company_settings.sender_for(company)) if company else sender_name()


def _proposal_failed(db: Session, email: OutgoingEmail) -> None:
    """An accepted agent proposal whose email was given up is marked failed, with the error
    (Phase 6 Step 4). Saved with the email's own update."""
    db.execute(update(AgentProposal)
               .where(AgentProposal.outbox_id == email.id, AgentProposal.company_id == email.company_id,
                      AgentProposal.status.in_((ProposalStatus.ACCEPTED, ProposalStatus.EDITED)))
               .values(status=ProposalStatus.FAILED, error=f"The email was given up: {email.last_error}"[:2000]))


def deliver(email_id: int) -> bool:
    """Try to send one queued email now. True if it went out. A failure schedules the retry."""
    with session_factory()() as db:
        repo = EmailOutboxRepository(db)
        if not repo.claim(email_id, _now()):
            return False  # already sent, given up, or another process is sending it
        email = repo.get(email_id)
        assert email is not None
        # Copies are passed only when there are some: internal emails call send() as before.
        copies = {k: v for k, v in (("cc", _split(email.cc_addresses)), ("bcc", _split(email.bcc_addresses))) if v}
        try:
            if email.attachment_key:  # a missing file fails the attempt like a mail-server error
                copies["attachments"] = [(email.attachment_name, storage.read_image(email.attachment_key),
                                          mime_for(email.attachment_name))]
            mailer.send(_split(email.to_addresses), email.subject, email.body,
                        reply_to=email.reply_to or None, from_name=_from_name(db, email.company_id), **copies)
        except Exception as exc:  # any SMTP or network problem: keep it queued
            email.attempts += 1
            email.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            if email.attempts >= MAX_ATTEMPTS:
                email.status = OutboxStatus.FAILED
                _forget_secret(email)
                _proposal_failed(db, email)
                logger.error("Gave up on email %s (%s) after %d attempts: %s",
                             email.id, email.subject, email.attempts, email.last_error)
            else:
                email.status = OutboxStatus.PENDING
                email.next_attempt_at = _now() + RETRY_GAPS[email.attempts - 1]
                logger.warning("Email %s (%s) failed, retrying at %s: %s",
                               email.id, email.subject, email.next_attempt_at, email.last_error)
            repo.save()
            return False
        email.attempts += 1
        email.status, email.sent_at, email.last_error = OutboxStatus.SENT, _now(), ""
        _forget_secret(email)
        repo.save()
        return True


def queue_and_send(to: list[str], subject: str, body: str, kind: str, *, company_id: int | None,
                   contains_secret: bool = False, reply_to: str = "") -> bool:
    """Queue the email and try to send it right away; the mail worker retries it if that fails.
    True if it went out now."""
    try:
        email_id = queue(to, subject, body, kind, company_id=company_id, contains_secret=contains_secret,
                         reply_to=reply_to)
        return email_id is not None and deliver(email_id)
    except Exception:  # e.g. the database itself is unreachable: log it, never break the caller
        logger.exception("Could not queue email: %s", subject)
        return False


def deliver_due(now: datetime | None = None, limit: int = 50) -> int:
    """Send every queued email whose time has come (first tries and retries). Returns how many went out."""
    now = as_utc(now) if now else _now()
    with session_factory()() as db:
        repo = EmailOutboxRepository(db)
        repo.release_stuck(now - _STUCK_AFTER)
        due = repo.due_ids(now, limit)
    return sum(deliver(email_id) for email_id in due)
