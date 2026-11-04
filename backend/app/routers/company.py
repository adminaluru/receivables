"""The signed-in user's own company: its settings (owner only) and its logo (anyone in it).
The company is always the caller's own, taken from their account — never from the request."""
from fastapi import APIRouter, Depends, Response, UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User
from app.schemas import (
    BankDetailsIn, CompanyBillingIn, CompanyBillingOut, CompanyBrief, CompanySettingsIn, PasswordConfirmIn,
)
from app.security import get_current_user, require_owner
from app.services import bank_details, company_billing, company_settings

router = APIRouter(prefix="/api/company", tags=["company"])


@router.get("/settings", response_model=CompanyBrief)
def read_settings(owner: User = Depends(require_owner), db: Session = Depends(get_db)) -> CompanyBrief:
    return company_settings.get(db, owner.company_id)


@router.put("/settings", response_model=CompanyBrief)
def update_settings(body: CompanySettingsIn, owner: User = Depends(require_owner),
                    db: Session = Depends(get_db)) -> CompanyBrief:
    """Display name, primary colour (must keep white text readable) and email sender name."""
    return company_settings.update(db, owner.company_id, body)


@router.post("/logo", response_model=CompanyBrief)
def upload_logo(file: UploadFile, owner: User = Depends(require_owner), db: Session = Depends(get_db)) -> CompanyBrief:
    """PNG, JPEG or WEBP (never SVG); stored re-encoded as a PNG, at most 512px on its longest side."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # one extra byte so the service can detect "too large"
    return company_settings.set_logo(db, owner.company_id, data)


@router.delete("/logo", response_model=CompanyBrief)
def remove_logo(owner: User = Depends(require_owner), db: Session = Depends(get_db)) -> CompanyBrief:
    return company_settings.remove_logo(db, owner.company_id)


@router.get("/logo")
def logo(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    """Your own company's logo (PNG); 404 if it has none."""
    return Response(company_settings.logo(db, user.company_id), media_type="image/png",
                    headers={"Cache-Control": "private, no-cache"})


@router.get("/billing", response_model=CompanyBillingOut)
def read_billing(owner: User = Depends(require_owner), db: Session = Depends(get_db)) -> CompanyBillingOut:
    """The company as the seller on invoices; bank details show only the last 4 digits."""
    return company_billing.get(db, owner)


@router.put("/billing", response_model=CompanyBillingOut)
def update_billing(body: CompanyBillingIn, owner: User = Depends(require_owner),
                   db: Session = Depends(get_db)) -> CompanyBillingOut:
    """Legal name, address and the second-person check. Audited."""
    return company_billing.update(db, owner, body)


@router.put("/billing/bank", response_model=CompanyBillingOut)
def set_bank_details(body: BankDetailsIn, owner: User = Depends(require_owner),
                     db: Session = Depends(get_db)) -> CompanyBillingOut:
    """Bank details for invoices, with the owner's password re-entered. Stored encrypted; the owner
    and every admin are emailed. Audited (never the numbers)."""
    return bank_details.set_details(db, owner, body)


@router.post("/billing/bank/remove", response_model=CompanyBillingOut)
def remove_bank_details(body: PasswordConfirmIn, owner: User = Depends(require_owner),
                        db: Session = Depends(get_db)) -> CompanyBillingOut:
    return bank_details.remove(db, owner, body.password)
