"""The company as the seller on invoices (Phase 3 Step 7): legal name and address, and the
second-person check (whoever built an invoice can't submit it; default off, and it can't be switched
on while the company has fewer than two active admins/owner). Owner only; changes are audited.
Bank details live in services/bank_details.py."""
from sqlalchemy.orm import Session

from app.errors import Conflict, NotFound
from app.models import AuditAction, Company, User
from app.repositories.companies import CompanyRepository
from app.repositories.users import UserRepository
from app.schemas import CompanyBillingIn, CompanyBillingOut
from app.services import audit


def get_company(db: Session, company_id: int) -> Company:
    company = CompanyRepository(db).get(company_id)
    if company is None:
        raise NotFound("Company not found")
    return company


def out(company: Company) -> CompanyBillingOut:
    return CompanyBillingOut(legal_name=company.legal_name, address=company.address,
                             second_person_check=company.second_person_check,
                             has_bank_details=bool(company.bank_details_encrypted), bank_last4=company.bank_last4,
                             bank_changed_at=company.bank_changed_at, bank_changed_by_email=company.bank_changed_by_email)


def get(db: Session, owner: User) -> CompanyBillingOut:
    return out(get_company(db, owner.company_id))


def update(db: Session, owner: User, body: CompanyBillingIn) -> CompanyBillingOut:
    company = get_company(db, owner.company_id)
    if body.second_person_check and not company.second_person_check:
        staff = [u for u in UserRepository(db).list_admins() if u.is_active]
        if len(staff) < 2:
            raise Conflict("The second-person check needs at least two active admins (the owner counts)")
    changes = audit.diff(legal_name=(company.legal_name, body.legal_name.strip()),
                         address=(company.address, body.address.strip()),
                         second_person_check=(company.second_person_check, body.second_person_check))
    if changes:
        company.legal_name, company.address = body.legal_name.strip(), body.address.strip()
        company.second_person_check = body.second_person_check
        audit.record_policy(db, owner, AuditAction.COMPANY_BILLING_SET, "Company: billing details", None, changes)
        CompanyRepository(db).save()
    return out(company)
