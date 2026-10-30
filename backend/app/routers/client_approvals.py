"""HTTP layer for client approvals: the admin side (admins and the owner only) and the public
one-click page (no sign-in: the link's token is the only key, and it opens one approval)."""
from fastapi import APIRouter, Depends, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import ApprovalStatus, User
from app.schemas import (
    ApprovalToRequestOut, ClientApprovalNoteIn, ClientApprovalOut, ClientApprovalReceivedIn, ClientApprovalRequestIn,
    PublicApprovalIn, PublicApprovalOut, PublicChangesIn,
)
from app.security import require_admin
from app.services import client_approvals

router = APIRouter(prefix="/api/admin/client-approvals", tags=["client approvals"],
                   dependencies=[Depends(require_admin)])
public_router = APIRouter(prefix="/api/public/approvals", tags=["client approvals"])


@router.get("", response_model=list[ClientApprovalOut])
def list_approvals(status_filter: str | None = Query(default=None), db: Session = Depends(get_db)) -> list[ClientApprovalOut]:
    statuses = (status_filter,) if status_filter in ApprovalStatus.ALL else ApprovalStatus.ALL
    return client_approvals.list_approvals(db, statuses)


@router.get("/to-request", response_model=list[ApprovalToRequestOut])
def weeks_to_request(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> list[ApprovalToRequestOut]:
    """Weeks with internally approved hours that no client approval covers yet."""
    return client_approvals.weeks_to_request(db, admin)


@router.post("", response_model=ClientApprovalOut, status_code=status.HTTP_201_CREATED)
def request_approval(body: ClientApprovalRequestIn, admin: User = Depends(require_admin),
                     db: Session = Depends(get_db)) -> ClientApprovalOut:
    """Ask the client to approve a range; emailed (with a one-click link) unless it is a portal client."""
    return client_approvals.request(db, admin, body)


@router.get("/{approval_id}", response_model=ClientApprovalOut)
def get_approval(approval_id: int, db: Session = Depends(get_db)) -> ClientApprovalOut:
    return client_approvals.get_approval(db, approval_id)


@router.post("/{approval_id}/received", response_model=ClientApprovalOut)
def record_received(approval_id: int, body: ClientApprovalReceivedIn, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)) -> ClientApprovalOut:
    return client_approvals.record_received(db, admin, approval_id, body)


@router.post("/{approval_id}/evidence", response_model=ClientApprovalOut, status_code=status.HTTP_201_CREATED)
def upload_evidence(approval_id: int, file: UploadFile, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)) -> ClientApprovalOut:
    """An image, PDF, Word document or saved email (.eml)."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # one extra byte so the check can detect "too large"
    return client_approvals.add_evidence(db, admin, approval_id, data, file.filename or "")


@router.get("/{approval_id}/evidence/{evidence_id}")
def evidence(approval_id: int, evidence_id: int, db: Session = Depends(get_db)) -> FileResponse:
    path, mime, filename = client_approvals.evidence_file(db, approval_id, evidence_id)
    # Always a download: a saved email or document is never rendered in the app's origin.
    return FileResponse(path, media_type=mime, filename=filename, content_disposition_type="attachment")


@router.post("/{approval_id}/confirm", response_model=ClientApprovalOut)
def confirm(approval_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> ClientApprovalOut:
    """Confirm a received approval: refused while anything stands in the way (see `problems`). Audited."""
    return client_approvals.confirm(db, admin, approval_id)


@router.post("/{approval_id}/dispute", response_model=ClientApprovalOut)
def dispute(approval_id: int, body: ClientApprovalNoteIn, admin: User = Depends(require_admin),
            db: Session = Depends(get_db)) -> ClientApprovalOut:
    return client_approvals.dispute(db, admin, approval_id, body.note)


@router.post("/{approval_id}/withdraw", response_model=ClientApprovalOut)
def withdraw(approval_id: int, body: ClientApprovalNoteIn, admin: User = Depends(require_admin),
             db: Session = Depends(get_db)) -> ClientApprovalOut:
    """Set it aside (links stop working) so a new request can cover its dates. Audited."""
    return client_approvals.withdraw(db, admin, approval_id, body.note)


# ---------------------------------------------------------------- public: the one-click link
@public_router.get("/{token}", response_model=PublicApprovalOut)
def public_view(token: str, db: Session = Depends(get_db)) -> PublicApprovalOut:
    return client_approvals.public_view(db, token)


@public_router.post("/{token}/approve", response_model=PublicApprovalOut)
def public_approve(token: str, body: PublicApprovalIn, db: Session = Depends(get_db)) -> PublicApprovalOut:
    return client_approvals.public_approve(db, token, body)


@public_router.post("/{token}/request-changes", response_model=PublicApprovalOut)
def public_request_changes(token: str, body: PublicChangesIn, db: Session = Depends(get_db)) -> PublicApprovalOut:
    return client_approvals.public_request_changes(db, token, body)
