"""HTTP layer for sign-in and password change."""
from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User
from app.schemas import ChangePasswordRequest, LoginRequest, TokenResponse, UserOut
from app.security import get_current_user
from app.services import users as user_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    """The visitor's IP, for sign-in limits. Behind Cloudflare Tunnel (TRUST_CF_CONNECTING_IP=true)
    it comes from Cloudflare's header; otherwise from the connection."""
    if get_settings().trust_cf_connecting_ip:
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        if forwarded:
            return forwarded[:64]
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    return user_service.authenticate(db, body.email, body.password, _client_ip(request))


@router.post("/token", response_model=TokenResponse, include_in_schema=False)
def token(
    request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)
) -> TokenResponse:
    """OAuth2 form endpoint so the Swagger UI 'Authorize' button works."""
    return user_service.authenticate(db, form.username, form.password, _client_ip(request))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    body: ChangePasswordRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TokenResponse:
    """Signs out every other device. The returned token replaces this device's old one."""
    return user_service.change_password(db, user, body.current_password, body.new_password)
