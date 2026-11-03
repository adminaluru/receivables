"""Outgoing email over SMTP. Settings come from backend/.env (SMTP_*); nothing is sent when
SMTP_HOST is blank."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from app.branding import sender_name
from app.config import get_settings


_TIMEOUT_SECONDS = 20


def is_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and (s.smtp_from or s.smtp_username))


def send(to: list[str], subject: str, body: str, reply_to: str | None = None, from_name: str | None = None,
         cc: list[str] | None = None, bcc: list[str] | None = None,
         attachments: list[tuple[str, bytes, str]] | None = None) -> None:
    """Send a plain-text email. Raises on failure; callers decide whether that matters.
    `from_name`: the sender's name in inboxes ("Acme Inc via Hourwisely"); the product's alone by default.
    `bcc` goes in the envelope only: no header names it, so no recipient sees who was copied.
    `attachments`: (file name, content, MIME type), e.g. an invoice PDF."""
    s = get_settings()
    sender = s.smtp_from or s.smtp_username
    msg = EmailMessage()
    msg["From"] = formataddr((from_name or sender_name(), sender))
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    # Date and Message-ID: mail without them is a common spam signal.
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1])
    if cc:
        msg["Cc"] = ", ".join(cc)
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    for name, data, mime in attachments or []:
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)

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
        server.send_message(msg, to_addrs=[*to, *(cc or []), *(bcc or [])])
