"""HTTP layer for the bulk import of clients, contacts, assignments and POs: admins and the owner only."""
from fastapi import APIRouter, Depends, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.file_responses import file_response
from app.models import User
from app.schemas import ImportPreview, ImportResult
from app.security import require_admin
from app.services import bulk_import
from app.storage import StoredFile

router = APIRouter(prefix="/api/admin/import", tags=["bulk import"], dependencies=[Depends(require_admin)])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _read(file: UploadFile) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    return file.file.read(limit + 1)  # one extra byte so the service can detect "too large"


@router.get("/template")
def template() -> Response:
    """The workbook to fill in: Instructions, then Clients, Contacts, Assignments and POs."""
    return file_response(StoredFile(bulk_import.template(), XLSX, "hourwisely-import-template.xlsx"), download=True)


@router.post("/preview", response_model=ImportPreview)
def preview(file: UploadFile, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> ImportPreview:
    """Every error and warning by sheet, row and column, and what confirming would create. Saves nothing."""
    return bulk_import.preview(db, admin, _read(file))


@router.post("/confirm", response_model=ImportResult)
def confirm(file: UploadFile, preview_token: str = Form(max_length=100), admin: User = Depends(require_admin),
            db: Session = Depends(get_db)) -> ImportResult:
    """The same file again with the preview's token: everything is saved in one transaction, or nothing."""
    return bulk_import.confirm(db, admin, _read(file), file.filename or "", preview_token)
