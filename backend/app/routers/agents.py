"""HTTP layer for the company's agents (Phase 6 Step 5): their status, the monthly AI limit and
spend, and the emergency stop. Owners and admins; only the owner starts agents again."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import AgentsStatusOut, AgentStopIn
from app.security import require_admin
from app.services import agent_controls

router = APIRouter(prefix="/api/company/agents", tags=["agents"], dependencies=[Depends(require_admin)])


@router.get("", response_model=AgentsStatusOut)
def agents_status(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> AgentsStatusOut:
    return agent_controls.status(db, admin)


@router.post("/stop", response_model=AgentsStatusOut)
def stop(body: AgentStopIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> AgentsStatusOut:
    """Emergency stop: every agent (no agent named) or one. Effective before the next step of any
    running job. Audited; the owner is emailed when an admin presses it."""
    return agent_controls.stop(db, admin, body.agent)


@router.post("/restart", response_model=AgentsStatusOut)
def restart(body: AgentStopIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> AgentsStatusOut:
    """Start agents again: the owner only. Audited."""
    return agent_controls.restart(db, admin, body.agent)
