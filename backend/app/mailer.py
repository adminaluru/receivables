"""Outgoing email over SMTP. Settings come from backend/.env (SMTP_*); nothing is sent when
SMTP_HOST is blank."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from app.config import get_settings

# Shown as the sender's name in inboxes ("Receivables <mytimesheets@...>").
_SENDER_NAME = "Receivables"

_TIMEOUT_SECONDS = 20


def is_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and (s.smtp_from or s.smtp_username))


def send(to: list[str], subject: str, body: str, reply_to: str | None = None) -> None:
    """Send a plain-text email. Raises on failure; callers decide whether that matters."""
    s = get_settings()
    sender = s.smtp_from or s.smtp_username
    msg = EmailMessage()
    msg["From"] = formataddr((_SENDER_NAME, sender))
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    # Date and Message-ID: mail without them is a common spam signal.
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1])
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
