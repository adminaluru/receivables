"""Reliable notification email: every email is saved to the outbox first, then sent. If sending
fails (mail server down, network problem, restart mid-send) it stays queued and the mail worker
tries again with growing gaps — 1 min, 5 min, 15 min, 1 h, 3 h, 6 h, 12 h, 24 h — before giving up
and marking it FAILED (with the error, for the logs and the database).

Callers use `queue_and_send`: the email goes out straight away when the server is reachable,
and is retried later when it isn't. Nothing here ever raises into the caller.
"""
import logging
from datetime import datetime, timedelta, timezone

from app import mailer
from app.db import session_factory
from app.models import OutboxStatus, OutgoingEmail
from app.repositories.email_outbox import EmailOutboxRepository
from app.timeutil import as_utc

logger = logging.getLogger(__name__)

# Wait before attempt n+1 after n failures. One entry per retry: the last failure gives up.
RETRY_GAPS = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1),
              timedelta(hours=3), timedelta(hours=6), timedelta(hours=12), timedelta(hours=24)]
MAX_ATTEMPTS = len(RETRY_GAPS) + 1
# A SENDING row older than this belongs to a process that stopped mid-send.
_STUCK_AFTER = timedelta(minutes=10)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def queue(to: list[str], subject: str, body: str, kind: str, reply_to: str = "") -> int | None:
    """Save the email for sending. None (and nothing saved) when SMTP isn't configured.
    `reply_to`: where replies should go (e.g. the visitor who filled in a form)."""
    if not to or not mailer.is_configured():
        return None
    with session_factory()() as db:
        email = EmailOutboxRepository(db).add(OutgoingEmail(
            kind=kind, to_addresses=", ".join(to), subject=subject, body=body, reply_to=reply_to,
            status=OutboxStatus.PENDING, next_attempt_at=_now(),
        ))
        return email.id


def deliver(email_id: int) -> bool:
    """Try to send one queued email now. True if it went out. A failure schedules the retry."""
    with session_factory()() as db:
        repo = EmailOutboxRepository(db)
        if not repo.claim(email_id, _now()):
            return False  # already sent, given up, or another process is sending it
        email = repo.get(email_id)
        assert email is not None
        try:
            mailer.send([a.strip() for a in email.to_addresses.split(",") if a.strip()], email.subject, email.body,
                        reply_to=email.reply_to or None)
        except Exception as exc:  # any SMTP or network problem: keep it queued
            email.attempts += 1
            email.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            if email.attempts >= MAX_ATTEMPTS:
                email.status = OutboxStatus.FAILED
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
        repo.save()
        return True


def queue_and_send(to: list[str], subject: str, body: str, kind: str, reply_to: str = "") -> None:
    """Queue the email and try to send it right away; the mail worker retries it if that fails."""
    try:
        email_id = queue(to, subject, body, kind, reply_to)
        if email_id is not None:
            deliver(email_id)
    except Exception:  # e.g. the database itself is unreachable: log it, never break the caller
        logger.exception("Could not queue email: %s", subject)


def deliver_due(now: datetime | None = None, limit: int = 50) -> int:
    """Send every queued email whose time has come (first tries and retries). Returns how many went out."""
    now = as_utc(now) if now else _now()
    with session_factory()() as db:
        repo = EmailOutboxRepository(db)
        repo.release_stuck(now - _STUCK_AFTER)
        due = repo.due_ids(now, limit)
    return sum(deliver(email_id) for email_id in due)
