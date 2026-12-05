"""Invoice checks and lifecycle (Phase 3 Step 7).

    Draft → Ready (every check passes) → Submitted → Accepted | Rejected (back to Draft: fix and
    resubmit) → Paid (Step 8: confirmed payments cover the total, accepted or not). An open invoice
    (draft or ready) can be voided; its lines are free again. Partially paid, Overdue (past the due
    date, not paid) and Expired (the client's window passed, where missed_window_effect = void) are
    computed, never stored.

Ready checks: the invoice bills exactly the confirmed hours and expenses its group would bill now
(short and over billing are refused: rebuild it); every hours line has a bill rate; the PO's terms
and rate differences are resolved; tax doesn't apply (not supported yet); both sides' legal names
and addresses are filled in; every expense line's receipt is there; the window hasn't expired.

Submission allocates the number (company invoice_number_format, unique and never reused, also
under concurrent submissions) unless the invoice keeps the number of a rejected submission
(resubmission_numbering = same). The invoice date is the day it is submitted, in the company's
time zone; the due date follows the client's terms ("from receipt" terms wait for the receipt date,
recorded later: it can be corrected with a reason). The
seller, bill-to party, PO number and terms are copied in then. With the second-person check on,
whoever built the invoice can't submit it. After a change of bank details, the first invoice to
each client that shows them must be submitted with "Confirm" ticked. Everything is audited.

At submission the PDF is generated (services/invoice_pdf.py) and stored as the exact document sent:
one file per submission, never rewritten, its SHA-256 kept to prove it. An optional email draft to
the client's invoice recipients carries that file (services/client_emails.py).
"""
import hashlib
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app import storage
from app.db import session_factory
from app.errors import Conflict, InvalidInput, NotFound
from app.images import mime_for
from app.models import (
    AllocationStatus, AuditAction, Company, Invoice, InvoiceLineKind, InvoiceStatus, InvoiceSubmission, MessageType, Party,
    PaymentAllocation, PaymentStatus, User,
)
from app.policy.engine import payment_due_date, submission_deadline
from app.policy.periods import Period
from app.policy.resolve import ResolvedPolicy, resolve_policy
from app.read_only import reading
from app.repositories.client_emails import ClientEmailRepository
from app.repositories.companies import CompanyRepository
from app.repositories.invoices import InvoiceRepository
from app.repositories.purchase_orders import PurchaseOrderRepository
from app.repositories.payments import PaymentRepository
from app.repositories.receipts import ReceiptRepository
from app.schemas import (
    ClientEmailCreate, InvoiceDetailOut, InvoiceEventOut, InvoiceLineOut, InvoiceOut, InvoicePaymentOut, InvoiceReasonIn,
    InvoiceSubmissionOut, InvoiceSubmitIn, PaymentReminderOut, ReceiptDateIn,
)
from app.services import audit, bank_details, client_emails, invoice_balance, invoice_pdf, purchase_orders
from app.services.invoice_build import consultant_names, event, label, party_or_404, plan
from app.services.policies import company_today
from app.tenancy import scope_to_company
from app.timeutil import as_utc

SYSTEM = "System"  # the actor of what nobody did by hand (an invoice expiring)

_TOKEN = re.compile(r"\{(YYYY|seq|seq:[1-8])\}")


def _invoice(db: Session, invoice_id: int) -> Invoice:
    invoice = InvoiceRepository(db).get(invoice_id)
    if invoice is None:
        raise NotFound("Invoice not found")
    return invoice


def _company(db: Session, company_id: int) -> Company:
    company = CompanyRepository(db).get(company_id)
    if company is None:
        raise NotFound("Company not found")
    return company


def _policy(db: Session, invoice: Invoice, day: date) -> ResolvedPolicy:
    return resolve_policy(db, party_id=invoice.party_id, as_of=day)


def deadline(db: Session, invoice: Invoice) -> date | None:
    return submission_deadline(invoice.period_end, _policy(db, invoice, invoice.period_end))


def expired(db: Session, invoice: Invoice, today: date) -> bool:
    """Not submitted by the end of a client window that voids late invoices."""
    if invoice.status not in InvoiceStatus.OPEN:
        return False
    last = deadline(db, invoice)
    return (last is not None and today > last
            and _policy(db, invoice, invoice.period_end).get("missed_window_effect") == "void")


def record_expiry(db: Session, invoice: Invoice, today: date) -> bool:
    """The first time an invoice is seen expired, record when: the start of the day after its
    deadline, in the company's time zone. Kept when the invoice is later voided or rebuilt, so the
    invoices lost to missed deadlines can be counted. Staged with a timeline event and an audit
    entry; the caller commits. Returns whether it was recorded now. Never during an agent's read
    (app/read_only.py): agent reads don't write; the mail worker and the pages record it."""
    if reading(db) or invoice.expired_at is not None or not expired(db, invoice, today):
        return False
    last = deadline(db, invoice)
    zone = ZoneInfo(_company(db, invoice.company_id).time_zone)
    invoice.expired_at = datetime.combine(last + timedelta(days=1), time(), tzinfo=zone).astimezone(timezone.utc)
    event(db, invoice, SYSTEM, f"Expired: the client's submission window closed on {last.isoformat()}")
    audit.record_policy(db, SYSTEM, AuditAction.INVOICE_EXPIRED, label(invoice, party_or_404(db, invoice.party_id)),
                        invoice.id, {"deadline": last.isoformat()}, company_id=invoice.company_id)
    return True


def record_expiries() -> int:
    """Record every expiry that is due, company by company (the mail worker runs this), so an
    expiry is kept even if nobody opens the invoice before it is voided. Returns how many."""
    with session_factory()() as db:  # a system session: every company's open invoices
        open_ = [(i.id, i.company_id) for i in InvoiceRepository(db).all() if i.status in InvoiceStatus.OPEN]
    done = 0
    for company_id in sorted({c for _, c in open_}):
        with session_factory()() as db:
            scope_to_company(db, company_id)
            today = company_today(db, company_id)
            repo = InvoiceRepository(db)
            found = [i for i in (repo.get(n) for n, c in open_ if c == company_id) if i is not None]
            done += sum(record_expiry(db, i, today) for i in found)
            repo.save()
    return done


# ---------------------------------------------------------------- checks
def _billed_now(invoice: Invoice) -> tuple[dict, set[int]]:
    minutes: dict = {}
    for line in invoice.lines:
        for d in line.days:
            minutes[(d.assignment_id, d.work_date, d.kind)] = minutes.get((d.assignment_id, d.work_date, d.kind), 0) + d.minutes
    return minutes, {line.receipt_id for line in invoice.lines if line.receipt_id is not None}


def problems(db: Session, invoice: Invoice, today: date) -> list[str]:
    """Why the invoice can't be Ready (empty: it can)."""
    out: list[str] = []
    party = party_or_404(db, invoice.party_id)
    group = plan(db, invoice.party_id, Period(invoice.period_start, invoice.period_end), (invoice.id,)).get(
        invoice.purchase_order_id)
    expected = {(p.assignment_id, p.work_date, p.kind): m for p, m in group.billable} if group else {}
    receipts = {x.receipt_id for x in group.expenses} if group else set()
    minutes, billed_receipts = _billed_now(invoice)
    if sum(minutes.values()) < sum(expected.values()) or receipts - billed_receipts:
        out.append("More confirmed hours or expenses are waiting: rebuild the invoice to include them")
    elif minutes != expected or billed_receipts != receipts:
        out.append("Some hours or expenses on it are no longer confirmed or billable: rebuild the invoice")
    if not any(not line.held for line in invoice.lines):
        out.append("Nothing on it to bill")
    if any(line.kind != InvoiceLineKind.EXPENSE and not line.held and line.rate_cents is None for line in invoice.lines):
        out.append("Some hours have no bill rate: add the assignment's rate and rebuild")
    if invoice.purchase_order_id is not None:
        po = PurchaseOrderRepository(db).get(invoice.purchase_order_id)
        out += [f"PO {po.number}: {flag}. Resolve it on the PO" for flag in purchase_orders.open_flags(db, po, today)]
    if _policy(db, invoice, invoice.period_end).get("tax_applicable"):
        out.append("Tax applies to this client: tax isn't supported yet")
    company = _company(db, invoice.company_id)
    if not company.legal_name.strip() or not company.address.strip():
        out.append("Add your company's legal name and address (Company page)")
    if not party.legal_name.strip() or not party.address.strip():
        out.append(f"Add {party.name}'s legal name and address")
    for line in invoice.lines:
        if line.receipt_id is not None:
            receipt = ReceiptRepository(db).get(line.receipt_id)
            if receipt is None or not storage.image_exists(receipt.image_path):
                out.append(f"The receipt of \"{line.description}\" is missing")
    if expired(db, invoice, today):
        out.append(f"The client's submission window closed on {deadline(db, invoice)}: this invoice has expired")
    return out


# ---------------------------------------------------------------- reading
def _display_status(db: Session, invoice: Invoice, today: date, found: list[str], paid: int) -> str:
    if invoice.status in InvoiceStatus.OPEN:
        if expired(db, invoice, today):
            return "expired"
        return "blocked" if found else invoice.status
    if invoice_balance.overdue(invoice, paid, today):
        return "overdue"
    if invoice.status in (InvoiceStatus.SUBMITTED, InvoiceStatus.ACCEPTED) and paid > 0:
        return "partially_paid"
    return invoice.status


def _po_number(db: Session, invoice: Invoice) -> str:
    if invoice.po_number or invoice.purchase_order_id is None:
        return invoice.po_number
    po = PurchaseOrderRepository(db).get(invoice.purchase_order_id)
    return po.number if po else ""


def _expired_on(db: Session, invoice: Invoice) -> date | None:
    if invoice.expired_at is None:
        return None
    return as_utc(invoice.expired_at).astimezone(ZoneInfo(_company(db, invoice.company_id).time_zone)).date()


def _people(db: Session, invoice: Invoice, names: dict[int, str] | None = None) -> list[str]:
    """The consultants on the invoice's lines, by name (`names`: {assignment id: name}, cached)."""
    names = names if names is not None else consultant_names(db, invoice.party_id)
    return sorted({names[line.assignment_id] for line in invoice.lines if line.assignment_id in names})


def to_out(db: Session, invoice: Invoice, today: date, party: Party | None = None, paid: int | None = None,
           names: dict[int, str] | None = None) -> InvoiceOut:
    party = party or party_or_404(db, invoice.party_id)
    found = problems(db, invoice, today) if invoice.status in InvoiceStatus.OPEN else []
    paid = invoice_balance.paid_cents(db, invoice.id) if paid is None else paid
    return InvoiceOut(
        id=invoice.id, number=invoice.number, party_id=party.id, client_name=party.name,
        purchase_order_id=invoice.purchase_order_id, po_number=_po_number(db, invoice),
        period_start=invoice.period_start, period_end=invoice.period_end, status=invoice.status,
        display_status=_display_status(db, invoice, today, found, paid), total_cents=invoice.total_cents,
        held_cents=sum(line.amount_cents for line in invoice.lines if line.held), currency=invoice.currency,
        invoice_date=invoice.invoice_date, due_date=invoice.due_date, received_on=invoice.received_on,
        expired_at=invoice.expired_at, expired_on=_expired_on(db, invoice), people=_people(db, invoice, names), paid_cents=paid, balance_cents=invoice.total_cents - paid, submission_deadline=deadline(db, invoice),
        supplements_invoice_id=invoice.supplements_invoice_id, partial=invoice.partial,
        partial_reason=invoice.partial_reason, prepared_by_email=invoice.prepared_by_email, problems=found)


def list_invoices(db: Session, actor: User) -> list[InvoiceOut]:
    today = company_today(db, actor.company_id)
    parties: dict[int, Party] = {}
    names: dict[int, dict[int, str]] = {}
    paid = PaymentRepository(db).paid_by_invoice()
    repo = InvoiceRepository(db)
    invoices = repo.all()
    if sum(record_expiry(db, i, today) for i in invoices):  # seen expired now: kept from here on
        repo.save()
    out = []
    for invoice in invoices:
        party = parties.setdefault(invoice.party_id, party_or_404(db, invoice.party_id))
        if invoice.party_id not in names:
            names[invoice.party_id] = consultant_names(db, invoice.party_id)
        out.append(to_out(db, invoice, today, party, paid.get(invoice.id, 0), names[invoice.party_id]))
    return out


def _rules(db: Session, invoice: Invoice) -> list[str]:
    policy = _policy(db, invoice, invoice.period_end)
    frequency = str(policy.get("invoice_frequency")).replace("_", "-")
    terms = f"Net {policy.get('payment_terms_days')}" + (
        " from the day the client receives the invoice" if policy.get("terms_counted_from") == "receipt_date" else "")
    out = [f"Billed {frequency}: {invoice.period_start} to {invoice.period_end}", f"Payment terms: {terms}",
           f"Overtime billed at {policy.get('overtime_multiplier')}× the bill rate" if policy.get("overtime_billable")
           else "Overtime isn't billed"]
    expenses = policy.get("expenses_billable")
    if expenses == "yes":
        out.append(f"Expenses billed in full, markup {policy.get('expense_markup_pct')}%")
    elif expenses == "some":
        out.append(f"Expenses billed: {', '.join(policy.get('billable_expense_categories') or [])}; "
                   f"markup {policy.get('expense_markup_pct')}%")
    if any(line.held for line in invoice.lines):
        out.append("Hours above the PO cap are held until the PO is amended")
    if invoice.partial:
        out.append(f"Built before every day was confirmed: {invoice.partial_reason}")
    out.append(f"Client policy as of {invoice.period_end}")
    return out


def bank_confirmation_needed(db: Session, invoice: Invoice, today: date) -> bool:
    """Bank details changed and no invoice showing them has gone to this client, confirmed, since."""
    company = _company(db, invoice.company_id)
    if company.bank_changed_at is None or not company.bank_details_encrypted:
        return False
    if not _policy(db, invoice, today).get("show_bank_details"):
        return False
    return not any(s.bank_confirmed for s in InvoiceRepository(db).submissions_to_party_since(
        invoice.party_id, company.bank_changed_at))


def detail(db: Session, actor: User, invoice_id: int) -> InvoiceDetailOut:
    invoice = _invoice(db, invoice_id)
    today = company_today(db, actor.company_id)
    repo = InvoiceRepository(db)
    if record_expiry(db, invoice, today):
        repo.save()
    receipts = ReceiptRepository(db)
    emails = ClientEmailRepository(db)
    company = _company(db, invoice.company_id)
    lines = [InvoiceLineOut(
        id=line.id, kind=line.kind, assignment_id=line.assignment_id, description=line.description,
        minutes=line.minutes, rate_cents=None if line.rate_cents is None else str(line.rate_cents.normalize()),
        amount_cents=line.amount_cents, held=line.held, receipt_id=line.receipt_id,
        receipt_user_id=(r.user_id if line.receipt_id and (r := receipts.get(line.receipt_id)) else None),
        cost_cents=line.cost_cents, markup_pct=line.markup_pct) for line in invoice.lines]
    subs = [InvoiceSubmissionOut(
        attempt=s.attempt, number=s.number, invoice_date=s.invoice_date, due_date=s.due_date, total_cents=s.total_cents,
        channel=s.channel, reference=s.reference, submitted_by_email=s.submitted_by_email, submitted_at=s.submitted_at,
        has_pdf=bool(s.pdf_key), email_draft_id=(e.id if (e := emails.latest_related(
            client_emails.INVOICE_SUBMISSION, s.id)) else None), bank_confirmed=s.bank_confirmed, outcome=s.outcome, reason=s.reason,
        number_voided=s.number_voided, decided_by_email=s.decided_by_email, decided_at=s.decided_at)
        for s in repo.submissions(invoice.id)]
    events = [InvoiceEventOut(at=e.created_at, actor_email=e.actor_email, text=e.text) for e in repo.events(invoice.id)]
    needed = invoice.status in InvoiceStatus.OPEN and bank_confirmation_needed(db, invoice, today)
    payments = [InvoicePaymentOut(
        payment_id=a.payment_id, allocation_id=a.id, received_on=a.payment.received_on, method=a.payment.method,
        reference=a.payment.reference, amount_cents=a.amount_cents, state=_payment_state(a))
        for a in PaymentRepository(db).for_invoice(invoice.id)]
    reminders = [PaymentReminderOut(
        email_id=e.id, status=e.status, to=list(e.to_addresses), cc=list(e.cc_addresses),
        created_by_email=e.created_by_email, sent_by_email=e.sent_by_email, sent_at=e.sent_at,
        replied=emails.has_actions(e.id),
        promised_on=(r[0].promised_on if (r := emails.replies(e.id)) else None))
        for e in emails.related(client_emails.PAYMENT_REMINDER, invoice.id)]
    return InvoiceDetailOut(
        **to_out(db, invoice, today).model_dump(), lines=lines, rules=_rules(db, invoice), submissions=subs,
        events=events, default_channel=str(_policy(db, invoice, today).get("submission_channel")),
        bank_confirmation_needed=needed,
        bank_changed_on=company.bank_changed_at.date() if needed and company.bank_changed_at else None,
        terms_from_receipt=terms_from_receipt(db, invoice, today), payments=payments, reminders=reminders,
        reminder_block=invoice_balance.reminder_block(db, invoice, today))


def _payment_state(a: PaymentAllocation) -> str:
    p = a.payment
    if p.status == PaymentStatus.VOID:
        return "void"
    if a.status == AllocationStatus.REMOVED:
        return "removed"
    if p.status == PaymentStatus.AWAITING_CHECK or a.status == AllocationStatus.PENDING:
        return "awaiting_check"
    if a.removal_requested_at is not None:
        return "removal_requested"
    return "void_requested" if p.void_requested_at is not None else "counted"


def terms_from_receipt(db: Session, invoice: Invoice, today: date) -> bool:
    """The client's terms count from the day it receives the invoice (as of the invoice date)."""
    return _policy(db, invoice, invoice.invoice_date or today).get("terms_counted_from") == "receipt_date"


# ---------------------------------------------------------------- lifecycle
def mark_ready(db: Session, actor: User, invoice_id: int) -> Invoice:
    invoice = _invoice(db, invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise Conflict("Only a draft can be marked Ready")
    found = problems(db, invoice, company_today(db, actor.company_id))
    if found:
        raise Conflict("Not ready: " + "; ".join(found))
    invoice.status = InvoiceStatus.READY
    party = party_or_404(db, invoice.party_id)
    event(db, invoice, actor, "Marked Ready: every check passed")
    audit.record_policy(db, actor, AuditAction.INVOICE_READY, label(invoice, party), invoice.id, {})
    InvoiceRepository(db).save()
    return invoice


def format_number(fmt: str, year: int, seq: int) -> str:
    def token(m: re.Match) -> str:
        name = m.group(1)
        if name == "YYYY":
            return str(year)
        return str(seq).zfill(int(name.split(":")[1]) if ":" in name else 0)
    return _TOKEN.sub(token, fmt)


def allocate_number(db: Session, year: int) -> str:
    """The next number of the year from the company's format. The counter row stays locked until the
    transaction commits; a number already taken (the format changed) is skipped."""
    repo = InvoiceRepository(db)
    fmt = str(resolve_policy(db, as_of=date(year, 12, 31)).get("invoice_number_format"))
    counter = repo.lock_counter(year)
    while True:
        counter.last_seq += 1
        number = format_number(fmt, year, counter.last_seq)
        if not repo.number_taken(number):
            return number


def _terms_text(policy: ResolvedPolicy) -> str:
    days = policy.get("payment_terms_days")
    return f"Net {days} from receipt" if policy.get("terms_counted_from") == "receipt_date" else f"Net {days}"


def submit(db: Session, actor: User, invoice_id: int, body: InvoiceSubmitIn) -> Invoice:
    invoice = _invoice(db, invoice_id)
    if invoice.status != InvoiceStatus.READY:
        raise Conflict("Only a Ready invoice can be submitted")
    today = company_today(db, actor.company_id)
    found = problems(db, invoice, today)
    if found:
        raise Conflict("It can't be submitted: " + "; ".join(found))
    company = _company(db, actor.company_id)
    if company.second_person_check and invoice.prepared_by_id == actor.id:
        raise Conflict("Second-person check: someone other than the person who built this invoice must submit it")
    if body.channel == "portal" and not body.reference.strip():
        raise InvalidInput("Enter the portal's reference for this invoice")
    if body.email_draft and body.channel != "email":
        raise InvalidInput("An email draft is only for invoices sent by email")
    if bank_confirmation_needed(db, invoice, today) and not body.confirm_bank_details:
        raise Conflict(f"Bank details changed on {company.bank_changed_at.date()}. Confirm them before sending")
    party = party_or_404(db, invoice.party_id)
    policy = _policy(db, invoice, today)
    if invoice.number is None:
        invoice.number = allocate_number(db, today.year)
    invoice.invoice_date = today
    invoice.due_date = payment_due_date(today, None, policy)
    invoice.seller_name, invoice.seller_address = company.legal_name.strip(), company.address.strip()
    invoice.buyer_name, invoice.buyer_address = party.legal_name.strip(), party.address.strip()
    invoice.po_number, invoice.terms_text = _po_number(db, invoice), _terms_text(policy)
    repo = InvoiceRepository(db)
    submission = InvoiceSubmission(
        invoice_id=invoice.id, attempt=len(repo.submissions(invoice.id)) + 1, number=invoice.number,
        invoice_date=today, due_date=invoice.due_date, total_cents=invoice.total_cents, channel=body.channel,
        reference=body.reference.strip(), submitted_by_id=actor.id, submitted_by_email=actor.email,
        bank_confirmed=body.confirm_bank_details and bank_confirmation_needed(db, invoice, today))
    repo.stage(submission)
    pdf = invoice_pdf.render(_document(db, invoice, company, policy))
    submission.pdf_sha256 = hashlib.sha256(pdf).hexdigest()
    submission.pdf_key = storage.save_company_file(
        company.id, f"invoices/{invoice.id}/{submission.attempt}-{submission.pdf_sha256[:16]}.pdf", pdf)
    invoice.status = InvoiceStatus.SUBMITTED
    via = "a portal" if body.channel == "portal" else "email"
    event(db, invoice, actor, f"Submitted as {invoice.number} by {via}" +
          (f" (reference {submission.reference})" if submission.reference else ""))
    audit.record_policy(db, actor, AuditAction.INVOICE_SUBMITTED, label(invoice, party), invoice.id, {
        "number": invoice.number, "invoice_date": today.isoformat(), "total_cents": invoice.total_cents,
        "channel": body.channel, "reference": submission.reference, "pdf_sha256": submission.pdf_sha256})
    repo.save()
    if body.email_draft:
        _email_draft(db, actor, invoice, submission)
    return invoice


def _document(db: Session, invoice: Invoice, company: Company, policy: ResolvedPolicy) -> invoice_pdf.InvoiceDocument:
    """What the PDF shows, from the values just copied in at submission. Held lines are left off."""
    lines, receipts = [], []
    for line in invoice.lines:
        if line.held:
            continue
        if line.kind == InvoiceLineKind.EXPENSE:
            markup = line.markup_pct if line.markup_pct not in ("", "0") else ""
            lines.append(invoice_pdf.Line(line.description, f"Cost {invoice_pdf.money(line.cost_cents)} + {markup}% markup"
                                          if markup else "", amount_cents=line.amount_cents))
            receipt = ReceiptRepository(db).get(line.receipt_id) if line.receipt_id else None
            found = receipt is not None and storage.image_exists(receipt.image_path)
            receipts.append(invoice_pdf.Receipt(line.description, storage.read_image(receipt.image_path) if found else None,
                                                mime_for(receipt.image_path) if found else ""))
        else:
            lines.append(invoice_pdf.Line(line.description, quantity=f"{line.minutes / 60:,.2f}",
                                          rate=invoice_pdf.rate(line.rate_cents), amount_cents=line.amount_cents))
    original = InvoiceRepository(db).get(invoice.supplements_invoice_id) if invoice.supplements_invoice_id else None
    logo = company.logo_path if company.logo_path and storage.image_exists(company.logo_path) else ""
    return invoice_pdf.InvoiceDocument(
        number=invoice.number or "", invoice_date=invoice.invoice_date, due_date=invoice.due_date,
        terms_text=invoice.terms_text, period_start=invoice.period_start, period_end=invoice.period_end,
        currency=invoice.currency, seller_name=invoice.seller_name, seller_address=invoice.seller_address,
        buyer_name=invoice.buyer_name, buyer_address=invoice.buyer_address, total_cents=invoice.total_cents,
        po_number=invoice.po_number, supplements_number=(original.number or "") if original else "",
        brand_name=company.display_name or company.name, logo_png=storage.read_image(logo) if logo else None,
        color=company.primary_color, lines=lines, receipts=receipts,
        bank=bank_details.reveal(company) if policy.get("show_bank_details") else None)


def _day(d: date) -> str:
    return d.strftime("%b %d, %Y").replace(" 0", " ")


def _email_draft(db: Session, actor: User, invoice: Invoice, submission: InvoiceSubmission) -> None:
    """A draft to the client's invoice recipients, carrying the stored PDF. An admin reviews and sends it."""
    po = f" under PO {invoice.po_number}" if invoice.po_number else ""
    body = "\n".join([
        "Hello,", "",
        f"Please find attached invoice {invoice.number} for work from {_day(invoice.period_start)} to "
        f"{_day(invoice.period_end)}{po}.", "",
        f"Amount: {invoice.currency} {invoice_pdf.money(invoice.total_cents)}",
        f"Due: {_day(invoice.due_date) if invoice.due_date else invoice.terms_text}", "",
        "Thank you,", actor.full_name or actor.email, invoice.seller_name])
    client_emails.create_draft(db, actor, invoice.party_id, ClientEmailCreate(
        message_type=MessageType.INVOICE_SUBMISSION, subject=f"Invoice {invoice.number} from {invoice.seller_name}",
        body=body), related_kind=client_emails.INVOICE_SUBMISSION, related_id=submission.id)


def pdf_file(db: Session, invoice_id: int, attempt: int) -> tuple[bytes, str]:
    """The PDF of one submission, exactly as sent, and its file name. Refused if the stored file no
    longer matches the hash recorded at submission."""
    invoice = _invoice(db, invoice_id)
    sub = next((s for s in InvoiceRepository(db).submissions(invoice.id) if s.attempt == attempt), None)
    if sub is None or not sub.pdf_key or not storage.image_exists(sub.pdf_key):
        raise NotFound("PDF not found")
    data = storage.read_image(sub.pdf_key)
    if hashlib.sha256(data).hexdigest() != sub.pdf_sha256:
        raise Conflict("The stored PDF doesn't match the one submitted. Contact support")
    return data, invoice_pdf.file_name(sub.number)


def _last_submission(db: Session, invoice: Invoice) -> InvoiceSubmission:
    return InvoiceRepository(db).submissions(invoice.id)[-1]


def accept(db: Session, actor: User, invoice_id: int) -> Invoice:
    invoice = _invoice(db, invoice_id)
    if invoice.status != InvoiceStatus.SUBMITTED:
        raise Conflict("Only a submitted invoice can be accepted")
    sub = _last_submission(db, invoice)
    sub.outcome, sub.decided_by_email, sub.decided_at = "accepted", actor.email, datetime.now(timezone.utc)
    invoice.status = InvoiceStatus.ACCEPTED
    party = party_or_404(db, invoice.party_id)
    event(db, invoice, actor, "Accepted by the client")
    audit.record_policy(db, actor, AuditAction.INVOICE_ACCEPTED, label(invoice, party), invoice.id,
                        {"number": invoice.number})
    InvoiceRepository(db).save()
    return invoice


def reject(db: Session, actor: User, invoice_id: int, body: InvoiceReasonIn) -> Invoice:
    """The client rejected it: back to Draft to fix and resubmit. resubmission_numbering "same"
    keeps the number; "new" voids it (kept in the history) and the next submission gets a new one."""
    invoice = _invoice(db, invoice_id)
    if invoice.status != InvoiceStatus.SUBMITTED:
        raise Conflict("Only a submitted invoice can be rejected")
    if any(invoice_balance.committed(a) for a in PaymentRepository(db).for_invoice(invoice.id)):
        raise Conflict("Payments are applied to this invoice: remove them (or void the payments) first")
    party = party_or_404(db, invoice.party_id)
    sub = _last_submission(db, invoice)
    sub.outcome, sub.reason = "rejected", body.reason.strip()
    sub.decided_by_email, sub.decided_at = actor.email, datetime.now(timezone.utc)
    numbering = _policy(db, invoice, company_today(db, actor.company_id)).get("resubmission_numbering")
    number = invoice.number
    if numbering == "new":
        sub.number_voided = True
        invoice.number = None
    invoice.status, invoice.invoice_date, invoice.due_date, invoice.received_on = InvoiceStatus.DRAFT, None, None, None
    kept = "number kept" if numbering != "new" else f"number {number} voided"
    event(db, invoice, actor, f"Rejected by the client: {sub.reason} ({kept})")
    audit.record_policy(db, actor, AuditAction.INVOICE_REJECTED, label(invoice, party) if invoice.number else
                        f"Invoice {number} ({party.name})", invoice.id,
                        {"number": number, "reason": sub.reason, "numbering": numbering})
    InvoiceRepository(db).save()
    return invoice


def void(db: Session, actor: User, invoice_id: int, body: InvoiceReasonIn) -> Invoice:
    """Discard an open invoice; its hours and expenses can be billed again. A number it carried
    (from a rejected submission) is never reused."""
    invoice = _invoice(db, invoice_id)
    if invoice.status not in InvoiceStatus.OPEN:
        raise Conflict("Only a draft or Ready invoice can be voided")
    party = party_or_404(db, invoice.party_id)
    record_expiry(db, invoice, company_today(db, actor.company_id))  # an expired invoice stays counted as lost
    invoice.status = InvoiceStatus.VOID
    event(db, invoice, actor, f"Voided: {body.reason.strip()}")
    audit.record_policy(db, actor, AuditAction.INVOICE_VOIDED, label(invoice, party), invoice.id,
                        {"reason": body.reason.strip()})
    InvoiceRepository(db).save()
    return invoice


def record_receipt_date(db: Session, actor: User, invoice_id: int, body: ReceiptDateIn) -> Invoice:
    """The day the client received the invoice, for "from receipt" terms: the due date is set from
    it. It can't be before the invoice date or in the future; correcting it needs a reason. Audited."""
    invoice = _invoice(db, invoice_id)
    if invoice.status not in InvoiceStatus.SENT or invoice.invoice_date is None:
        raise Conflict("Record the receipt date once the invoice is submitted")
    today = company_today(db, actor.company_id)
    if not terms_from_receipt(db, invoice, today):
        raise Conflict("This client's terms count from the invoice date, so the due date is already set")
    if body.received_on < invoice.invoice_date:
        raise InvalidInput(f"The client can't have received it before the invoice date ({invoice.invoice_date})")
    if body.received_on > today:
        raise InvalidInput("The receipt date can't be in the future")
    before, reason = invoice.received_on, body.reason.strip()
    if before == body.received_on:
        return invoice
    if before is not None and len(reason) < 3:
        raise InvalidInput("Give a reason for correcting the receipt date")
    invoice.received_on = body.received_on
    invoice.due_date = payment_due_date(invoice.invoice_date, body.received_on, _policy(db, invoice, invoice.invoice_date))
    party = party_or_404(db, invoice.party_id)
    due = f"due {_day(invoice.due_date)}"
    event(db, invoice, actor, f"The client received it on {_day(body.received_on)}: {due}" if before is None else
          f"Receipt date corrected from {_day(before)} to {_day(body.received_on)} ({reason}): {due}")
    audit.record_policy(db, actor, AuditAction.INVOICE_RECEIPT_DATE_SET, label(invoice, party), invoice.id, {
        "received_on": [before, body.received_on], "due_date": invoice.due_date, "reason": reason})
    InvoiceRepository(db).save()
    return invoice


def receipt_image(db: Session, invoice_id: int, line_id: int) -> storage.StoredFile:
    """The receipt image of one of the invoice's expense lines."""
    invoice = _invoice(db, invoice_id)
    line = next((x for x in invoice.lines if x.id == line_id and x.receipt_id is not None), None)
    receipt = ReceiptRepository(db).get(line.receipt_id) if line else None
    file = storage.read_file(receipt.image_path, mime_for(receipt.image_path)) if receipt else None
    if file is None:
        raise NotFound("Receipt not found")
    return file
