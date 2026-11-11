"""Authenticator codes (RFC 6238: 6 digits, 30-second steps, SHA-1), as every authenticator app makes.

* The secret is stored encrypted with PLATFORM_TOTP_KEY (Fernet). It is shown once, by
  scripts/platform_admin.py totp-setup, and never again; running that again replaces it (lost phone).
* A code is accepted for the step before, the current step and the step after (clock drift), and
  only if its step is LATER than the last code accepted: the same code can't be used twice, even
  right after a successful sign-in.
"""
import base64
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from app.branding import PRODUCT_NAME
from app.config import get_settings

STEP_SECONDS = 30
DIGITS = 6


class SecretUnreadable(Exception):
    """The stored secret can't be decrypted with PLATFORM_TOTP_KEY (the key changed)."""


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def _fernet() -> Fernet:
    return Fernet(get_settings().platform_totp_key.strip().encode())


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt(stored: str) -> str:
    try:
        return _fernet().decrypt(stored.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError) as exc:
        raise SecretUnreadable("The authenticator secret can't be read with PLATFORM_TOTP_KEY") from exc


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // STEP_SECONDS)


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), "sha1").digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS
    return f"{number:0{DIGITS}d}"


def matching_step(secret: str, code: str, last_step: int, now: float | None = None) -> int | None:
    """The time step this code belongs to, if it is right and newer than `last_step`; else None."""
    code = (code or "").replace(" ", "").strip()
    if len(code) != DIGITS or not code.isdigit():
        return None
    step = current_step(now)
    for candidate in (step - 1, step, step + 1):
        if candidate > last_step and hmac.compare_digest(code_at(secret, candidate), code):
            return candidate
    return None


def setup_uri(email: str, secret: str) -> str:
    """What the authenticator app's QR code holds."""
    label = quote(f"{PRODUCT_NAME} platform:{email}")
    return (f"otpauth://totp/{label}?secret={secret}&issuer={quote(PRODUCT_NAME + ' platform')}"
            f"&digits={DIGITS}&period={STEP_SECONDS}")
