"""Landing-page leads: Book a demo and Ask us anything. Saved at platform level (no company, never
Kalven's), with spam brakes, and emailed to PLATFORM_CONTACT_EMAIL through the outbox (retried if
the mail server fails). Replying to that email answers the visitor.

Privacy: the app's database login may only add leads, never read them back (migration 0017), so
the alert email is written from the submitted form itself. The per-network limit stores a keyed
hash of the IP (HMAC-SHA256), never the IP, and forgets it after 24 hours.
"""
import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.branding import PRODUCT_NAME
from app.config import get_settings
from app.errors import TooManyRequests
from app.models import Lead, LeadKind
from app.repositories.leads import LeadRateLimitRepository, LeadRepository
from app.schemas import LeadIn
from app.services import demo_rules, email_outbox

logger = logging.getLogger(__name__)

_KIND_LABEL = {LeadKind.DEMO: "Demo request", LeadKind.QUESTION: "Question"}
RATE_WINDOW = timedelta(hours=1)
RATE_KEEP = timedelta(hours=24)  # IP hashes older than this are deleted


@dataclass(frozen=True)
class LeadAlert:
    """The email about a new lead, ready to queue."""
    subject: str
    body: str
    reply_to: str


def ip_hash(ip: str) -> str:
    """A keyed hash of the IP: the same network always gives the same value, but the IP can't be
    recovered from it without the key (IP_HASH_SECRET, or a key derived from JWT_SECRET)."""
    s = get_settings()
    key = (s.ip_hash_secret.encode() if s.ip_hash_secret
           else hmac.new(s.jwt_secret.encode(), b"hourwisely lead rate limit", hashlib.sha256).digest())
    return hmac.new(key, ip.encode(), hashlib.sha256).hexdigest()


def submit(db: Session, body: LeadIn, ip: str) -> LeadAlert | None:
    """Save a lead and return the email about it. None for a bot (honeypot filled): it is told
    "thanks" but nothing is stored or emailed. Raises TooManyRequests past the per-network hourly limit."""
    demo_rules.website_forms_off()
    if body.website:
        logger.info("Lead honeypot triggered; dropped")
        return None
    now = datetime.now(timezone.utc)
    limits = LeadRateLimitRepository(db)
    key = ip_hash(ip)
    limits.delete_older_than(now - RATE_KEEP)
    if limits.count_since(key, now - RATE_WINDOW) >= get_settings().lead_max_per_ip_per_hour:
        db.commit()  # the clean-up still happens
        raise TooManyRequests("Too many messages from your network. Please try again in an hour.")
    limits.stage(key)
    lead = Lead(kind=body.kind, name=body.name, email=str(body.email).lower(), company=body.company,
                consultants_placed=body.consultants_placed, question=body.question, created_at=now)
    LeadRepository(db).add(lead)  # commits the lead and its rate-limit row together
    return _alert(body, lead.email, now)


def _alert(body: LeadIn, email: str, received: datetime) -> LeadAlert:
    label = _KIND_LABEL.get(body.kind, body.kind)
    who = body.name or email
    subject = f"[{PRODUCT_NAME}] {label}: {who}" + (f", {body.company}" if body.company else "")
    lines = [f"New {label.lower()} from the {PRODUCT_NAME} website.", ""]
    for field, value in (("Name", body.name), ("Email", email), ("Company", body.company),
                         ("Consultants placed", "" if body.consultants_placed is None else str(body.consultants_placed))):
        if value:
            lines.append(f"{field}: {value}")
    if body.question:
        lines += ["", "Question:", body.question]
    lines += ["", f"Received {received:%Y-%m-%d %H:%M} UTC. Reply to this email to answer {who}."]
    return LeadAlert(subject=subject, body="\n".join(lines), reply_to=email)


def notify(alert: LeadAlert) -> None:
    """Email the platform contact about one lead. Runs after the response (FastAPI background
    task); never raises. No address configured = saved only."""
    recipient = get_settings().platform_contact_email.strip()
    if not recipient:
        return
    email_outbox.queue_and_send([recipient], alert.subject, alert.body, kind="lead", company_id=None,  # platform email
                                reply_to=alert.reply_to)
