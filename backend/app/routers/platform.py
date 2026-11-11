"""HTTP layer for the platform admin pages (P7-06a, D-26), on PLATFORM_HOST only (app/platform/hosts.py).

Every route uses platform_db (never the every-company mode) and, except sign-in, a signed-in platform
admin. Every change must come from the platform page itself (same_origin). The responses carry only
the fields listed in the *Out models below: company name, slug, status, created date, owner name
and email, user counts, AI limit and spend, agents stopped, and health counts. Never a company's
records, people, timesheets, invoices or emails (tests/test_platform_signin.py checks every route).
"""
from datetime import datetime

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import PlatformAdmin, PlatformSetting
from app.platform import audit, companies, numbers, sessions
from app.platform.auth import current_admin, platform_db, same_origin, sign_in
from app.security import client_ip

router = APIRouter(prefix="/api/platform", tags=["platform"], dependencies=[Depends(same_origin)])


class SignInIn(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=200)
    code: str = Field(max_length=12)


class AdminOut(BaseModel):
    email: str
    full_name: str
    idle_minutes: int


class CompanyOut(BaseModel):
    id: int
    name: str
    slug: str
    status: str
    created_at: datetime | None
    owner_name: str
    owner_email: str
    owners: int
    admins: int
    employees: int
    ai_limit_cents: int | None      # what applies: the company's own, else the default (None = no limit)
    ai_limit_is_default: bool
    ai_spent_cents: float           # this month, in the company's time zone
    agents_stopped: bool
    agents_stopped_count: int


class AddCompanyIn(BaseModel):
    name: str = Field(max_length=200)
    slug: str = Field(max_length=60)
    owner_email: str = Field(max_length=255)
    owner_name: str = Field(default="", max_length=255)


class AddedOut(BaseModel):
    id: int
    slug: str
    owner_email: str
    email_queued: bool
    temporary_password_expires_at: datetime


class AiLimitIn(BaseModel):
    dollars: str | None = Field(default=None, max_length=20)  # blank or None = the default


class HealthOut(BaseModel):
    companies_active: int
    companies_suspended: int
    runs_24h: int
    runs_failed_24h: int
    jobs_waiting: int
    emails_waiting: int
    emails_given_up_7d: int
    agents_off: bool
    runner_paused: bool


def _admin_out(admin: PlatformAdmin) -> AdminOut:
    return AdminOut(email=admin.email, full_name=admin.full_name, idle_minutes=get_settings().platform_idle_minutes)


def _company_out(row: numbers.CompanyNumbers) -> CompanyOut:
    own = row.ai_limit_cents
    return CompanyOut(
        id=row.company_id, name=row.name, slug=row.slug, status=row.status, created_at=row.created_at,
        owner_name=row.owner_name, owner_email=row.owner_email, owners=row.owners, admins=row.admins,
        employees=row.employees, ai_limit_cents=own if own is not None else get_settings().ai_limit_cents_default,
        ai_limit_is_default=own is None, ai_spent_cents=round(row.ai_spent_micros / 10_000, 2),
        agents_stopped=row.agents_stopped, agents_stopped_count=row.agents_stopped_count)


@router.post("/sign-in", response_model=AdminOut)
def platform_sign_in(body: SignInIn, request: Request, response: Response,
                     db: Session = Depends(platform_db)) -> AdminOut:
    """Email, password and authenticator code together. Sets the hw_platform cookie."""
    token = sign_in(db, body.email, body.password, body.code, client_ip(request))
    sessions.set_cookie(response, token)
    admin = db.scalar(select(PlatformAdmin).where(PlatformAdmin.email == body.email.strip().lower()))
    return _admin_out(admin)


@router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def platform_sign_out(request: Request, response: Response, db: Session = Depends(platform_db)) -> Response:
    """Ends this session (if it still exists) and clears the cookie either way."""
    token = request.cookies.get(sessions.COOKIE, "")
    if token:
        row, admin = sessions.load(db, token, user_action=False)
        if row is not None:
            sessions.end(db, token)
            audit.record(db, "signout", admin, ip=client_ip(request))
            db.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    sessions.clear_cookie(response)
    return response


@router.get("/me", response_model=AdminOut)
def me(admin: PlatformAdmin = Depends(current_admin)) -> AdminOut:
    return _admin_out(admin)


@router.get("/companies", response_model=list[CompanyOut])
def list_companies(_admin: PlatformAdmin = Depends(current_admin),
                   db: Session = Depends(platform_db)) -> list[CompanyOut]:
    return [_company_out(row) for row in numbers.company_list(db)]


@router.post("/companies", response_model=AddedOut, status_code=status.HTTP_201_CREATED)
def add_company(body: AddCompanyIn, request: Request, admin: PlatformAdmin = Depends(current_admin),
                db: Session = Depends(platform_db)) -> AddedOut:
    """Create a company and its owner; the owner's temporary password is emailed (D-10), never shown.
    The mail worker sends it within a minute."""
    created = companies.add_company(db, name=body.name, slug=body.slug, owner_email=body.owner_email,
                                    owner_name=body.owner_name, admin=admin, ip=client_ip(request))
    return AddedOut(id=created.company_id, slug=body.slug.strip().lower(), owner_email=body.owner_email.strip().lower(),
                    email_queued=created.email_id is not None, temporary_password_expires_at=created.expires_at)


@router.put("/companies/{company_id}/ai-limit", response_model=CompanyOut)
def set_ai_limit(company_id: int, body: AiLimitIn, request: Request, admin: PlatformAdmin = Depends(current_admin),
                 db: Session = Depends(platform_db)) -> CompanyOut:
    """The company's monthly AI limit in dollars; blank = the environment's default."""
    companies.set_ai_limit(db, company_id, companies.parse_dollars(body.dollars), admin=admin, ip=client_ip(request))
    row = next(r for r in numbers.company_list(db) if r.company_id == company_id)
    return _company_out(row)


@router.get("/health", response_model=HealthOut)
def health(_admin: PlatformAdmin = Depends(current_admin), db: Session = Depends(platform_db)) -> HealthOut:
    """Counts only. The page refreshes it every minute with X-Hw-Background: 1 (not activity)."""
    counts = numbers.health(db)
    switches = db.get(PlatformSetting, 1)
    return HealthOut(**counts.__dict__, agents_off=bool(switches and switches.agents_off),
                     runner_paused=bool(switches and switches.runner_paused))
