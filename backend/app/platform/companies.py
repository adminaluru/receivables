"""Add a company, and a company's monthly AI limit: the same code for the platform pages and the
server scripts (scripts/companies.py, scripts/platform_admin.py ai-limit).

Add a company never looks across companies itself: "is this slug / email taken" are yes/no database
functions (platform/numbers.py), the company row goes into the companies table (not company data),
and the owner, the audit entry and the email are written with the session scoped to the NEW company
only. The owner's temporary password is emailed (D-10) and never shown to whoever created it.
"""
import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import mailer
from app.errors import InvalidInput, NotFound
from app.models import AuditAction, Company, CompanyStatus, PlatformAdmin, Role, User
from app.platform import audit as platform_audit
from app.platform import numbers
from app.services import audit, email_outbox, notifications
from app.services.users import issue_temp_password, normalise_email
from app.tenancy import scope_to_company

# Lowercase letters and digits, hyphens between them: "acme", "acme-inc".
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SLUG_MAX = 60
NAME_MAX = 200
NO_EMAIL = "Email isn't set up (SMTP_* in .env), so the owner's temporary password can't be sent."
MAX_LIMIT_DOLLARS = 100_000


@dataclass(frozen=True)
class Created:
    company_id: int
    owner_id: int
    email_id: int | None  # the queued email with the temporary password
    expires_at: datetime


def add_company(db: Session, *, name: str, slug: str, owner_email: str, owner_name: str,
                admin: PlatformAdmin, ip: str) -> Created:
    """Create the company and its owner, audit it in both trails and queue the owner's email; one
    commit. Raises InvalidInput (nothing created) for a bad field, a taken slug or email, or no email."""
    name, slug, email, owner_name = name.strip(), slug.strip().lower(), normalise_email(owner_email), owner_name.strip()
    if not name or len(name) > NAME_MAX:
        raise InvalidInput("Enter the company's name (at most 200 characters).")
    if not SLUG.fullmatch(slug) or len(slug) > SLUG_MAX:
        raise InvalidInput("The short name must be lowercase letters and digits, with hyphens between them "
                           "(e.g. acme or acme-inc).")
    if "@" not in email or len(email) > 255 or " " in email:
        raise InvalidInput("Enter a valid email address for the owner.")
    if len(owner_name) > 255:
        raise InvalidInput("The owner's name is too long.")
    if not mailer.is_configured():
        raise InvalidInput(NO_EMAIL + " Nothing was created.")
    if numbers.slug_taken(db, slug):
        raise InvalidInput(f"Another company already has the short name {slug!r}.")
    if numbers.email_taken(db, email):
        raise InvalidInput(f"{email} already has an account (one email = one account, across all companies).")
    try:
        company = Company(name=name, slug=slug, status=CompanyStatus.ACTIVE, display_name=name, logo_path="",
                          primary_color="", email_sender_name=name)
        db.add(company)
        db.flush()
        scope_to_company(db, company.id)  # from here on: this one company only
        owner = User(company_id=company.id, email=email, full_name=owner_name, role=Role.OWNER,
                     password_hash="!", token_version=0)
        db.add(owner)
        db.flush()
        issued = issue_temp_password(owner)
        audit.record(db, f"platform admin {admin.email}", AuditAction.CREATED, owner,
                     {"company": name, "email": email, "full_name": owner.full_name, "role": Role.OWNER,
                      "temporary_password_expires_at": issued.expires_at})
        subject, body = notifications.temporary_password_message(
            db, owner, notifications.PLATFORM_TEAM, issued.password, issued.expires_at, "company_created")
        email_id = email_outbox.queue([email], subject, body, "temporary_password", company_id=company.id,
                                      contains_secret=True, db=db)
        platform_audit.record(db, "company_created", admin, ip=ip, company_id=company.id, slug=slug,
                              owner_email=email)
        db.commit()
    except IntegrityError:  # someone took the slug or the email a moment ago
        db.rollback()
        raise InvalidInput("That short name or owner email was just taken. Check the list and try again.") from None
    return Created(company_id=company.id, owner_id=owner.id, email_id=email_id, expires_at=issued.expires_at)


def parse_dollars(value: str | float | None) -> int | None:
    """Dollars as typed (or None = the default) -> cents. Raises InvalidInput."""
    if value is None or (isinstance(value, str) and value.strip().lower() in ("", "default")):
        return None
    try:
        dollars = float(str(value).replace("$", "").replace(",", "").strip())
    except ValueError:
        raise InvalidInput("Give the limit in dollars, e.g. 25, or leave it blank for the default.") from None
    if dollars != dollars or dollars < 0 or dollars > MAX_LIMIT_DOLLARS:  # NaN, negative, absurd
        raise InvalidInput(f"The limit must be between $0 and ${MAX_LIMIT_DOLLARS:,}.")
    return round(dollars * 100)


def set_ai_limit(db: Session, company_id: int, cents: int | None, *, admin: PlatformAdmin | None,
                 ip: str) -> Company:
    """Set one company's monthly AI limit (None = the environment's default), scoped to that company
    only, and audit it in the platform trail. Commits."""
    scope_to_company(db, company_id)
    company = db.get(Company, company_id)
    if company is None:
        raise NotFound("Company not found")
    before = company.ai_monthly_limit_cents
    company.ai_monthly_limit_cents = cents
    platform_audit.record(db, "ai_limit_set", admin, ip=ip, company_id=company_id, slug=company.slug,
                          before_cents=before, after_cents=cents)
    db.commit()
    return company
