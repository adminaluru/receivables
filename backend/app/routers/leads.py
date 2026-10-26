"""HTTP layer for the product landing page's forms (Book a demo, Ask us anything).
No sign-in: anyone may submit. Leads are platform-level, not any company's data."""
from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import LeadAccepted, LeadIn
from app.security import client_ip
from app.services import leads

router = APIRouter(prefix="/api/leads", tags=["website"])


@router.post("", response_model=LeadAccepted, status_code=status.HTTP_201_CREATED)
def submit(body: LeadIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)) -> LeadAccepted:
    saved = leads.submit(db, body, client_ip(request))
    if saved is not None:
        background.add_task(leads.notify, saved.id)  # after the response: the visitor never waits on email
    return LeadAccepted()
