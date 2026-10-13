"""HTTP layer for the public website's forms (Contact Us, Free Business Assessment).
No sign-in: anyone may submit. Admins read submissions under /api/admin/inquiries."""
from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import EmailStatus
from app.schemas import InquiryAccepted, InquiryIn
from app.security import client_ip
from app.services import inquiries

router = APIRouter(prefix="/api/inquiries", tags=["website"])


@router.post("", response_model=InquiryAccepted, status_code=status.HTTP_201_CREATED)
def submit(body: InquiryIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)) -> InquiryAccepted:
    saved = inquiries.submit(db, body, client_ip(request))
    if saved is not None and saved.email_status == EmailStatus.PENDING:
        background.add_task(inquiries.send_alert, saved.id)  # after the response: the visitor never waits on SMTP
    return InquiryAccepted()
