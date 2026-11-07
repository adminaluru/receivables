"""Outgoing email over SMTP. Settings come from backend/.env (SMTP_*); nothing is sent when
SMTP_HOST is blank."""
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, getaddresses, make_msgid

from app.branding import sender_name
from app.config import get_settings

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 20


@dataclass(frozen=True)
class Allowlist:
    addresses: frozenset[str]
    domains: frozenset[str]


def allowlist() -> Allowlist | None:
    """EMAIL_ALLOWLIST, parsed: "a@x.com" is one address, "@x.com" or "x.com" a whole domain. None = no filter."""
    raw = get_settings().email_allowlist.strip()
    if not raw:
        return None
    addresses, domains = set(), set()
    for _name, entry in getaddresses([raw]):
        local, at, domain = entry.strip().lower().rpartition("@")
        if local:
            addresses.add(f"{local}@{domain}")
        elif domain:
            domains.add(domain)  # "@x.com" (at) or "x.com" (no at)
    return Allowlist(frozenset(addresses), frozenset(domains))


def is_allowed(recipient: str, rules: Allowlist) -> bool:
    """Exact address, or exactly the listed domain: notacme.com and acme.com.evil are not acme.com."""
    parsed = getaddresses([recipient])
    if len(parsed) != 1:
        return False
    address = parsed[0][1].strip().lower()
    local, _at, domain = address.rpartition("@")
    if not local or not domain or "@" in local:
        return False
    return address in rules.addresses or domain in rules.domains


def _keep_allowed(*lists: list[str]) -> tuple[list[str], ...]:
    rules = allowlist()
    if rules is None:
        return lists
    kept = tuple([r for r in recipients if is_allowed(r, rules)] for recipients in lists)
    dropped = sum(map(len, lists)) - sum(map(len, kept))
    if dropped:  # the count only: recipient addresses are personal data
        logger.info("EMAIL_ALLOWLIST: suppressed %d of %d recipient(s)", dropped, sum(map(len, lists)))
    return kept


def is_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and (s.smtp_from or s.smtp_username))


def send(to: list[str], subject: str, body: str, reply_to: str | None = None, from_name: str | None = None,
         cc: list[str] | None = None, bcc: list[str] | None = None,
         attachments: list[tuple[str, bytes, str]] | None = None) -> None:
    """Send a plain-text email. Raises on failure; callers decide whether that matters.
    `from_name`: the sender's name in inboxes ("Acme Inc via Hourwisely"); the product's alone by default.
    `bcc` goes in the envelope only: no header names it, so no recipient sees who was copied.
    `attachments`: (file name, content, MIME type), e.g. an invoice PDF.
    With EMAIL_ALLOWLIST set, recipients not on it are dropped first; if nobody is left, nothing is sent
    and that counts as done (the outbox doesn't retry it)."""
    to, cc, bcc = _keep_allowed(to, cc or [], bcc or [])
    if not (to or cc or bcc):
        logger.info("EMAIL_ALLOWLIST: every recipient suppressed, nothing sent")
        return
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
        if not s.smtp_use_ssl and s.smtp_starttls:
            server.starttls(context=context)
        if s.smtp_username:
            server.login(s.smtp_username, s.smtp_password)
        server.send_message(msg, to_addrs=[*to, *(cc or []), *(bcc or [])])
