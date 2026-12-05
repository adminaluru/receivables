"""HTTP layer for agent proposals (Phase 6 Step 4, P6-01b): admins and the owner read, accept, edit
or reject what agents suggest. The review screen comes with the first agent (Step 7)."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import AgentNoteOut, AgentProposalOut,ProposalAcceptIn, ProposalRejectIn
from app.security import require_admin
from app.services import proposals

router = APIRouter(prefix="/api/admin/agent-proposals", tags=["agent proposals"],
                   dependencies=[Depends(require_admin)])


@router.get("", response_model=list[AgentProposalOut])
def list_proposals(status: str | None = None, agent: str | None = Query(default=None, max_length=40),
                   db: Session = Depends(get_db)) -> list[AgentProposalOut]:
    """Newest first; `status` filters (proposed, accepted, edited, rejected, expired, failed, closed)
    and `agent` keeps one agent's."""
    return proposals.list_proposals(db, status, agent)


@router.get("/notes", response_model=list[AgentNoteOut])
def notes(agent: str = Query(max_length=40), db: Session = Depends(get_db)) -> list[AgentNoteOut]:
    """About today's runs of `agent` in the caller's company: flags not raised at the daily cap, flags
    given the fixed sentence when time ran short, the latest run failing, and (7 days) accepts refused
    because a fact was changed outside the app."""
    return proposals.notes(db, agent)


@router.get("/{proposal_id}", response_model=AgentProposalOut)
def get_proposal(proposal_id: int, db: Session = Depends(get_db)) -> AgentProposalOut:
    return proposals.detail(db, proposal_id)


@router.post("/{proposal_id}/accept", response_model=AgentProposalOut)
def accept(proposal_id: int, body: ProposalAcceptIn, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)) -> AgentProposalOut:
    """Accept as written, or with changes to the subject and text. Everything is checked again
    first; an email is then sent through the outbox. Audited as the person accepting."""
    return proposals.accept(db, admin, proposal_id, body)


@router.post("/{proposal_id}/reject", response_model=AgentProposalOut)
def reject(proposal_id: int, body: ProposalRejectIn, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)) -> AgentProposalOut:
    """Reject with a reason (required). Audited."""
    return proposals.reject(db, admin, proposal_id, body)
