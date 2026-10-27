"""Data access for companies. The only module that queries the companies table. Companies are not
company-owned rows themselves, so these reads are never filtered by the request's company."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, CompanyStatus

# The company that existed before companies did (all pre-existing data belongs to it), and that the
# ADMIN_EMAIL startup bootstrap applies to.
DEFAULT_COMPANY_SLUG = "kalven"


class CompanyRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def stage(self, company: Company) -> Company:
        """Add without committing (flushes, so `company.id` is known)."""
        self.db.add(company)
        self.db.flush()
        return company

    def save(self) -> None:
        self.db.commit()

    def get(self, company_id: int) -> Company | None:
        return self.db.get(Company, company_id)

    def get_by_slug(self, slug: str) -> Company | None:
        return self.db.scalar(select(Company).where(Company.slug == slug))

    def get_default(self) -> Company | None:
        return self.get_by_slug(DEFAULT_COMPANY_SLUG)

    def website_inquiries_company(self) -> Company | None:
        """The company that receives the public website's forms (at most one, enforced by the database)."""
        return self.db.scalar(select(Company).where(Company.website_inquiries_enabled.is_(True)))

    def list_active(self) -> list[Company]:
        return list(self.db.scalars(select(Company).where(Company.status == CompanyStatus.ACTIVE).order_by(Company.id)))
