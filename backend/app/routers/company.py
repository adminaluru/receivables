"""The signed-in user's own company: its settings (owner only) and its logo (anyone in it).
The company is always the caller's own, taken from their account — never from the request."""
from fastapi import APIRouter, Depends, Response, UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User
from app.schemas import CompanyBrief, CompanySettingsIn
from app.security import get_current_user, require_owner
from app.services import company_settings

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
