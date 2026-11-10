"""HTTP layer for sign-in and password change."""
from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import ChangePasswordRequest, LoginRequest, MeOut, TokenResponse
from app.security import client_ip, get_current_user
from app.services import users as user_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    # THROWAWAY (do not merge): sign-in refuses everyone, to prove CI turns red (P6-09).
    from fastapi import HTTPException
    raise HTTPException(status_code=401, detail="Incorrect email or password")


@router.post("/token", response_model=TokenResponse, include_in_schema=False)
def token(
    request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)
) -> TokenResponse:
    """OAuth2 form endpoint so the Swagger UI 'Authorize' button works."""
    return user_service.authenticate(db, form.username, form.password, client_ip(request))


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> MeOut:
    """The signed-in user and their company (name, and which features it has)."""
    return user_service.me(db, user)


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    body: ChangePasswordRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TokenResponse:
    """Signs out every other device. The returned token replaces this device's old one."""
    return user_service.change_password(db, user, body.current_password, body.new_password)
