"""HTTP layer for the signed-in employee's own profile (their landing page). Role, responsibilities
and client details are read-only here; admins set them under /api/admin/users/{id}/profile."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import EmployeeProfileOut, ProfilePersonalIn
from app.security import require_user
from app.services import profiles

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("", response_model=EmployeeProfileOut)
def my_profile(user: User = Depends(require_user), db: Session = Depends(get_db)) -> EmployeeProfileOut:
    return profiles.my_profile(db, user)


@router.put("/contact", response_model=EmployeeProfileOut)
def update_my_contact(body: ProfilePersonalIn, user: User = Depends(require_user), db: Session = Depends(get_db)) -> EmployeeProfileOut:
    """Phone, address and emergency contact: the parts of the profile the employee keeps up to date."""
    return profiles.update_my_contact(db, user, body)
