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

from app.config import get_settings, is_in_networks
from app.db import get_db
from app.models import Company, CompanyStatus, Role, User
from app.repositories.users import UserRepository
from app.tenancy import scope_to_company, unscoped

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token")

_BCRYPT_MAX_BYTES = 72  # bcrypt ignores bytes beyond 72; reject rather than silently truncate


def client_ip(request: Request) -> str:
    """The visitor's IP, for sign-in limits and the landing-form spam brakes. Behind Cloudflare Tunnel
    it comes from Cloudflare's header, but only on requests from cloudflared itself
    (TRUST_CF_CONNECTING_IP=true and the sender inside TRUSTED_PROXY_NETWORKS); otherwise from the
    connection, so a faked header from anywhere else changes nothing."""
    peer = request.client.host if request.client else "unknown"
    s = get_settings()
    if s.trust_cf_connecting_ip and is_in_networks(peer, s.trusted_proxy_network_list):
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        if forwarded:
            return forwarded[:64]
    return peer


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
        "cid": user.company_id,  # checked against the user's own record on every request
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
        company_id = int(payload["cid"])  # tokens from before companies existed have none: sign in again
        version = int(payload.get("ver", 0))
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise _CREDENTIALS_ERROR from exc
    with unscoped(db):  # the company isn't known until the user is loaded
        user = UserRepository(db).get(user_id)
        company = db.get(Company, user.company_id) if user is not None else None
    # Disabled accounts, suspended companies and tokens issued before a password change/reset are
    # rejected on every request.
    if (user is None or not user.is_active or version != user.token_version or user.company_id != company_id
            or company is None or company.status != CompanyStatus.ACTIVE):
        raise _CREDENTIALS_ERROR
    # From here on this request sees only the user's company (app/tenancy.py).
    scope_to_company(db, user.company_id)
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
require_admin = require_role(*Role.ADMINS)          # admins and the owner
require_owner = require_role(Role.OWNER)
