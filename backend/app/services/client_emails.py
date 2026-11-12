"""Client-facing one-off email (Phase 3 Step 3): invoice submission, PO request or amendment and,
in Phase 3, payment reminders. Each opens as a draft with the party's default To and CC and the
company's internal BCC list; an admin can edit every line before sending. A client contact is
refused in BCC, as in the defaults. Sending queues it through the outbox (retried there if the mail
server is down) and the draft becomes read-only. Approval reminders are not drafts: they go out
automatically (Step 5). Internal email is unchanged.

An invoice's email (related_kind "invoice_submission", made at Submit: Step 7b) carries that
submission's stored PDF, the exact document submitted; nobody can swap it. It can't be sent once
the client has rejected that submission.

A payment reminder (related_kind "payment_reminder", related_id = the invoice: Step 8) carries the
PDF of the invoice's latest submission, exactly as sent. It can be sent only while a reminder is
allowed (services/invoice_balance.py: overdue, no payment awaiting its check, no void today); each
send goes on the invoice's timeline."""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app import mailer
from app.errors import Conflict, InvalidInput, NotFound
from app.models import (AuditAction, ClientEmail, ClientEmailStatus, InvoiceEvent, MessageSource, Party, PartyContact,
                        User)
from app.repositories.client_emails import ClientEmailRepository
from app.repositories.invoices import InvoiceRepository
from app.repositories.parties import PartyRepository
from app.schemas import ClientEmailCreate, ClientEmailEdit, ClientEmailOut
from app import email_kinds
from app.services import activity, audit, contact_limits, contacts, email_outbox, invoice_balance
from app.services.invoice_pdf import file_name
from app.services.policies import company_today
from app.timeutil import as_utc


def _party(db: Session, party_id: int) -> Party:
    party = PartyRepository(db).get(party_id)
    if party is None:
        raise NotFound("Client not found")
    return party


def _email(db: Session, email_id: int) -> ClientEmail:
    email = ClientEmailRepository(db).get(email_id)
    if email is None:
        raise NotFound("Email not found")
    return email


INVOICE_SUBMISSION = "invoice_submission"  # related_kind of an invoice's email
PAYMENT_REMINDER = "payment_reminder"      # related_kind of a payment reminder (related_id: the invoice)


def _attachment(db: Session, e: ClientEmail) -> tuple[str, str]:
    """(storage key, file name) of the file the email carries; ("", "") for none."""
    if e.related_id is None:
        return "", ""
    if e.related_kind == INVOICE_SUBMISSION:
        sub = InvoiceRepository(db).submission(e.related_id)
    elif e.related_kind == PAYMENT_REMINDER:
        subs = InvoiceRepository(db).submissions(e.related_id)
        sub = subs[-1] if subs else None
    else:
        return "", ""
    return (sub.pdf_key, file_name(sub.number)) if sub and sub.pdf_key else ("", "")


def _out(e: ClientEmail, db: Session) -> ClientEmailOut:
    return ClientEmailOut(
        id=e.id, party_id=e.party_id, message_type=e.message_type, to=list(e.to_addresses), cc=list(e.cc_addresses),
        bcc=list(e.bcc_addresses), subject=e.subject, body=e.body, status=e.status,
        attachment_name=_attachment(db, e)[1],
        created_by_email=e.created_by_email, sent_by_email=e.sent_by_email, created_at=as_utc(e.created_at),
        sent_at=as_utc(e.sent_at) if e.sent_at else None,
    )


def list_for_party(db: Session, party_id: int) -> list[ClientEmailOut]:
    _party(db, party_id)
    return [_out(e, db) for e in ClientEmailRepository(db).for_party(party_id)]


def out(db: Session, email: ClientEmail) -> ClientEmailOut:
    return _out(email, db)


def create_draft(db: Session, actor: User, party_id: int, body: ClientEmailCreate, related_kind: str = "",
                 related_id: int | None = None,
                 addresses: tuple[list[str], list[str], list[str]] | None = None) -> ClientEmailOut:
    """A new draft addressed with the defaults for its message type (or `addresses`: To, CC, BCC)."""
    _party(db, party_id)
    to, cc, bcc = addresses or contacts.default_addresses(db, party_id, body.message_type)
    email = ClientEmailRepository(db).add(ClientEmail(
        party_id=party_id, message_type=body.message_type, to_addresses=to, cc_addresses=cc, bcc_addresses=bcc,
        subject=body.subject.strip(), body=body.body, status=ClientEmailStatus.DRAFT, related_kind=related_kind,
        related_id=related_id, created_by_email=actor.email))
    activity.record(actor.id, "client_email_drafted", party_id=party_id, client_email_id=email.id)
    return _out(email, db)


def _addresses(values: list[str]) -> list[str]:
    return list(dict.fromkeys(contacts.normalise(v) for v in values if v.strip()))


def _draft(db: Session, email_id: int) -> ClientEmail:
    email = _email(db, email_id)
    if email.status != ClientEmailStatus.DRAFT:
        raise Conflict("This email has been sent, so it can't be changed")
    return email


def edit_draft(db: Session, actor: User, email_id: int, body: ClientEmailEdit) -> ClientEmailOut:
    """Change To, CC, BCC, subject and body. A client contact is refused in BCC."""
    email = _draft(db, email_id)
    bcc = _addresses(body.bcc)
    contacts.check_bcc(db, bcc)
    email.to_addresses, email.cc_addresses, email.bcc_addresses = _addresses(body.to), _addresses(body.cc), bcc
    email.subject, email.body = body.subject.strip(), body.body
    ClientEmailRepository(db).save(email)
    activity.record(actor.id, "client_email_edited", party_id=email.party_id, client_email_id=email.id)
    return _out(email, db)


def send(db: Session, actor: User, email_id: int) -> ClientEmailOut:
    """Queue the draft for sending (the outbox retries if the mail server is down). It needs a To
    address, a subject and a body; BCC is checked again, as contacts may have changed."""
    email = _draft(db, email_id)
    if not email.to_addresses:
        raise InvalidInput("Add at least one address on the To line")
    if not email.subject.strip() or not email.body.strip():
        raise InvalidInput("Add a subject and a message before sending")
    contacts.check_bcc(db, list(email.bcc_addresses))
    if email.related_kind == INVOICE_SUBMISSION and email.related_id is not None:
        sub = InvoiceRepository(db).submission(email.related_id)
        if sub is None or sub.outcome == "rejected":
            raise Conflict("The client rejected this submission of the invoice, so this email can't be sent")
    invoice = None
    if email.related_kind == PAYMENT_REMINDER and email.related_id is not None:
        invoice = InvoiceRepository(db).get(email.related_id)
        blocked = "Invoice not found" if invoice is None else invoice_balance.reminder_block(
            db, invoice, company_today(db, email.company_id))
        if blocked:
            raise Conflict(f"This payment reminder can't be sent now: {blocked}")
    reached = _queue(db, email, actor.email, MessageSource.PERSON)
    note = contact_limits.person_note(db, email, reached)
    if invoice is not None:
        cc = f" (cc {', '.join(email.cc_addresses)})" if email.cc_addresses else ""
        InvoiceRepository(db).stage(InvoiceEvent(invoice_id=invoice.id, actor_email=actor.email,
                                                 text=f"Payment reminder sent to {', '.join(email.to_addresses)}{cc}"))
        audit.record_policy(db, actor, AuditAction.PAYMENT_REMINDER_SENT, f"Invoice {invoice.number}", invoice.id, {
            "to": list(email.to_addresses), "cc": list(email.cc_addresses)})
        InvoiceRepository(db).save()
    activity.record(actor.id, "client_email_sent", party_id=email.party_id, client_email_id=email.id)
    return _out(email, db).model_copy(update={"limit_note": note})


def require_mail() -> None:
    if not mailer.is_configured():
        raise Conflict("Email isn't set up on this server yet, so nothing can be sent")


def _queue(db: Session, email: ClientEmail, sender: str, source: str,
           proposal_id: int | None = None, category: str | None = None,
           at: datetime | None = None) -> list[PartyContact]:
    """Queue the email through the outbox, mark it sent and count it for each contact it reaches
    (services/contact_limits.py; commits), then try to deliver it. Returns the contacts counted."""
    require_mail()
    key, name = _attachment(db, email)
    outbox_id = email_outbox.queue(list(email.to_addresses), email.subject, email.body,
                                   email_kinds.client_kind(email.message_type),
                                   company_id=email.company_id, cc=list(email.cc_addresses),
                                   bcc=list(email.bcc_addresses), attachment_key=key, attachment_name=name)
    email.status, email.outbox_id = ClientEmailStatus.SENT, outbox_id
    email.sent_by_email, email.sent_at = sender, at or datetime.now(timezone.utc)
    db.flush()
    reached = contact_limits.record(db, email, source, proposal_id, now=email.sent_at, category=category)
    ClientEmailRepository(db).save(email)
    if outbox_id is not None:
        email_outbox.deliver(outbox_id)
    return reached


def send_now(db: Session, sender: str, party_id: int, message_type: str, to: list[str], cc: list[str], bcc: list[str],
             subject: str, body: str, related_kind: str = "", related_id: int | None = None, *,
             source: str, proposal_id: int | None = None, category: str | None = None,
             at: datetime | None = None) -> ClientEmail:
    """An email that goes out without a draft (approval requests; the daily send of approval
    reminders and accepted agent proposals, services/daily_messages.py). Kept in client_emails like
    any other client email, so its actions can be tracked. BCC is checked. `source`: who sent it,
    for the contact limits (MessageSource). `category`: see contact_limits.record. `at`: when it
    was sent (the daily send's time; now by default)."""
    require_mail()
    bcc = _addresses(bcc)
    contacts.check_bcc(db, bcc)
    email = ClientEmailRepository(db).add(ClientEmail(
        party_id=party_id, message_type=message_type, to_addresses=_addresses(to), cc_addresses=_addresses(cc),
        bcc_addresses=bcc, subject=subject, body=body, status=ClientEmailStatus.DRAFT, related_kind=related_kind,
        related_id=related_id, created_by_email=sender))
    _queue(db, email, sender, source, proposal_id, category, at)
    return email
