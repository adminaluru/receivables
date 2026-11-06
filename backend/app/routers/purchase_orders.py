"""HTTP layer for purchase orders: admins and the owner only."""
from fastapi import APIRouter, Depends, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.file_responses import file_response
from app.models import User
from app.schemas import PoAmendIn, PoAssignmentsIn, PoDetailOut, PoFlagResolveIn, PoIn, PoOut, PoStatusIn
from app.security import require_admin
from app.services import purchase_orders

router = APIRouter(prefix="/api/admin/purchase-orders", tags=["purchase orders"], dependencies=[Depends(require_admin)])


@router.get("", response_model=list[PoOut])
def list_pos(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[PoOut]:
    return purchase_orders.list_pos(db, admin)


@router.post("", response_model=PoDetailOut, status_code=status.HTTP_201_CREATED)
def create_po(body: PoIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PoDetailOut:
    """A new PO (version 1) with its assignments. Audited."""
    return purchase_orders.create_po(db, admin, body)


@router.get("/{po_id}", response_model=PoDetailOut)
def get_po(po_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> PoDetailOut:
    """Versions, assignments, usage, what lies beyond the cap, and mismatch flags."""
    return purchase_orders.get_po(db, admin, po_id)


@router.post("/{po_id}/amendments", response_model=PoDetailOut, status_code=status.HTTP_201_CREATED)
def amend_po(po_id: int, body: PoAmendIn, admin: User = Depends(require_admin),
             db: Session = Depends(get_db)) -> PoDetailOut:
    """A new version: cap up or down (never below what is used), end date, net terms. Audited."""
    return purchase_orders.amend(db, admin, po_id, body)


@router.put("/{po_id}/assignments", response_model=PoDetailOut)
def set_po_assignments(po_id: int, body: PoAssignmentsIn, admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)) -> PoDetailOut:
    return purchase_orders.set_assignments(db, admin, po_id, body.assignment_ids)


@router.post("/{po_id}/status", response_model=PoDetailOut)
def set_po_status(po_id: int, body: PoStatusIn, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)) -> PoDetailOut:
    return purchase_orders.set_status(db, admin, po_id, body.status)


@router.post("/{po_id}/flags/resolve", response_model=PoDetailOut)
def resolve_po_flag(po_id: int, body: PoFlagResolveIn, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)) -> PoDetailOut:
    """Record how a terms or rate mismatch was resolved. Audited."""
    return purchase_orders.resolve_flag(db, admin, po_id, body)


@router.post("/{po_id}/versions/{version}/document", response_model=PoDetailOut, status_code=status.HTTP_201_CREATED)
def upload_po_document(po_id: int, version: int, file: UploadFile, admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)) -> PoDetailOut:
    """The PDF of one version. PDF only (checked by content), one per version."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # one extra byte so the check can detect "too large"
    return purchase_orders.add_document(db, admin, po_id, version, data, file.filename or "")


@router.get("/{po_id}/versions/{version}/document")
def po_document(po_id: int, version: int, db: Session = Depends(get_db)) -> Response:
    return file_response(purchase_orders.document(db, po_id, version))
