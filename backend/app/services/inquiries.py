"""Website inquiries: accept submissions from the public Contact Us and Free Business Assessment
forms, email an alert to the team, and let admins read them and mark them handled."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app import mailer
from app.config import get_settings
from app.db import session_factory
from app.errors import InvalidInput, NotFound, TooManyRequests
from app.models import EmailStatus, Inquiry, InquiryKind
from app.repositories.companies import CompanyRepository
from app.repositories.inquiries import InquiryRepository
from app.schemas import InquiryIn
from app.services import demo_rules
from app.tenancy import scope_to_company

logger = logging.getLogger(__name__)

MAX_LISTED = 500
_KIND_LABEL = {InquiryKind.CONTACT: "Contact Us", InquiryKind.ASSESSMENT: "Free Business Assessment"}
# Field label and attribute, in the order they appear in the alert email.
_EMAIL_FIELDS = [
    ("Send to / Category", "topic"), ("Name", "name"), ("E-mail", "email"), ("Phone", "phone"),
    ("Subject", "subject"), ("Company", "company"), ("Title", "job_title"), ("Industry", "industry"),
    ("Best day to reach", "best_day"), ("Best time to reach", "best_time"),
]


def submit(db: Session, body: InquiryIn, ip: str) -> Inquiry | None:
    """Save a submission. Returns None for a bot (honeypot filled): it is told "thanks" but nothing
    is stored or emailed. Raises TooManyRequests past the per-IP hourly limit."""
    demo_rules.website_forms_off()
    if body.website.strip():
        logger.info("Inquiry honeypot triggered from %s; dropped", ip)
        return None
    # Nobody is signed in: the inquiry goes to the company that receives the website's forms (Kalven),
    # chosen on the server, never by anything in the request. No other company can ever see it.
    company = CompanyRepository(db).website_inquiries_company()
    if company is None:
        raise InvalidInput("This form isn't available right now. Please email us directly.")
    scope_to_company(db, company.id)
    repo = InquiryRepository(db)
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    if repo.count_from_ip(ip, since) >= get_settings().inquiry_max_per_ip_per_hour:
        raise TooManyRequests("Too many messages from your network. Please try again in an hour, or email us directly.")
    data = {k: v.strip() if isinstance(v, str) else v for k, v in body.model_dump(exclude={"website"}).items()}
    ready = mailer.is_configured() and bool(get_settings().inquiry_recipients)
    return repo.add(Inquiry(**data, ip=ip, email_status=EmailStatus.PENDING if ready else EmailStatus.NOT_CONFIGURED))


def _alert_text(inquiry: Inquiry) -> tuple[str, str]:
    kind = _KIND_LABEL.get(inquiry.kind, inquiry.kind)
    subject = f"[Website] {kind}: {inquiry.subject or inquiry.topic or inquiry.name}"
    lines = [f"New {kind} submission from the website.", ""]
    lines += [f"{label}: {getattr(inquiry, attr)}" for label, attr in _EMAIL_FIELDS if getattr(inquiry, attr)]
    lines += ["", "Comments:", inquiry.message or "(none)", "",
              f"Received {inquiry.created_at:%Y-%m-%d %H:%M} UTC. Reply to this email to answer {inquiry.name}."]
    return subject, "\n".join(lines)


def send_alert(inquiry_id: int) -> None:
    """Email the team about one inquiry and record the outcome. Runs after the response is sent
    (FastAPI background task) with its own database session; never raises."""
    with session_factory()() as db:
        repo = InquiryRepository(db)
        inquiry = repo.get(inquiry_id)
        if inquiry is None or inquiry.email_status != EmailStatus.PENDING:
            return
        try:
            subject, text = _alert_text(inquiry)
            mailer.send(get_settings().inquiry_recipients, subject, text, reply_to=inquiry.email)
            inquiry.email_status = EmailStatus.SENT
        except Exception:  # any SMTP or network problem: keep the inquiry, flag the email
            logger.exception("Could not email inquiry %s", inquiry_id)
            inquiry.email_status = EmailStatus.FAILED
        repo.save()


def require_inbox(db: Session, company_id: int) -> None:
    """Only a company with website_inquiries_enabled has an inquiries inbox; for any other it
    doesn't exist (404, like everything outside a company)."""
    company = CompanyRepository(db).get(company_id)
    if company is None or not company.website_inquiries_enabled:
        raise NotFound("Not found")


def list_recent(db: Session) -> list[Inquiry]:
    return InquiryRepository(db).list_recent(MAX_LISTED)


def set_handled(db: Session, inquiry_id: int, handled: bool) -> Inquiry:
    repo = InquiryRepository(db)
    inquiry = repo.get(inquiry_id)
    if inquiry is None:
        raise NotFound("Inquiry not found")
    if handled and inquiry.handled_at is None:
        inquiry.handled_at = datetime.now(timezone.utc)
    elif not handled:
        inquiry.handled_at = None
    repo.save()
    return inquiry
