"""HTTP layer for clients (parties) and assignments: admins and the owner only."""
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Party, User
from app.schemas import AssignmentIn, AssignmentOut, PartyIn, PartyOut
from app.security import require_admin
from app.services import clients

router = APIRouter(prefix="/api/admin", tags=["clients"], dependencies=[Depends(require_admin)])


@router.get("/parties", response_model=list[PartyOut])
def list_parties(db: Session = Depends(get_db)) -> list[Party]:
    return clients.list_parties(db)


@router.post("/parties", response_model=PartyOut, status_code=status.HTTP_201_CREATED)
def create_party(body: PartyIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> Party:
    return clients.create_party(db, admin, body)


@router.put("/parties/{party_id}", response_model=PartyOut)
def update_party(party_id: int, body: PartyIn, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)) -> Party:
    return clients.update_party(db, admin, party_id, body)


@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(db: Session = Depends(get_db)) -> list[AssignmentOut]:
    return clients.list_assignments(db)


@router.post("/assignments", response_model=AssignmentOut, status_code=status.HTTP_201_CREATED)
def create_assignment(body: AssignmentIn, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> AssignmentOut:
    return clients.create_assignment(db, admin, body)


@router.put("/assignments/{assignment_id}", response_model=AssignmentOut)
def update_assignment(assignment_id: int, body: AssignmentIn, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> AssignmentOut:
    return clients.update_assignment(db, admin, assignment_id, body)
