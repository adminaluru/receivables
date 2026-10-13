"""Outgoing email over SMTP. Settings come from backend/.env (SMTP_*); nothing is sent when
SMTP_HOST is blank."""
import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings

_TIMEOUT_SECONDS = 20


def is_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and (s.smtp_from or s.smtp_username))


def send(to: list[str], subject: str, body: str, reply_to: str | None = None) -> None:
    """Send a plain-text email. Raises on failure; callers decide whether that matters."""
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from or s.smtp_username
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)

    context = ssl.create_default_context()
    if s.smtp_use_ssl:
        server: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=_TIMEOUT_SECONDS, context=context)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=_TIMEOUT_SECONDS)
    with server:
        if not s.smtp_use_ssl:
            server.starttls(context=context)
        if s.smtp_username:
            server.login(s.smtp_username, s.smtp_password)
        server.send_message(msg)
