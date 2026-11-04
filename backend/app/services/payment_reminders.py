"""Payment reminders for overdue invoices (Phase 3 Step 8). Never sent automatically: an admin asks
for one, reviews the draft and sends it (services/client_emails.py).

* Only while a reminder is allowed (services/invoice_balance.py): the invoice is overdue, no payment
  for it awaits its check, and no payment applied to it was voided today.
* Addressed to the client's payment-reminder recipients (the invoice recipients when none are
  set). If the previous reminder had no response within escalation_after_days, the escalation
  contact is added in CC; every line stays editable. A response is a reply recorded on that
  reminder, or a payment recorded for the invoice since it was sent. A reply can carry a promised
  payment date: once that day has passed with no payment recorded since the reply, the next
  reminder escalates as if unanswered.
* The draft states the invoice number, PO number, amount due, due date and days overdue, and
  carries the PDF of the invoice's latest submission exactly as sent.
* Each send goes on the invoice's timeline (date, recipients, sender); a client's reply can be
  recorded there too."""
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.errors import Conflict, InvalidInput, NotFound
from app.models import ClientEmail, ClientEmailAction, ClientEmailActionKind, ClientEmailStatus, Invoice, MessageType, User
from app.policy.resolve import resolve_policy
from app.repositories.client_emails import ClientEmailRepository
from app.repositories.companies import CompanyRepository
from app.repositories.contacts import ContactRepository
from app.repositories.invoices import InvoiceRepository
from app.repositories.payments import PaymentRepository
from app.schemas import ClientEmailCreate, ClientEmailOut, ReminderReplyIn
from app.services import client_emails, contacts, invoice_balance
from app.services.invoice_build import event
from app.services.invoice_pdf import money
from app.services.policies import company_today
from app.timeutil import as_utc


def _invoice(db: Session, invoice_id: int) -> Invoice:
    invoice = InvoiceRepository(db).get(invoice_id)
    if invoice is None:
        raise NotFound("Invoice not found")
    return invoice


def _day(d) -> str:
    return d.strftime("%b %d, %Y").replace(" 0", " ")


def _last_sent(db: Session, invoice: Invoice) -> ClientEmail | None:
    sent = [e for e in ClientEmailRepository(db).related(client_emails.PAYMENT_REMINDER, invoice.id)
            if e.status == ClientEmailStatus.SENT and e.sent_at is not None]
    return sent[0] if sent else None


def _local_day(db: Session, company_id: int, at) -> date:
    return as_utc(at).astimezone(ZoneInfo(CompanyRepository(db).get(company_id).time_zone)).date()


def _paid_since(db: Session, invoice: Invoice, since, *, committed_only: bool = False) -> bool:
    return any(as_utc(a.created_at) >= as_utc(since) and (invoice_balance.committed(a) or not committed_only)
               for a in PaymentRepository(db).for_invoice(invoice.id))


def unanswered(db: Session, invoice: Invoice, today) -> bool:
    """The last reminder sent went escalation_after_days or more without a response, or the client's
    reply promised a payment date that has passed with no payment recorded since the reply."""
    emails = ClientEmailRepository(db)
    last = _last_sent(db, invoice)
    if last is None:
        return False
    replies = emails.replies(last.id)
    if replies:  # answered; escalated only if the latest reply's promised date has passed unpaid
        latest = replies[0]
        return (latest.promised_on is not None and latest.promised_on < today
                and not _paid_since(db, invoice, latest.created_at, committed_only=True))
    sent_on = _local_day(db, invoice.company_id, last.sent_at)
    days = int(resolve_policy(db, party_id=invoice.party_id, as_of=today).get("escalation_after_days"))
    if (today - sent_on).days < days or emails.has_actions(last.id):
        return False
    return not _paid_since(db, invoice, last.sent_at)


def _addresses(db: Session, invoice: Invoice, today) -> tuple[list[str], list[str], list[str]]:
    to, cc, bcc = contacts.default_addresses(db, invoice.party_id, MessageType.PAYMENT_REMINDER)
    if not to:
        to, invoice_cc, _ = contacts.default_addresses(db, invoice.party_id, MessageType.INVOICE_SUBMISSION)
        cc = cc or invoice_cc
    if unanswered(db, invoice, today):
        listed = {contacts.normalise(e) for e in to + cc}
        cc = cc + [c.email for c in ContactRepository(db).for_party(invoice.party_id)
                   if c.active and c.is_escalation and c.email and contacts.normalise(c.email) not in listed]
    return to, cc, bcc


def draft(db: Session, actor: User, invoice_id: int) -> ClientEmailOut:
    """A payment reminder draft for an overdue invoice (an unsent one is reused)."""
    invoice = _invoice(db, invoice_id)
    today = company_today(db, actor.company_id)
    blocked = invoice_balance.reminder_block(db, invoice, today)
    if blocked:
        raise Conflict(blocked)
    existing = ClientEmailRepository(db).related(client_emails.PAYMENT_REMINDER, invoice.id)
    if existing and existing[0].status == ClientEmailStatus.DRAFT:
        return client_emails.out(db, existing[0])
    paid = invoice_balance.paid_cents(db, invoice.id)
    due = invoice.total_cents - paid
    late = (today - invoice.due_date).days
    lines = ["Hello,", "",
             f"Our records show that invoice {invoice.number} is overdue. Could you let us know when it will be paid?", "",
             f"Invoice: {invoice.number}"]
    if invoice.po_number:
        lines.append(f"PO number: {invoice.po_number}")
    lines += [f"Amount due: {invoice.currency} {money(due)}" +
              (f" (of {invoice.currency} {money(invoice.total_cents)}; {money(paid)} received)" if paid else ""),
              f"Due date: {_day(invoice.due_date)}",
              f"Days overdue: {late}", "",
              "The invoice is attached again. If you have already paid it, please send us the payment date and reference.",
              "", "Thank you,", actor.full_name or actor.email, invoice.seller_name]
    return client_emails.create_draft(db, actor, invoice.party_id, ClientEmailCreate(
        message_type=MessageType.PAYMENT_REMINDER, subject=f"Payment reminder: invoice {invoice.number} is overdue",
        body="\n".join(lines)), related_kind=client_emails.PAYMENT_REMINDER, related_id=invoice.id,
        addresses=_addresses(db, invoice, today))


def record_reply(db: Session, actor: User, invoice_id: int, email_id: int, body: ReminderReplyIn) -> None:
    """The client answered a reminder: recorded on it (so the next one isn't escalated) and on the timeline."""
    invoice = _invoice(db, invoice_id)
    repo = ClientEmailRepository(db)
    email = repo.get(email_id)
    if email is None or email.related_kind != client_emails.PAYMENT_REMINDER or email.related_id != invoice.id:
        raise NotFound("Reminder not found")
    if email.status != ClientEmailStatus.SENT:
        raise Conflict("Record a reply once the reminder has been sent")
    note = body.note.strip()
    if body.promised_on is not None and body.promised_on < _local_day(db, invoice.company_id, email.sent_at):
        raise InvalidInput("The promised payment date can't be before the reminder was sent")
    repo.add_action(ClientEmailAction(client_email_id=email.id, action=ClientEmailActionKind.REPLY_RECORDED, note=note,
                                      actor_email=actor.email, promised_on=body.promised_on))
    promise = f" (promised payment by {_day(body.promised_on)})" if body.promised_on else ""
    event(db, invoice, actor, f"The client replied to the payment reminder: {note}{promise}")
    InvoiceRepository(db).save()
