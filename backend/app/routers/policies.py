"""HTTP layer for policies: admins and the owner read every level; the owner changes the company
level, admins change party and assignment levels (checked in services/policies.py)."""
from datetime import date

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import PolicyScope, User
from app.schemas import (
    PolicyChangeIn, PolicyDetailOut, PolicyFieldOut, PolicyPreviewOut, PolicyScopesOut, PolicyVersionIn,
)
from app.security import require_admin
from app.services import policies

router = APIRouter(prefix="/api/admin/policies", tags=["policies"], dependencies=[Depends(require_admin)])


@router.get("/fields", response_model=list[PolicyFieldOut])
def fields() -> list[PolicyFieldOut]:
    """Every policy field: type, default, the levels it may be set at, label and group."""
    return policies.fields()


@router.get("/scopes", response_model=PolicyScopesOut)
def scopes(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PolicyScopesOut:
    return policies.scopes(db, admin)


@router.get("/company", response_model=PolicyDetailOut)
def company_policy(as_of: date | None = None, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)) -> PolicyDetailOut:
    """The rules in force on `as_of` (default today, company time zone), their sources, and the history."""
    return policies.detail(db, admin, PolicyScope.COMPANY, None, as_of)


@router.post("/company/versions", response_model=PolicyDetailOut, status_code=status.HTTP_201_CREATED)
def new_company_version(body: PolicyVersionIn, admin: User = Depends(require_admin),
                        db: Session = Depends(get_db)) -> PolicyDetailOut:
    return policies.create_version(db, admin, PolicyScope.COMPANY, None, body)


@router.post("/company/preview", response_model=PolicyPreviewOut)
def preview_company_change(body: PolicyChangeIn, admin: User = Depends(require_admin),
                           db: Session = Depends(get_db)) -> PolicyPreviewOut:
    """Dry run: the change and its effect on open items. Nothing is saved."""
    return policies.preview(db, admin, PolicyScope.COMPANY, None, body)


@router.get("/parties/{party_id}", response_model=PolicyDetailOut)
def party_policy(party_id: int, as_of: date | None = None, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)) -> PolicyDetailOut:
    return policies.detail(db, admin, PolicyScope.PARTY, party_id, as_of)


@router.post("/parties/{party_id}/versions", response_model=PolicyDetailOut, status_code=status.HTTP_201_CREATED)
def new_party_version(party_id: int, body: PolicyVersionIn, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> PolicyDetailOut:
    return policies.create_version(db, admin, PolicyScope.PARTY, party_id, body)


@router.post("/parties/{party_id}/preview", response_model=PolicyPreviewOut)
def preview_party_change(party_id: int, body: PolicyChangeIn, admin: User = Depends(require_admin),
                         db: Session = Depends(get_db)) -> PolicyPreviewOut:
    return policies.preview(db, admin, PolicyScope.PARTY, party_id, body)


@router.get("/assignments/{assignment_id}", response_model=PolicyDetailOut)
def assignment_policy(assignment_id: int, as_of: date | None = None, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> PolicyDetailOut:
    return policies.detail(db, admin, PolicyScope.ASSIGNMENT, assignment_id, as_of)


@router.post("/assignments/{assignment_id}/versions", response_model=PolicyDetailOut,
             status_code=status.HTTP_201_CREATED)
def new_assignment_version(assignment_id: int, body: PolicyVersionIn, admin: User = Depends(require_admin),
                           db: Session = Depends(get_db)) -> PolicyDetailOut:
    return policies.create_version(db, admin, PolicyScope.ASSIGNMENT, assignment_id, body)


@router.post("/assignments/{assignment_id}/preview", response_model=PolicyPreviewOut)
def preview_assignment_change(assignment_id: int, body: PolicyChangeIn, admin: User = Depends(require_admin),
                              db: Session = Depends(get_db)) -> PolicyPreviewOut:
    return policies.preview(db, admin, PolicyScope.ASSIGNMENT, assignment_id, body)
