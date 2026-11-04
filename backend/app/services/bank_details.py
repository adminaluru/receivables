"""The company's bank details for invoices (Phase 3 Step 7b). Owner only, with the password
re-entered. Stored encrypted with INVOICE_BANK_KEY (Fernet); the app shows only the last 4 digits of
the account number, and the full details appear only on the invoice PDF. Every change (or removal)
is audited without the numbers and emailed to the owner and every admin, saying who and when. After
a change, the first invoice to each client that shows them needs "Confirm" ticked at Submit
(services/invoices.bank_confirmation_needed)."""
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import Conflict, InvalidInput
from app.models import AuditAction, Company, User
from app.repositories.companies import CompanyRepository
from app.repositories.users import UserRepository
from app.schemas import BankDetailsIn, CompanyBillingOut
from app.security import verify_password
from app.services import audit, company_billing, email_outbox

FIELDS = ("account_name", "bank_name", "account_number", "routing_number", "swift", "bank_address")


def _fernet() -> Fernet:
    key = get_settings().invoice_bank_key.strip()
    if not key:
        raise Conflict("Bank details can't be saved yet: INVOICE_BANK_KEY isn't set on this server")
    try:
        return Fernet(key.encode())
    except ValueError:
        raise Conflict("INVOICE_BANK_KEY on this server isn't a valid key") from None


def _check_password(owner: User, password: str) -> None:
    if not verify_password(password, owner.password_hash):
        raise InvalidInput("Password is incorrect")


def reveal(company: Company) -> dict[str, str] | None:
    """The full details, for the invoice PDF only. None when there are none."""
    if not company.bank_details_encrypted:
        return None
    try:
        return json.loads(_fernet().decrypt(company.bank_details_encrypted.encode()))
    except InvalidToken:
        raise Conflict("The bank details can't be read with this server's INVOICE_BANK_KEY: "
                       "re-enter them on the Company page") from None


def _when(company: Company, at: datetime) -> str:
    return at.astimezone(ZoneInfo(company.time_zone)).strftime("%b %d, %Y at %H:%M %Z").replace(" 0", " ")


def _tell_admins(db: Session, owner: User, company: Company, what: str) -> None:
    """Email the owner and every active admin: who changed the bank details, and when."""
    recipients = [u.email for u in UserRepository(db).list_admins() if u.is_active]
    who = f"{owner.full_name} ({owner.email})" if owner.full_name else owner.email
    lines = [f"{who} {what} the bank details shown on invoices on {_when(company, company.bank_changed_at)}.", ""]
    if company.bank_last4:
        lines += [f"Account number ending {company.bank_last4}.",
                  "The first invoice to each client from now on needs \"Confirm\" ticked before it is submitted.", ""]
    lines.append("If you didn't expect this, tell the owner straight away and check the Company page.")
    email_outbox.queue_and_send(recipients, "Bank details for invoices changed", "\n".join(lines), "bank_details_changed",
                                company_id=company.id)


def set_details(db: Session, owner: User, body: BankDetailsIn) -> CompanyBillingOut:
    _check_password(owner, body.password)
    fernet = _fernet()
    company = company_billing.get_company(db, owner.company_id)
    values = {name: " ".join(str(getattr(body, name)).split()) for name in FIELDS}
    values["account_number"] = values["account_number"].replace(" ", "")
    if len(values["account_number"]) < 4:
        raise InvalidInput("Enter the full account number")
    old_last4 = company.bank_last4
    company.bank_details_encrypted = fernet.encrypt(json.dumps(values).encode()).decode()
    company.bank_last4 = values["account_number"][-4:]
    company.bank_changed_at, company.bank_changed_by_email = datetime.now(timezone.utc), owner.email
    audit.record_policy(db, owner, AuditAction.BANK_DETAILS_CHANGED, "Company: bank details", None,
                        {"account_ending": {"from": old_last4, "to": company.bank_last4}})
    CompanyRepository(db).save()
    _tell_admins(db, owner, company, "changed")
    return company_billing.out(company)


def remove(db: Session, owner: User, password: str) -> CompanyBillingOut:
    _check_password(owner, password)
    company = company_billing.get_company(db, owner.company_id)
    if not company.bank_details_encrypted:
        raise Conflict("There are no bank details to remove")
    old_last4 = company.bank_last4
    company.bank_details_encrypted, company.bank_last4 = "", ""
    company.bank_changed_at, company.bank_changed_by_email = datetime.now(timezone.utc), owner.email
    audit.record_policy(db, owner, AuditAction.BANK_DETAILS_CHANGED, "Company: bank details", None,
                        {"account_ending": {"from": old_last4, "to": ""}})
    CompanyRepository(db).save()
    _tell_admins(db, owner, company, "removed")
    return company_billing.out(company)
