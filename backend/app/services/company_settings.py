"""The owner's company settings: display name, logo, primary colour and email sender name.

The logo is re-encoded as a PNG before it is stored (images.prepare_logo), so what the app serves
is only ever pixels. The primary colour must keep white button text readable (contrast at least
3:1, the WCAG minimum for large text and UI components). The sender name shows in inboxes as
"<sender name> via <product>" (branding.sender_name, used by services/email_outbox.py).
The time zone is an IANA name; every policy date (billing periods, deadlines, due dates) uses it.
"""
import hashlib
import re
from functools import cache
from zoneinfo import available_timezones

from sqlalchemy.orm import Session

from app import images, storage
from app.errors import InvalidInput, NotFound
from app.models import Company
from app.repositories.companies import CompanyRepository
from app.schemas import CompanyBrief, CompanySettingsIn

_COLOR = re.compile(r"#[0-9a-f]{6}")
MIN_CONTRAST_WITH_WHITE = 3.0


def brief(company: Company) -> CompanyBrief:
    return CompanyBrief(
        name=company.name, display_name=company.display_name or company.name,
        website_inquiries_enabled=company.website_inquiries_enabled, has_logo=bool(company.logo_path),
        primary_color=company.primary_color, email_sender_name=company.email_sender_name,
        time_zone=company.time_zone, assignment_cutoff_date=company.assignment_cutoff_date,
    )


def sender_for(company: Company) -> str:
    """The company's part of the "From" name: its sender name, else its display name."""
    return company.email_sender_name or company.display_name or company.name


def _company(db: Session, company_id: int) -> Company:
    company = CompanyRepository(db).get(company_id)
    if company is None:
        raise NotFound("Company not found")
    return company


def contrast_with_white(color: str) -> float:
    """WCAG contrast ratio between `color` ("#rrggbb") and white."""
    def channel(hex_pair: str) -> float:
        c = int(hex_pair, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(color[i:i + 2]) for i in (1, 3, 5))
    return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)


@cache
def _time_zones() -> frozenset[str]:
    return frozenset(available_timezones())


def valid_time_zone(name: str) -> bool:
    return name in _time_zones()


def get(db: Session, company_id: int) -> CompanyBrief:
    return brief(_company(db, company_id))


def update(db: Session, company_id: int, body: CompanySettingsIn) -> CompanyBrief:
    display_name = body.display_name.strip()
    color = body.primary_color.strip().lower()
    if not display_name:
        raise InvalidInput("Enter the company's name")
    if color and not _COLOR.fullmatch(color):
        raise InvalidInput("Use a colour like #1f7a5c")
    if color and contrast_with_white(color) < MIN_CONTRAST_WITH_WHITE:
        raise InvalidInput("That colour is too light: white text on it would be hard to read. Pick a darker one")
    time_zone = body.time_zone.strip() if body.time_zone is not None else None
    if time_zone is not None and not valid_time_zone(time_zone):
        raise InvalidInput("Pick a time zone from the list, e.g. America/Chicago")
    company = _company(db, company_id)
    company.display_name, company.primary_color = display_name, color
    if time_zone is not None:
        company.time_zone = time_zone
    if body.assignment_cutoff_date is not None:
        company.assignment_cutoff_date = body.assignment_cutoff_date
    company.email_sender_name = body.email_sender_name.strip()
    CompanyRepository(db).save()
    return brief(company)


def set_logo(db: Session, company_id: int, data: bytes) -> CompanyBrief:
    png = images.prepare_logo(data)
    company = _company(db, company_id)
    old = company.logo_path
    company.logo_path = storage.save_company_file(company.id, f"logo-{hashlib.sha256(png).hexdigest()[:16]}.png", png)
    CompanyRepository(db).save()
    if old and old != company.logo_path:  # after the commit: the row never points at a missing file
        storage.delete_image(old)
    return brief(company)


def remove_logo(db: Session, company_id: int) -> CompanyBrief:
    company = _company(db, company_id)
    old, company.logo_path = company.logo_path, ""
    CompanyRepository(db).save()
    if old:
        storage.delete_image(old)
    return brief(company)


def logo(db: Session, company_id: int) -> bytes:
    """The company's logo (PNG). 404 if it has none."""
    company = _company(db, company_id)
    if not company.logo_path or not storage.image_exists(company.logo_path):
        raise NotFound("No logo")
    return storage.read_image(company.logo_path)
