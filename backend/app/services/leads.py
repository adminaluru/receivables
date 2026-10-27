"""Landing-page leads: Book a demo and Ask us anything. Saved at platform level (no company, never
Kalven's), with the same spam brakes as the website inquiry form, and emailed to
PLATFORM_CONTACT_EMAIL through the outbox (retried if the mail server fails). Replying to that
email answers the visitor."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.branding import PRODUCT_NAME
from app.config import get_settings
from app.db import session_factory
from app.errors import TooManyRequests
from app.models import Lead, LeadKind
from app.repositories.leads import LeadRepository
from app.schemas import LeadIn
from app.services import email_outbox

logger = logging.getLogger(__name__)

_KIND_LABEL = {LeadKind.DEMO: "Demo request", LeadKind.QUESTION: "Question"}


def submit(db: Session, body: LeadIn, ip: str) -> Lead | None:
    """Save a lead. Returns None for a bot (honeypot filled): it is told "thanks" but nothing is
    stored or emailed. Raises TooManyRequests past the per-IP hourly limit."""
    if body.website:
        logger.info("Lead honeypot triggered from %s; dropped", ip)
        return None
    repo = LeadRepository(db)
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    if repo.count_from_ip(ip, since) >= get_settings().lead_max_per_ip_per_hour:
        raise TooManyRequests("Too many messages from your network. Please try again in an hour.")
    return repo.add(Lead(kind=body.kind, name=body.name, email=str(body.email).lower(), company=body.company,
                         consultants_placed=body.consultants_placed, question=body.question, ip=ip))


def _email(lead: Lead) -> tuple[str, str]:
    label = _KIND_LABEL.get(lead.kind, lead.kind)
    who = lead.name or lead.email
    subject = f"[{PRODUCT_NAME}] {label}: {who}" + (f", {lead.company}" if lead.company else "")
    lines = [f"New {label.lower()} from the {PRODUCT_NAME} website.", ""]
    for field, value in (("Name", lead.name), ("Email", lead.email), ("Company", lead.company),
                         ("Consultants placed", "" if lead.consultants_placed is None else str(lead.consultants_placed))):
        if value:
            lines.append(f"{field}: {value}")
    if lead.question:
        lines += ["", "Question:", lead.question]
    lines += ["", f"Received {lead.created_at:%Y-%m-%d %H:%M} UTC. Reply to this email to answer {who}."]
    return subject, "\n".join(lines)


def notify(lead_id: int) -> None:
    """Email the platform contact about one lead. Runs after the response (FastAPI background
    task) with its own session; never raises. No address configured = saved only."""
    recipient = get_settings().platform_contact_email.strip()
    if not recipient:
        return
    with session_factory()() as db:
        lead = LeadRepository(db).get(lead_id)
        if lead is None:
            return
        subject, text = _email(lead)
    email_outbox.queue_and_send([recipient], subject, text, kind="lead", company_id=None,  # platform email
                                reply_to=lead.email)
