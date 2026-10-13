"""Password hashing, JWT issue/verify, and role-based FastAPI dependencies.

Rule: the acting user's identity ALWAYS comes from the verified token, never from a
request parameter. That is what stops user A reading user B's data by editing a URL.
"""
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Role, User
from app.repositories.users import UserRepository

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token")

_BCRYPT_MAX_BYTES = 72  # bcrypt ignores bytes beyond 72; reject rather than silently truncate


def client_ip(request: Request) -> str:
    """The visitor's IP, for sign-in limits and the inquiry spam brake. Behind Cloudflare Tunnel
    (TRUST_CF_CONNECTING_IP=true) it comes from Cloudflare's header; otherwise from the connection."""
    if get_settings().trust_cf_connecting_ip:
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        if forwarded:
            return forwarded[:64]
    return request.client.host if request.client else "unknown"


def hash_password(plain: str) -> str:
    raw = plain.encode("utf-8")
    if len(raw) > _BCRYPT_MAX_BYTES:
        raise ValueError("Password too long")
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    raw = plain.encode("utf-8")
    if len(raw) > _BCRYPT_MAX_BYTES:
        return False
    return bcrypt.checkpw(raw, hashed.encode("utf-8"))


def create_access_token(user: User) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "ver": user.token_version,  # must match the user's current version (see get_current_user)
        "iat": now,
        "exp": now + timedelta(minutes=s.jwt_expire_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


_CREDENTIALS_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or expired credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    s = get_settings()
    try:
        payload = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
        user_id = int(payload["sub"])
        version = int(payload.get("ver", 0))
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise _CREDENTIALS_ERROR from exc
    user = UserRepository(db).get(user_id)
    # Disabled accounts and tokens issued before a password change/reset are rejected on every request.
    if user is None or not user.is_active or version != user.token_version:
        raise _CREDENTIALS_ERROR
    return user


def require_role(*roles: str) -> Callable[[User], User]:
    """Dependency factory: allow only the given roles. Role is re-read from the DB, not trusted from the token."""
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed for your role")
        if user.must_change_password:
            # Admin-created accounts start with a temporary password the admin knows.
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Password change required")
        return user
    return _checker


require_user = require_role(Role.USER)
require_admin = require_role(*Role.ADMINS)          # admins and the super admin
require_super_admin = require_role(Role.SUPER_ADMIN)
