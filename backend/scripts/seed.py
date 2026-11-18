"""Demo data: two fictional companies beside Kalven — APP_ENV=development or demo, NEVER production.

    python -m scripts.seed            Create Northwind Staffing and Bluepeak Consulting (refuses if they exist)
    python -m scripts.seed --reset    Delete both companies and everything in them, then create them again

Every seeded account signs in with one shared password: SEED_PASSWORD (printed at the end) in
development; in demo, DEMO_PASSWORD from the server's settings (never printed). All
email addresses use the reserved .example domain, so nothing can ever be delivered, and the seed
sends no email. Kalven, and any company other than the two below, is never read or changed.

What each company gets, in three parts (HISTORY_MONTHS full months before the billing month, then
the billing month and this month to today; the story for testers is docs/demo-story.md):
    * the HISTORY: old enough to be overdue, paid on time, paid late or still unpaid (P5-18);
    * the BILLING MONTH, the last full calendar month: every day approved, confirmed by the client
      and invoiced at month end (Phase 3 Step 12);
    * this month to today: everything still in progress (timesheets waiting, sent back or not
      submitted yet, client approvals still open). A day or two into a month there is little of it.

    * an owner, an admin and 5 (Northwind) or 6 (Bluepeak) employees with profiles and employee IDs
    * pay rates approved (one employee's request still pending; one employee has none)
    * timesheets approved, waiting, sent back with a comment, and a draft — with SAMPLE attachments
    * receipts confirmed and submitted, one needing review, one that failed reading — SAMPLE images
    * an advance in every state: requested, approved, rejected, paid (part repaid), settled
    * clients (one reached through a prime vendor) and assignments: one per employee, one employee
      on two clients at once, and an ended assignment for the deactivated employee
    * engagement types W2, C2C (paid through a sub-vendor) and 1099, and one assignment with none set
      yet; a bill rate on every assignment, a rate rise mid-history and a same-date correction
    * time entries linked to the assignment worked on: the employee on two clients splits each day
      between them (e.g. 4 h + 4 h) and has one day this week with no client yet (shown under
      Billing › Clients and assignments); the deactivated employee's later weeks are internal work
    * policies at every level (_CLIENT_POLICIES): a 30-day window that voids, no window with Net 45
      from receipt, overtime not billable, portal approval; a scheduled future version; an
      assignment that overrides its client's overtime multiplier
    * a holiday and a day of time off in approved weeks (pay unchanged: day types affect billing only)
    * edge cases: an overtime week, a 0-hour week, a deactivated employee, an employee who still
      has to choose a password, an accented name, and the same receipt photo in both companies
    * billing (_billing), through the app's own services on the clock of the day each step happened:
        - Fabrikam: 162 h confirmed in the billing month at $50 against a 160 h PO: an invoice for
          160 h = $8,000.00 with 2 h held; the PO amended +2 h, then a supplementary $100.00. The
          $8,000 one has its receipt date (Net 45 from receipt sets its due date) and a $5,000
          partial payment; the $100 one has no receipt date yet, so no due date
        - Contoso (weekly, 30-day window that voids): one week built but never submitted (Expired),
          one rejected by the client and resubmitted under the same number, the older weeks paid
          (one payment split across two invoices), 2 h held at the PO cap
        - Litware (semi-monthly, Net 30): every half month invoiced; the oldest ones overdue, unpaid
    * P5-18, the history's stories for the aging, the pilot numbers and the agents:
        - Fabrikam: an earlier PO and one invoice per month, received 2 days later and paid on time
        - Contoso: older weeks paid 2, 4 or 6 weeks late (one only half), the newest not yet
        - Litware: a PO about 85% used (past the 80% warning); two invoices rejected and resubmitted
        - Tailspin: a PO issued by the prime vendor that ends in 10 days; its hours stay unbilled
        - the Fabrikam consultant usually submits late; Tailspin's approver answers 6 days later
        - every PO version has a made-up PO PDF laid out like a real one (_po_pdf)

Timesheets, receipts, advances, policies, POs, invoices and payments go through the app's own services, so
totals, overtime, pay, held hours and invoice numbers are exactly what the app would compute. Past steps
run on a clock set to their day (freezegun); nothing is ever dated after the real now. The data is
deterministic: the same day gives the same data.
`--reset` deletes the two companies as the admin login, in one transaction; the audit log's
append-only guard is lifted inside that transaction only, for these two companies' rows only.
"""
import argparse
import hashlib
import io
import random
import sys
import unicodedata
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from freezegun import freeze_time
from PIL import Image, ImageDraw
from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from app import images, storage
from app.config import NotDevelopment, get_settings, require_demo_or_development
from app.db import admin_engine, session_factory, use_admin_login
from app.models import (ApprovalChannel, ApprovalStatus, Assignment, AuditAction, ClientApproval, ClientApprovalDay,
                        ClientApprovalEvidence, DEFAULT_TIME_ZONE,
                        Company, CompanyStatus, EngagementType, EntryType, Party, PartyType, PolicyScope, Receipt,
                        ReceiptStatus, Role, User)
from app.money import week_end_saturday, week_start_sunday
from app.repositories.advances import AdvanceRepository
from app.repositories.timesheets import TimesheetRepository
from app.schemas import (AdvancePaidIn, AdvanceRequestIn, AllocationIn, BillRateIn, Category, ClientEmailCreate,
                         ContactIn, DraftLineItem, InternalBccIn, InvoiceReasonIn, InvoiceSubmitIn, PaymentIn,
                         PoAmendIn, PoFlagResolveIn, PoIn, PolicyVersionIn, ProfileAssignmentIn, RateRequestIn,
                         ReceiptConfirm, ReceiptDateIn, ReceiptDraft, RecipientDefaultsIn, RecipientLine, RepaymentIn,
                         TimeEntryIn, TimesheetWeekIn)
from app.security import hash_password
from app.policy.periods import period_containing
from app.policy.resolve import resolve_policy
from app.repositories.contacts import ContactRepository
from app.repositories.invoices import InvoiceRepository
from app.services import (advances, audit, billing_hours, client_approvals, client_emails, clients, contacts,
                          invoice_build, invoices, payments, policies, profiles, purchase_orders, receipt_workflow,
                          timesheets)
from app.services import receipts as receipt_service
from app.tenancy import scope_to_company

SEED_PASSWORD = "Hourwisely-demo-2026"
WEEKS = 8  # at least; the history starts HISTORY_MONTHS full months before the billing month
HISTORY_MONTHS = 3  # P5-18: months of history before the billing month (aging reaches 61-90 days)
MONTH_HOURS = 162  # Fabrikam's confirmed hours in the billing month: 2 h over its 160 h PO
FABRIKAM_RATE = 5000  # $50.00/h, as in the brief's worked example
_SEED = "hourwisely-seed-1"


@dataclass(frozen=True)
class CompanySpec:
    name: str
    slug: str
    domain: str
    color: str
    with_logo: bool
    code_prefix: str
    owner: tuple[str, str]
    admin: tuple[str, str]
    # Each employee's place in this list decides their story (see _EMPLOYEE_STORIES).
    employees: tuple[tuple[str, str], ...]


COMPANIES = (
    CompanySpec("Northwind Staffing", "northwind", "northwind.example", "#1f5f8b", False, "NW",
                ("Olivia", "Hart"), ("Marcus", "Reed"),
                (("Priya", "Sharma"), ("Daniel", "Kim"), ("Aisha", "Bello"), ("Tom", "Becker"), ("Grace", "Liu"))),
    CompanySpec("Bluepeak Consulting", "bluepeak", "bluepeak.example", "#6b3fa0", True, "BP",
                ("Ethan", "Cole"), ("Sofia", "Marin"),
                (("José", "Núñez"), ("Hannah", "Wright"), ("Ravi", "Patel"), ("Mei", "Chen"), ("Lucas", "Silva"),
                 ("Nora", "Quinn"))),
)
SEED_SLUGS = tuple(c.slug for c in COMPANIES)

# By position in CompanySpec.employees.
STEADY, WAITING, SENT_BACK, RATES_PENDING, DEACTIVATED, NEW_HIRE = range(6)

_CLIENTS = (("Contoso Health", "Patient portal"), ("Fabrikam Logistics", "Warehouse rollout"),
            ("Litware Bank", "Payments migration"), ("Tailspin Air", "Crew scheduling"))
# The last client is reached through this prime vendor (a vendor chain).
_PRIME_VENDOR = "Summit Talent Partners"
_SUB_VENDOR = "Ridge Staffing"  # paid for the C2C assignment
# Each company's own rules (set by the owner), then each client's (set by the admin), by client name.
# The prime vendor has none: vendor chains are not followed until Phase 3.
# The Deadline guard proposes in the two fictional companies, wherever they are loaded (production
# included: every nightly reset sets it again). A real company keeps it off in production until its
# owner turns it on (agents/core/autonomy.py; owner 2026-11-18).
_AGENTS_ON = {"agent_autonomy": {"deadline_guard": "propose"}}
_COMPANY_POLICIES = {
    "northwind": {"payment_terms_days": 30, "terms_counted_from": "invoice_date", "receipt_required_above": 2500,
                  **_AGENTS_ON},
    "bluepeak": {"payment_terms_days": 45, "invoice_number_format": "BP-{YYYY}-{seq:4}", **_AGENTS_ON},
}
_CLIENT_POLICIES = {
    "Contoso Health": {"invoice_frequency": "weekly", "submission_window_days": 30, "missed_window_effect": "void",
                       "approval_channel": "signed_timesheet", "require_timesheet_attachment": True},
    "Fabrikam Logistics": {"invoice_frequency": "monthly", "payment_terms_days": 45,
                           "terms_counted_from": "receipt_date", "approval_channel": "email"},
    "Litware Bank": {"invoice_frequency": "semi_monthly", "overtime_billable": False, "approval_channel": "email",
                     "payment_terms_days": 30},
    "Tailspin Air": {"invoice_frequency": "biweekly", "approval_channel": "portal", "submission_channel": "portal",
                     "portal_name": "Beeline"},
}
# Fabrikam's terms change from the 1st of next month: a scheduled version in its history.
_FUTURE_CLIENT, _FUTURE_CHANGE = "Fabrikam Logistics", {"payment_terms_days": 60}
_TITLES = ("Business Analyst", "Software Engineer", "QA Engineer", "Project Coordinator", "Data Analyst",
           "Support Specialist")
_MERCHANTS = (
    ("Shell", (("Unleaded fuel", 4850, Category.GAS),)),
    ("Olive Garden", (("Team lunch", 6420, Category.DINING), ("Drinks", 1180, Category.DINING))),
    ("Uber", (("Ride to client site", 2375, Category.TRANSPORTATION),)),
    ("Staples", (("Printer paper", 1299, Category.SHOPPING), ("Notebooks", 875, Category.SHOPPING))),
    ("Walgreens", (("First aid kit", 1999, Category.HEALTH),)),
    ("Marriott", (("Hotel night", 18900, Category.OTHER), ("Parking", 2500, Category.TRANSPORTATION))),
)
# The same photo is uploaded in both companies: their stored files must stay separate.
_SHARED_RECEIPT = ("Metro Transit", (("Monthly transit pass", 12700, Category.TRANSPORTATION),))

# Deleted children first; every table here has company_id (the company-owned tables of migrations 0013, 0018, 0019).
# Children before parents: time entries point at assignments (RESTRICT), assignments at parties.
_COMPANY_TABLES = ("agent_run_steps", "agent_runs", "agent_jobs", "waiting_messages", "agent_proposals",
                   "contact_messages",
                   "payment_allocations", "payments", "invoice_events", "invoice_submissions", "invoice_line_days",
                   "invoice_lines", "invoices", "invoice_number_counters", "advance_repayments", "advances", "line_items", "receipts", "timesheet_attachments", "time_entries",
                   "timesheet_submissions", "policy_versions", "assignment_bill_rates", "approval_links",
                   "client_approval_evidence", "client_approval_days", "client_approvals", "po_flag_resolutions",
                   "purchase_order_assignments", "purchase_order_documents", "purchase_order_versions",
                   "purchase_orders", "assignments",
                   "client_email_actions", "client_emails", "party_recipient_defaults", "party_contacts", "parties",
                   "employee_profiles", "company_internal_bcc",
                   "reminder_log", "activity_events", "email_outbox", "inquiries", "audit_log", "users")
# Each client's manager (as named on the employee profiles), accounts payable and an escalation contact.
_MANAGERS = ("Alex", "Jordan", "Sam", "Taylor")  # by position in _CLIENTS
# Litware's approvers as the retired authorised_approvers field had them (migration 0023's result):
# a shared mailbox, and a name with no email (inactive until one is added).
_LITWARE_APPROVERS = (("finance-approvals@litware.example", "finance-approvals@litware.example"), ("Alex Morgan", ""))


# ---------------------------------------------------------------- small helpers
def _email(first: str, last: str, domain: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", f"{first}.{last}").encode("ascii", "ignore").decode()
    return f"{ascii_name.lower()}@{domain}"


def _at(day: date, hour: int) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=timezone.utc)


def _sample_pdf(title: str, lines: list[str]) -> bytes:
    """The sample document as a one-page PDF (a signed timesheet)."""
    img = Image.open(io.BytesIO(_sample_image(title, lines))).convert("RGB")
    out = io.BytesIO()
    img.save(out, format="PDF")
    return out.getvalue()


def _money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


@dataclass(frozen=True)
class PoSheet:
    """What one PO PDF shows: laid out like a real purchase order, clearly marked as a sample."""
    issuer: str            # who issued the PO (the client, or the prime vendor in a vendor chain)
    issuer_lines: tuple[str, ...]
    supplier: str
    supplier_lines: tuple[str, ...]
    number: str
    version: str
    issued: date
    terms: str
    requester: str
    period: str
    lines: tuple[tuple[str, str, str, str], ...]  # description, quantity, unit price, extended
    total: str
    instructions: tuple[str, ...]
    end_client: str = ""


def _po_pdf(sheet: PoSheet) -> bytes:
    """A one-page PO in the layout real POs use (header, parties, lines, invoicing instructions),
    with a red SAMPLE band. invariant=1: the same sheet gives the same bytes."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    pdf = canvas.Canvas(out, pagesize=letter, invariant=1)
    pdf.setTitle(f"Purchase order {sheet.number} (sample)")
    width, height = letter
    left, right = 48, width - 48
    pdf.setFillColorRGB(0.75, 0.12, 0.18)
    pdf.rect(0, height - 30, width, 30, fill=1, stroke=0)
    pdf.setFillColorRGB(1, 1, 1)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(left, height - 19, "SAMPLE - demo data, not a real document")
    pdf.setFillColorRGB(0, 0, 0)
    y = height - 66
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(left, y, sheet.issuer)
    pdf.setFont("Helvetica", 10)
    pdf.drawString(left, y - 16, "Purchase Order" + (" - Contingent Labor" if sheet.end_client else ""))

    def row(y: float, cells: list[tuple[float, str]], *, bold: bool = False, size: int = 9) -> None:
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        for x, text_ in cells:
            pdf.drawString(x, y, text_)

    y -= 44
    columns = [left, left + 110, left + 190, left + 280, left + 350]
    row(y, list(zip(columns, ["PO Number", "Version", "PO Date", "Currency", "Payment Terms"])), bold=True)
    row(y - 14, list(zip(columns, [sheet.number, sheet.version, sheet.issued.strftime("%m/%d/%Y"), "USD",
                                    sheet.terms])))
    pdf.line(left, y - 22, right, y - 22)

    y -= 46
    half = left + (right - left) / 2
    row(y, [(left, "Buyer / Bill to"), (half, "Supplier / Vendor")], bold=True)
    for k, (a, b) in enumerate(zip((sheet.issuer, *sheet.issuer_lines), (sheet.supplier, *sheet.supplier_lines))):
        row(y - 14 * (k + 1), [(left, a), (half, b)])
    y -= 14 * (max(len(sheet.issuer_lines), len(sheet.supplier_lines)) + 2)
    if sheet.end_client:
        y -= 8
        row(y, [(left, "End client")], bold=True)
        row(y - 14, [(left, sheet.end_client)])
        y -= 34
    row(y, [(left, "Requester"), (half, "Service period")], bold=True)
    row(y - 14, [(left, sheet.requester), (half, sheet.period)])
    pdf.line(left, y - 22, right, y - 22)

    y -= 46
    columns = [left, left + 290, left + 370, left + 440]
    row(y, list(zip(columns, ["Description", "Qty / UoM", "Unit Price", "Extended"])), bold=True)
    for description, qty, unit, extended in sheet.lines:
        y -= 14
        row(y, list(zip(columns, [description, qty, unit, extended])))
    y -= 18
    row(y, [(left, "PO Total (not to exceed)"), (columns[3], sheet.total)], bold=True)
    pdf.line(left, y - 8, right, y - 8)

    y -= 32
    row(y, [(left, "Invoicing instructions")], bold=True)
    for k, line in enumerate(sheet.instructions, start=1):
        y -= 14
        row(y, [(left, f"{k}. {line}")])
    pdf.setFont("Helvetica", 8)
    pdf.setFillColorRGB(0.45, 0.45, 0.45)
    pdf.drawString(left, 36, "Fictional document for Hourwisely test data. Not a real purchase order.")
    pdf.showPage()
    pdf.save()
    return out.getvalue()


def _sample_image(title: str, lines: list[str]) -> bytes:
    """A clearly fake document: a red SAMPLE band, then the text. Same text, same bytes."""
    img = Image.new("RGB", (480, 120 + 26 * len(lines)), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 480, 46), fill=(190, 30, 45))
    draw.text((16, 16), "SAMPLE - demo data, not a real document", fill="white")
    draw.text((16, 64), title, fill="black")
    for i, line in enumerate(lines):
        draw.text((16, 98 + 26 * i), line, fill=(60, 60, 60))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _week_days(rng: random.Random, week_start: date, *, until: date | None = None, overtime: bool = False,
               zero: bool = False) -> list[TimeEntryIn]:
    """Monday to Friday (only up to `until`). About 8 hours a day; 10 hours mid-week in an overtime
    week; 0 hours (logged) in a week off."""
    days = []
    for offset in range(1, 6):
        day = week_start + timedelta(days=offset)
        if until is not None and day > until:
            break
        if zero:
            minutes, note = 0, "Week off"
        elif overtime and offset in (2, 3, 4):
            minutes, note = 600, "Release support"
        else:
            minutes, note = 480 + 15 * rng.randint(-2, 2), ""
        days.append(TimeEntryIn(work_date=day, minutes=minutes, note=note))
    return days


# ---------------------------------------------------------------- reset
# Append-only tables (migrations 0004, 0019, 0022, 0024): (table, PostgreSQL row trigger, SQLite delete trigger).
_GUARDED = (("audit_log", "audit_log_no_change", "audit_log_no_delete", "audit_log is append-only"),
            ("policy_versions", "policy_versions_no_change", "policy_versions_no_delete", "policy_versions is append-only"),
            ("assignment_bill_rates", "assignment_bill_rates_no_change", "assignment_bill_rates_no_delete",
             "assignment_bill_rates is append-only"),
            ("purchase_order_versions", "purchase_order_versions_no_change", "purchase_order_versions_no_delete",
             "purchase_order_versions is append-only"))


def delete_seed_companies() -> list[int]:
    """Remove the seed companies, their rows and their files. Never touches any other company.
    Development or demo only: it lifts the append-only guards, so it refuses (NotDevelopment) in production."""
    require_demo_or_development()
    with admin_engine() as engine, engine.begin() as conn:
        ids = list(conn.execute(text("SELECT id FROM companies WHERE slug IN :slugs")
                                .bindparams(bindparam("slugs", expanding=True)), {"slugs": list(SEED_SLUGS)}).scalars())
        if not ids:
            return []
        pg = conn.dialect.name == "postgresql"
        # The audit log and policy versions refuse deletes (migrations 0004, 0019). Lifted inside this
        # transaction only: if anything below fails, the rollback puts the guards back too.
        for table, pg_trigger, sqlite_trigger, _ in _GUARDED:
            conn.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER {pg_trigger}" if pg
                              else f"DROP TRIGGER IF EXISTS {sqlite_trigger}"))
        for table in _COMPANY_TABLES:
            conn.execute(text(f"DELETE FROM {table} WHERE company_id IN :ids")
                         .bindparams(bindparam("ids", expanding=True)), {"ids": ids})
        conn.execute(text("DELETE FROM companies WHERE id IN :ids").bindparams(bindparam("ids", expanding=True)),
                     {"ids": ids})
        for table, pg_trigger, sqlite_trigger, message in _GUARDED:
            conn.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {pg_trigger}" if pg else
                              f"CREATE TRIGGER {sqlite_trigger} BEFORE DELETE ON {table} "
                              f"BEGIN SELECT RAISE(ABORT, '{message}'); END"))
    for company_id in ids:  # after the commit: rows never point at deleted files
        storage.delete_prefix(f"companies/{company_id}/")
    return ids


# ---------------------------------------------------------------- one company
class _Seeder:
    def __init__(self, db: Session, spec: CompanySpec, password_hash: str) -> None:
        self.db, self.spec, self.password_hash = db, spec, password_hash
        self.rng = random.Random(f"{_SEED}-{spec.slug}")
        self.zone = ZoneInfo(DEFAULT_TIME_ZONE)  # the seed companies keep the default time zone
        self.today = datetime.now(self.zone).date()
        self.this_month = self.today.replace(day=1)
        self.month_end = self.this_month - timedelta(days=1)  # the billing month: the last full one
        self.month_start = self.month_end.replace(day=1)
        start = self.month_start
        for _ in range(HISTORY_MONTHS):  # HISTORY_MONTHS full months before the billing month
            start = (start - timedelta(days=1)).replace(day=1)
        self.history_start = start
        this_week = week_start_sunday(self.today)
        first = min(week_start_sunday(self.history_start), this_week - timedelta(weeks=WEEKS))
        self.weeks = [first + timedelta(weeks=k) for k in range((this_week - first).days // 7)]  # oldest first
        self.this_week = this_week

    def _clock(self, day: date, hour: int) -> AbstractContextManager:
        """The app's clock (dates and timestamps) set to `hour` o'clock on `day`, company time.
        Today's later hours and anything after today run on the real clock: never in the future."""
        moment = datetime.combine(min(day, self.today), time(hour), self.zone).astimezone(timezone.utc)
        return freeze_time(moment.replace(tzinfo=None)) if moment < datetime.now(timezone.utc) else nullcontext()

    def _stamp(self, day: date, hour: int) -> datetime:
        """`hour` o'clock on `day`, company time, but never after now."""
        return min(datetime.combine(day, time(hour), self.zone), datetime.now(timezone.utc))

    def run(self) -> list[tuple[str, str, str]]:
        spec, db = self.spec, self.db
        company = Company(name=spec.name, slug=spec.slug, status=CompanyStatus.ACTIVE, display_name=spec.name,
                          logo_path="", primary_color=spec.color, email_sender_name=spec.name,
                          legal_name=f"{spec.name} LLC", address=f"1 {spec.name.split()[0]} Plaza, Chicago, IL 60601")
        db.add(company)
        db.flush()
        self.company = company
        scope_to_company(db, company.id)  # everything below belongs to this company
        if spec.with_logo:
            logo = images.prepare_logo(_sample_image(spec.name, ["Company logo (sample)"]))
            company.logo_path = storage.save_company_file(company.id, f"logo-{hashlib.sha256(logo).hexdigest()[:16]}.png", logo)

        self.owner = self._account(*spec.owner, Role.OWNER)
        self.admin = self._account(*spec.admin, Role.ADMIN)
        self.employees = [self._account(first, last, Role.USER) for first, last in spec.employees]
        db.commit()

        self._clients()  # before the timesheets, so entries can link to assignments
        for i, user in enumerate(self.employees):
            self._profile(i, user)
            self._rates(i, user)
            self._timesheets(i, user)
            self._receipts(i, user)
        self._policies()
        self._client_approvals()  # after the policies (each client's channel), before the billing
        self._billing()  # POs, invoices and payments, in date order
        self._advances()
        self._finish_edge_cases()
        db.commit()
        return [(spec.name, u.role, u.email) for u in (self.owner, self.admin, *self.employees)]

    def _account(self, first: str, last: str, role: str) -> User:
        user = User(company_id=self.company.id, email=_email(first, last, self.spec.domain), full_name=f"{first} {last}",
                    role=role, password_hash=self.password_hash, must_change_password=False, token_version=0)
        self.db.add(user)
        self.db.flush()
        if role == Role.OWNER:
            audit.record(self.db, "seed script", AuditAction.CREATED, user, {"email": user.email, "role": role})
        else:
            audit.record(self.db, self.owner, AuditAction.CREATED, user, {"email": user.email, "role": role})
        return user

    def _profile(self, i: int, user: User) -> None:
        client, project = _CLIENTS[i % len(_CLIENTS)]
        manager_first = _MANAGERS[i % len(_MANAGERS)]
        profiles.update_assignment(self.db, self.admin, user.id, ProfileAssignmentIn(
            employee_code=f"{self.spec.code_prefix}-{101 + i}", job_title=_TITLES[i % len(_TITLES)],
            department="Delivery", employment_type="Contract" if i % 3 == 2 else "Full-time",
            start_date=self.weeks[0] - timedelta(days=90 + 30 * i), work_location="Remote" if i % 2 else "On site",
            reports_to=self.admin.full_name, responsibilities="Client delivery\nWeekly status report",
            client_name=client, client_project=project,
            client_manager_name=f"{manager_first} Morgan",
            client_manager_email=_email(manager_first, "Morgan", f"{client.split()[0].lower()}.example"),
            assignment_start=self.weeks[0] - timedelta(days=60),
        ))

    def _rates(self, i: int, user: User) -> None:
        if i == NEW_HIRE:
            return  # no rates at all yet
        hourly = 2500 + 250 * self.rng.randint(0, 14)
        request = RateRequestIn(hourly_rate_cents=hourly, overtime_rate_cents=hourly * 3 // 2)
        timesheets.request_rates(self.db, user, request)
        if i != RATES_PENDING:  # that one's request is still waiting for the admin
            timesheets.approve_rates(self.db, user.id, request)

    def _this_week_days(self) -> list[TimeEntryIn]:
        """This week's days so far. When none of them is after the billing month yet (a weekend at
        the start of a month), today itself is logged, so the in-progress stories always have a day."""
        days = _week_days(self.rng, self.this_week, until=self.today)
        if not any(d.work_date > self.month_end for d in days):
            days.append(TimeEntryIn(work_date=self.today, minutes=60, note="Weekend support"))
        return days

    def _month_minutes(self) -> dict[date, int]:
        """Fabrikam's person's minutes on each weekday of the billing month: MONTH_HOURS in quarter
        hours, at most 8 h a day, so no week passes 40 h (no overtime) and the 160 h PO is overrun by
        exactly 2 h. A month of only 20 weekdays (a February) can't hold that: 8 h a day (160 h)."""
        span = (self.month_end - self.month_start).days + 1
        days = [d for d in (self.month_start + timedelta(days=k) for k in range(span)) if d.weekday() < 5]
        quarters = MONTH_HOURS * 4
        if quarters > 32 * len(days):
            return {d: 480 for d in days}
        base, extra = divmod(quarters, len(days))
        return {d: 15 * (base + (1 if k < extra else 0)) for k, d in enumerate(days)}

    def _timesheets(self, i: int, user: User) -> None:
        if i in (RATES_PENDING, NEW_HIRE):
            if i == RATES_PENDING:  # hours logged this week, but no approved rates to submit them with
                self._save(user, self.this_week, self._link(user, self._this_week_days()))
            return
        weeks = self.weeks[:4] if i == DEACTIVATED else self.weeks
        month = self._month_minutes() if i == WAITING else {}
        pending = {WAITING: "submitted", SENT_BACK: "returned"}.get(i)
        if pending:  # their latest days wait in this week, so the billing month is all approved
            weeks = [*weeks, self.this_week]
        for n, week in enumerate(weeks):
            in_month = week <= self.month_end and week_end_saturday(week) >= self.month_start
            if week == self.this_week:
                days = self._this_week_days()
            else:
                days = _week_days(self.rng, week, overtime=(i == WAITING and n in (3, 6) and not in_month),
                                  zero=(i == STEADY and n == 4))
            # Changed after the random draw, so every other day comes out as before.
            if month and in_month:  # 8 h on the days around the month, so its weeks stay within 40 h
                days = [d.model_copy(update={"minutes": month.get(d.work_date, 480)}) if d.work_date.weekday() < 5
                        else d for d in days]
            if i == STEADY and n == 5:
                days[0] = days[0].model_copy(update={"entry_type": EntryType.HOLIDAY, "note": "Public holiday"})
            if i == SENT_BACK and n == 2:
                days[4] = days[4].model_copy(update={"entry_type": EntryType.TIME_OFF, "note": "Personal day"})
            # P5-18: the Fabrikam consultant usually submits late (the Monday after) in the older weeks.
            late = i == WAITING and week_end_saturday(week) < self.month_start
            self._submit(user, week, self._link(user, days), pending if n == len(weeks) - 1 else "approved", late=late)
        if i == STEADY:  # this week so far: logged, not submitted yet; its first new day has no client yet
            days = self._link(user, self._this_week_days())
            first = min((d.work_date for d in days if d.work_date > self.month_end), default=None)
            unsure = [d.model_copy(update={"note": "Not sure which client"}) for d in days
                      if d.work_date == first and d.assignment_id == self.second_assignment.id]
            self._submit(user, self.this_week, [d for d in days if d.work_date != first]
                         + [d.model_copy(update={"assignment_id": None}) for d in unsure], "draft")

    def _link(self, user: User, days: list[TimeEntryIn]) -> list[TimeEntryIn]:
        """Each day on the assignment active that day (none = internal work). Work days of a person on
        two clients at once are split between them; holidays and time off stay on the first."""
        mine = [a for a in self.assignments if a.user_id == user.id]
        out = []
        for d in days:
            active = [a for a in mine if a.start_date <= d.work_date and (a.end_date is None or a.end_date >= d.work_date)]
            if not active:
                out.append(d.model_copy(update={"internal": True}))
            elif len(active) == 1 or d.entry_type != EntryType.WORK or d.minutes == 0:
                out.append(d.model_copy(update={"assignment_id": active[0].id}))
            else:
                half = d.minutes // 2
                out += [d.model_copy(update={"assignment_id": active[0].id, "minutes": d.minutes - half}),
                        d.model_copy(update={"assignment_id": active[1].id, "minutes": half, "note": ""})]
        return out

    def _save(self, user: User, week: date, days: list[TimeEntryIn]) -> None:
        timesheets.save_week(self.db, user.id, TimesheetWeekIn(week_start=week, entries=days))

    def _submit(self, user: User, week: date, days: list[TimeEntryIn], outcome: str, *, late: bool = False) -> None:
        """Save the week and submit it: its days up to the end of the billing month first, approved;
        then its later days, with `outcome` ("approved", "submitted", "returned"; "draft": left
        unsubmitted). Each on the clock of its day: submitted on the Friday evening (or the month's
        last day; `late`: the Monday after), decided the next morning."""
        self._save(user, week, days)
        friday = week + timedelta(days=5)
        sent = friday + timedelta(days=3) if late else friday
        parts = (([d for d in days if d.work_date <= self.month_end], "approved", min(sent, self.month_end)),
                 ([d for d in days if d.work_date > self.month_end], outcome, friday))
        for n, (part, result, sent_on) in enumerate(parts):
            if not part or result == "draft":
                continue
            hours = sum(d.minutes for d in part) / 60
            shot = _sample_image("Client-approved timesheet", [user.full_name, f"Week of {week.isoformat()}",
                                                              f"Total: {hours:g} hours"])
            with self._clock(sent_on, 18):
                timesheets.add_attachment(self.db, user.id, week, shot, f"timesheet-{week.isoformat()}-{n + 1}.png")
                timesheets.submit_week(self.db, user.id, week)
            submission = TimesheetRepository(self.db).list_submissions_for_week(user.id, week)[-1]
            with self._clock(sent_on + timedelta(days=1), 10):
                if result == "approved":
                    timesheets.approve(self.db, submission.id, self.admin)
                elif result == "returned":
                    timesheets.send_back(self.db, submission.id, self.admin, "Thursday's hours don't match the "
                                         "client's timesheet. Please correct and resubmit.")
            self.db.commit()

    def _receipts(self, i: int, user: User) -> None:
        if i in (RATES_PENDING, NEW_HIRE):
            return
        weeks = self.weeks[:4] if i == DEACTIVATED else self.weeks[-4:]
        for n, week in enumerate(weeks):
            merchant, items = self.rng.choice(_MERCHANTS)
            self._receipt(user, week + timedelta(days=1 + n % 5), merchant, items, ReceiptStatus.CONFIRMED, n)
        if i == STEADY:
            self._receipt(user, weeks[-1] + timedelta(days=2), *_SHARED_RECEIPT, ReceiptStatus.CONFIRMED, 99)
        for week in weeks[:-1]:  # every week but the latest is already sent to the admin
            receipt_workflow.submit_week(self.db, user.id, week)
        if i == WAITING:
            self._receipt(user, self.weeks[-1] + timedelta(days=4), *_MERCHANTS[1], ReceiptStatus.NEEDS_REVIEW, 50)
        if i == SENT_BACK:
            self._receipt(user, self.weeks[-1] + timedelta(days=3), *_MERCHANTS[0], ReceiptStatus.FAILED, 51)

    def _receipt(self, user: User, day: date, merchant: str, items: tuple, status: str, n: int) -> None:
        subtotal = sum(cents for _, cents, _ in items)
        tax = 0 if merchant == _SHARED_RECEIPT[0] else round(subtotal * 0.07)
        lines = [day.isoformat(), *(f"{desc}  ${cents / 100:,.2f}" for desc, cents, _ in items),
                 f"Tax  ${tax / 100:,.2f}", f"TOTAL  ${(subtotal + tax) / 100:,.2f}"]
        # The shared receipt's image is identical in both companies; every other one names its owner.
        title = merchant if merchant == _SHARED_RECEIPT[0] else f"{merchant}  (#{n} {user.full_name})"
        data = _sample_image(title, lines)
        sha = hashlib.sha256(data).hexdigest()
        receipt = Receipt(company_id=self.company.id, user_id=user.id, status=ReceiptStatus.PROCESSING,
                          image_path=storage.save_image(self.company.id, user.id, sha, ".png", data), image_sha256=sha,
                          original_filename=f"receipt-{day.isoformat()}.png", pipeline_thread_id="")
        self.db.add(receipt)
        self.db.flush()
        confirmed = ReceiptConfirm(merchant=merchant, receipt_date=day, subtotal_cents=subtotal, tax_cents=tax,
                                   total_cents=subtotal + tax,
                                   line_items=[DraftLineItem(description=d, amount_cents=c, category=cat)
                                               for d, c, cat in items])
        if status == ReceiptStatus.CONFIRMED:
            receipt_service.save_confirmed(self.db, receipt, confirmed)
        elif status == ReceiptStatus.NEEDS_REVIEW:  # as if the AI had read it; the user still has to check it
            receipt.status = ReceiptStatus.NEEDS_REVIEW
            receipt.draft_json = ReceiptDraft(**confirmed.model_dump()).model_dump_json()
            receipt.warnings_json = '["Sample: please check the tax amount"]'
        else:
            receipt.status = ReceiptStatus.FAILED
            receipt.error = "The total couldn't be read (sample). Enter the receipt by hand."
        self.db.commit()

    def _advances(self) -> None:
        db, admin, staff, weeks = self.db, self.admin, self.employees, self.weeks

        def request(user: User, category: str, cents: int, reason: str, on: date) -> int:
            out = advances.request_advance(db, user, AdvanceRequestIn(category=category, amount_cents=cents, reason=reason))
            advance = AdvanceRepository(db).get(out.id)
            advance.requested_at = _at(on, 9)
            db.commit()
            return out.id

        def pay(advance_id: int, on: date) -> None:
            advances.approve(db, admin, advance_id)
            advances.mark_paid(db, admin, advance_id, AdvancePaidIn(paid_on=on, payment_method="Bank transfer",
                                                                    payment_reference=f"TRF-{advance_id:05d}"))

        part = request(staff[STEADY], "Travel", 80000, "Flights for the client kickoff", weeks[2])
        pay(part, weeks[2] + timedelta(days=2))
        advances.record_repayment(db, admin, part, RepaymentIn(amount_cents=30000, repaid_on=weeks[5],
                                                               method="Deducted from pay"))
        settled = request(staff[WAITING], "Salary", 50000, "Salary advance for moving costs", weeks[1])
        pay(settled, weeks[1] + timedelta(days=1))
        advances.record_repayment(db, admin, settled, RepaymentIn(amount_cents=50000, repaid_on=weeks[4],
                                                                  method="Deducted from pay"))
        approved = request(staff[STEADY], "Accommodation", 40000, "Hotel for the on-site week", weeks[-1])
        advances.approve(db, admin, approved)
        request(staff[SENT_BACK], "Expenses", 25000, "Conference registration", weeks[-1] + timedelta(days=2))
        rejected = request(staff[RATES_PENDING], "Other", 15000, "Home office chair", weeks[-2])
        advances.reject(db, admin, rejected, "Please submit this as an expense receipt instead.")

    def _clients(self) -> None:
        vendor = Party(company_id=self.company.id, name=_PRIME_VENDOR, type=PartyType.PRIME_VENDOR,
                       legal_name=f"{_PRIME_VENDOR} LLC", address="200 Market St, Dallas, TX 75201")
        sub_vendor = Party(company_id=self.company.id, name=_SUB_VENDOR, type=PartyType.SUB_VENDOR,
                           legal_name=f"{_SUB_VENDOR} LLC", address="9 Lake Rd, Plano, TX 75024")
        self.db.add_all([vendor, sub_vendor])
        self.db.flush()
        parties = []
        for n, (name, _project) in enumerate(_CLIENTS):
            last = n == len(_CLIENTS) - 1
            party = Party(company_id=self.company.id, name=name, type=PartyType.CLIENT, legal_name=f"{name} Inc.",
                          address=f"{100 + 10 * n} Main St, Austin, TX 7870{n}",
                          parent_party_id=vendor.id if last else None)
            self.db.add(party)
            parties.append(party)
        self.db.flush()
        start = self.weeks[0] - timedelta(days=60)  # as on the employee profiles
        self.assignments: list[Assignment] = []
        for i, user in enumerate(self.employees):
            if i == NEW_HIRE:
                continue  # not placed yet
            ended = start + timedelta(weeks=8) if i == DEACTIVATED else None
            engagement = {WAITING: EngagementType.TEN99, RATES_PENDING: None}.get(i, EngagementType.W2)  # None: not set yet
            self.assignments.append(Assignment(company_id=self.company.id, user_id=user.id,
                                               party_id=parties[i % len(parties)].id, start_date=start, end_date=ended,
                                               engagement_type=engagement))
            if i == STEADY:  # on a second client at the same time, C2C through the sub-vendor
                self.second_assignment = Assignment(company_id=self.company.id, user_id=user.id,
                                                    party_id=parties[-1].id, start_date=self.weeks[2], end_date=None,
                                                    engagement_type=EngagementType.C2C, pay_to_party_id=sub_vendor.id)
                self.assignments.append(self.second_assignment)
        self.db.add_all(self.assignments)
        self.db.commit()
        self.parties = parties
        self._bill_rates()
        self._contacts()

    def _bill_rates(self) -> None:
        """A rate on every assignment from its start (no random draws, so the rest of the data is
        unchanged); the first employee's rate rises mid-history, and the 1099 assignment has a
        same-date correction of a typo."""
        def add(a: Assignment, cents: int, on: date, reason: str) -> None:
            clients.add_bill_rate(self.db, self.admin, a.id, BillRateIn(rate_cents=cents, effective_from=on, reason=reason))

        first, waiting = self.assignments[0], self.assignments[2]  # STEADY's first, WAITING's (Fabrikam)
        for n, a in enumerate(self.assignments):
            add(a, FABRIKAM_RATE + 500 if a is waiting else 6000 + 500 * n, a.start_date, "From the signed contract")
        add(first, 7000, self.weeks[4], "Annual rate review")
        add(waiting, FABRIKAM_RATE, waiting.start_date, f"Typo fix: the contract says ${FABRIKAM_RATE / 100:.2f}")

    def _contacts(self) -> None:
        """Contacts and default recipients on every client; the admin is copied in BCC; one draft
        invoice email."""
        def add(party: Party, name: str, email: str, role: str, **flags: bool) -> int:
            body = ContactIn(name=name, email=email, role=role, active=bool(email), **flags)
            return contacts.add_contact(self.db, self.admin, party.id, body).id

        for n, party in enumerate(self.parties):
            domain = f"{party.name.split()[0].lower()}.example"
            first = _MANAGERS[n]
            manager = add(party, f"{first} Morgan", _email(first, "Morgan", domain), "Client manager", can_approve=True)
            payable = add(party, "Accounts Payable", f"ap@{domain}", "Accounts payable")
            director = add(party, "Riley Chen", _email("Riley", "Chen", domain), "Delivery director", is_escalation=True)
            if party.name == "Litware Bank":
                for name, email in _LITWARE_APPROVERS:
                    add(party, name, email, "Approver", can_approve=True)
            contacts.set_recipient_defaults(self.db, self.admin, party.id, RecipientDefaultsIn(defaults={
                "approval_request": RecipientLine(to=[manager]),
                "invoice_submission": RecipientLine(to=[payable], cc=[manager]),
                "payment_reminder": RecipientLine(to=[payable]),
                "po_request": RecipientLine(to=[director], cc=[manager]),
            }))
        contacts.set_internal_bcc(self.db, self.admin, InternalBccIn(emails=[self.admin.email]))
        client_emails.create_draft(self.db, self.admin, self.parties[0].id, ClientEmailCreate(
            message_type="invoice_submission", subject=f"Invoice for {self.parties[0].name}",
            body="Hello,\n\nPlease find this period's invoice attached.\n\nThank you."))

    def _client_approvals(self) -> None:
        """Every approved week of every assignment gets a client approval on its client's channel
        (Contoso signed timesheets, Fabrikam and Litware email, Tailspin the Beeline portal), split
        at the end of the billing month. Everything up to then is confirmed by the client manager;
        each assignment's latest range after it shows another state: requested, received with hours
        that differ, disputed, or waiting for the portal. Rows are written directly: the seed sends
        no email."""
        latest_state = {0: ApprovalStatus.REQUESTED, 1: ApprovalStatus.RECEIVED, 2: ApprovalStatus.DISPUTED,
                        3: ApprovalStatus.REQUESTED}
        managers = {p.id: next(c for c in ContactRepository(self.db).for_party(p.id) if c.can_approve and c.email)
                    for p in self.parties}
        evidence: ClientApproval | None = None
        for a in self.assignments:
            if a.party_id not in managers:
                continue
            n = next(i for i, p in enumerate(self.parties) if p.id == a.party_id)
            pieces = billing_hours.approved_pieces(self.db, [a.id], a.start_date, a.end_date or self.today,
                                                   basis="internal")
            ranges = []
            for week in sorted({week_start_sunday(p.work_date) for p in pieces}):
                for lo, hi in ((week, self.month_end), (self.month_end + timedelta(days=1), self.today)):
                    first, last = max(week, a.start_date, lo), min(week_end_saturday(week), hi)
                    inside = [p for p in pieces if first <= p.work_date <= last]
                    if inside:
                        ranges.append((first, last, inside))
            later = [r for r in ranges if r[0] > self.month_end]
            channel = str(resolve_policy(self.db, assignment_id=a.id, as_of=self.today).get("approval_channel") or "email")
            channel = channel if channel in ApprovalChannel.ALL else ApprovalChannel.EMAIL
            # P5-18: Tailspin's approver is slow: answers 6 days after the request, not the same day.
            wait = timedelta(days=6) if self.parties[n].name == "Tailspin Air" else timedelta(0)
            for first, last, inside in ranges:
                regular, overtime = billing_hours.regular_and_overtime(inside)
                status = latest_state[n] if later and first == later[-1][0] else ApprovalStatus.CONFIRMED
                manager = managers[a.party_id]
                answered = status in (ApprovalStatus.CONFIRMED, ApprovalStatus.RECEIVED, ApprovalStatus.DISPUTED)
                approval = ClientApproval(
                    company_id=self.company.id, assignment_id=a.id, start_date=first, end_date=last, channel=channel,
                    status=status, internal_regular_minutes=regular, internal_overtime_minutes=overtime,
                    client_regular_minutes=(regular - 60 if status == ApprovalStatus.RECEIVED else regular) if answered else None,
                    client_overtime_minutes=overtime if answered else None,
                    approver_contact_id=manager.id if answered else None,
                    approver_name=manager.name if answered else "", approver_email=manager.email if answered else "",
                    note="Thursday looks too high: please check" if status == ApprovalStatus.DISPUTED else "",
                    requested_by_email=self.admin.email, requested_at=self._stamp(last + timedelta(days=1), 9),
                    received_at=self._stamp(last + timedelta(days=1) + wait, 12) if answered else None,
                    confirmed_at=self._stamp(last + timedelta(days=1) + wait, 13)
                    if status == ApprovalStatus.CONFIRMED else None,
                    confirmed_by_email=self.admin.email if status == ApprovalStatus.CONFIRMED else "")
                self.db.add(approval)
                self.db.flush()
                for d in client_approvals.day_rows(inside):
                    self.db.add(ClientApprovalDay(company_id=self.company.id, client_approval_id=approval.id,
                                                  work_date=d.work_date, regular_minutes=d.regular_minutes,
                                                  overtime_minutes=d.overtime_minutes))
                if evidence is None and status == ApprovalStatus.CONFIRMED and channel == ApprovalChannel.SIGNED_TIMESHEET:
                    evidence = approval  # the first signed week: its scan is attached
                    pdf = _sample_pdf("Signed timesheet", [f"Week of {first.isoformat()}", f"Approved by {manager.name}"])
                    key = storage.save_company_file(self.company.id, f"client-approvals/{approval.id}/signed.pdf", pdf)
                    self.db.add(ClientApprovalEvidence(company_id=self.company.id, client_approval_id=approval.id,
                                                       file_key=key, filename="signed-timesheet.pdf",
                                                       mime_type="application/pdf", uploaded_by_email=self.admin.email))
        self.db.commit()

    # ---------------------------------------------------------------- billing (Phase 3 Step 12)
    def _billing(self) -> None:
        """POs, invoices and payments through the app's own services, run in date order, each on the
        clock of the day it happened (_clock), so invoice dates, due dates, numbers and the timelines
        come out as the app would have made them on those days."""
        steps: list[tuple[date, int, int, Callable[[], None]]] = []

        def step(day: date, hour: int, action: Callable[[], None]) -> None:
            steps.append((day, hour, len(steps), action))

        self._contoso(step)
        self._fabrikam(step)
        self._litware(step)
        self._tailspin(step)
        for day, hour, _, action in sorted(steps, key=lambda s: s[:3]):
            with self._clock(day, hour):
                action()

    def _linked(self, party: Party) -> list[Assignment]:
        return [a for a in self.assignments if a.party_id == party.id]

    def _has_hours(self, party: Party, first: date, last: date) -> bool:
        ids = [a.id for a in self._linked(party)]
        return sum(p.minutes for p in billing_hours.approved_pieces(self.db, ids, first, last)) > 0

    def _invoice(self, party: Party, period_start: date) -> int:
        """Build the party's invoice for the period (one PO group in the seed); its id."""
        [invoice] = invoice_build.build(self.db, self.admin, party.id, period_start)
        return invoice.id

    def _send(self, invoice_id: int) -> None:
        invoices.mark_ready(self.db, self.admin, invoice_id)
        invoices.submit(self.db, self.admin, invoice_id, InvoiceSubmitIn(channel="email"))

    def _pay(self, party: Party, invoice_ids: list[int], on: date, amount: int | None = None) -> None:
        """One payment: `amount` on the first invoice, or every invoice's total (one payment split)."""
        repo = InvoiceRepository(self.db)
        totals = {i: repo.get(i).total_cents for i in invoice_ids}
        allocations = [AllocationIn(invoice_id=i, amount_cents=amount or totals[i]) for i in invoice_ids]
        payments.record(self.db, self.admin, PaymentIn(
            party_id=party.id, received_on=min(on, self.today), amount_cents=sum(a.amount_cents for a in allocations),
            method="ach", reference=f"ACH-{party.name.split()[0].upper()}-{on:%m%d}", allocations=allocations))

    def _po(self, party: Party, assignment: Assignment, number: str, cap_type: str, rate: int | None, terms: int,
            start: date, *, end: date | None = None, **caps: int) -> int:
        body = PoIn(party_id=party.id, number=number, cap_type=cap_type, start_date=start,
                    end_date=end or self.today + timedelta(days=120), net_terms_days=terms, rate_cents=rate,
                    assignment_ids=[assignment.id], **caps)
        return purchase_orders.create_po(self.db, self.admin, body).id

    def _po_document(self, po_id: int, version: int, party: Party, assignment: Assignment, number: str, *,
                     issued: date, start: date, end: date, terms: str, lines: list[tuple[str, str, str, str]],
                     total: str, instructions: list[str]) -> None:
        """Attach a made-up PO PDF to this PO version (P5-18), in the layout of a real PO."""
        domain = f"{party.name.split()[0].lower()}.example"
        n = next(k for k, p in enumerate(self.parties) if p.id == party.id)
        issuer, issuer_lines, end_client = party.legal_name, (party.address, f"ap@{domain}"), ""
        if party.parent_party_id:  # a vendor chain: the prime vendor issues the PO
            issuer, end_client = f"{_PRIME_VENDOR}, Inc.", f"{party.legal_name} (worksite: Dallas, TX)"
            issuer_lines = ("200 Market St, Dallas, TX 75201", "ap@summittalent.example")
        worker = next(u.full_name for u in self.employees if u.id == assignment.user_id)
        sheet = PoSheet(
            issuer=issuer, issuer_lines=issuer_lines, supplier=self.company.legal_name,
            supplier_lines=(self.company.address, f"billing@{self.spec.domain}"), number=number,
            version="0 (original)" if version == 1 else f"{version - 1} (amendment)", issued=issued, terms=terms,
            requester=f"{_MANAGERS[n]} Morgan, client manager",
            period=f"{start.strftime('%m/%d/%Y')} - {end.strftime('%m/%d/%Y')}",
            lines=tuple((d.replace("{worker}", worker), q, u, e) for d, q, u, e in lines), total=total,
            instructions=tuple(instructions), end_client=end_client)
        purchase_orders.add_document(self.db, self.admin, po_id, version, _po_pdf(sheet),
                                     f"{number.lower()}-v{version}.pdf")

    def _contoso(self, step: Callable) -> None:
        """Weekly, 30-day window that voids. Its PO is set 2 h short of the billing month's confirmed
        hours (2 h held) and prints the first rate (a rate flag after the rate review, resolved).
        The second week is built but never submitted (it expires); the billing month's first week
        is rejected by the client and resubmitted under the same number, and so is one older week
        (hours that don't match the approval). The weeks before the billing month: the first two
        paid on time by one payment split across them; the rest paid 2, 4 or 6 weeks late (one
        only half), or not yet when that day hasn't come (P5-18)."""
        contoso, steady = self.parties[0], self.assignments[0]
        number = f"PO-{self.spec.code_prefix}-4500"
        terms = _COMPANY_POLICIES[self.spec.slug]["payment_terms_days"]  # as the company's own: no terms flag
        start = steady.start_date  # the PO covers the current assignment, not the ended one
        confirmed = sum(p.minutes for p in billing_hours.approved_pieces(self.db, [steady.id], start, self.month_end))
        cap = max(confirmed - 120, 0)
        ids: dict[date, int] = {}

        def create() -> None:
            po = self._po(contoso, steady, number, "hours", 6000, terms, start, cap_minutes=cap)
            self._po_document(
                po, 1, contoso, steady, number, issued=self.weeks[0], start=start, end=self.today + timedelta(days=120),
                terms=f"Net {terms} from invoice date",
                lines=[("Contract services - {worker}, straight time", f"{cap / 60:,.2f} HR", "$60.00",
                        _money(cap * 6000 // 60))],
                total=_money(cap * 6000 // 60),
                instructions=["Invoice weekly. The work week runs Sunday through Saturday.",
                              "Submit each invoice within 30 days after the week ends, or it is void.",
                              "Attach the timesheet signed by the client manager to every invoice.",
                              f"Quote PO {number} on every invoice. Hours above the PO are not payable."])
            self.contoso_po = po

        def resolve_rate() -> None:
            purchase_orders.resolve_flag(self.db, self.admin, self.contoso_po, PoFlagResolveIn(
                kind="rate", assignment_id=steady.id, note="The client agreed the new $70.00 rate; the PO is being reissued"))

        step(self.weeks[0], 8, create)
        step(self.weeks[4], 8, resolve_rate)
        periods = [w for w in self.weeks if week_end_saturday(w) <= self.month_end
                   and self._has_hours(contoso, w, week_end_saturday(w))]
        older = [w for k, w in enumerate(periods) if k != 1 and w < self.month_start]  # sent before the billing month
        reasons = {w: r for w, r in (
            (next((w for w in periods if w >= self.month_start), None), f"The PO number is missing: please add {number}"),
            (older[3] if len(older) > 3 else None, "Hours do not match the approved time: Thursday is invoiced at "
                                                   "10.00 h, the signed timesheet shows 8.00 h")) if w}
        sent: dict[date, date] = {}  # each week's invoice date (a resubmission is dated when it went again)
        for k, week in enumerate(periods):
            billed = week_end_saturday(week) + timedelta(days=1)
            step(billed, 9, lambda w=week: ids.__setitem__(w, self._invoice(contoso, w)))
            if k == 1:
                continue  # built, never submitted: its window closes and it expires
            step(billed, 10, lambda w=week: self._send(ids[w]))
            sent[week] = billed
            if week in reasons:  # rejected by the client, resubmitted under the same number
                step(billed + timedelta(days=2), 11, lambda w=week: invoices.reject(
                    self.db, self.admin, ids[w], InvoiceReasonIn(reason=reasons[w])))
                step(billed + timedelta(days=3), 10, lambda w=week: self._send(ids[w]))
                sent[week] = billed + timedelta(days=3)
        if len(older) >= 2:  # on time: one payment split across the first two
            split_on = week_end_saturday(older[1]) + timedelta(days=11)
            step(split_on, 14, lambda: self._pay(contoso, [ids[w] for w in older[:2]], split_on))
        for j, week in enumerate(older[2:]):  # late: 2, 4 or 6 weeks after the due date; the second only half
            on = sent[week] + timedelta(days=terms + 14 * (1 + j % 3))
            if on <= self.today:
                half = j == 1
                step(on, 14, lambda w=week, on=on, half=half: self._pay(
                    contoso, [ids[w]], on, amount=InvoiceRepository(self.db).get(ids[w]).total_cents // 2 if half else None))

    def _fabrikam(self, step: Callable) -> None:
        """Monthly, Net 45 from receipt. The billing month: MONTH_HOURS confirmed against a PO for
        2 h less (it prints Net 60: a terms flag, resolved), so the invoice bills the cap and holds
        2 h. Its receipt date sets the due date; the PO is amended +2 h and a supplementary invoice
        bills them (no receipt date yet: no due date); a partial payment is applied to the first.
        Before that (P5-18): an earlier PO (an amount cap) and one invoice per month of the history,
        each received 2 days after it was sent and paid on time, 40 days after receipt."""
        fabrikam = self.parties[1]
        [person] = self._linked(fabrikam)
        number = f"PO-{self.spec.code_prefix}-7710"
        hours = sum(self._month_minutes().values())
        got: dict[str, int] = {}
        closing = self.this_month
        self._fabrikam_history(step, fabrikam, person)
        rules = ["Invoice monthly, one invoice per PO per month, after the month ends.",
                 "Payment Net 45 from the day we receive a valid invoice.",
                 "Hours are approved by the client manager by email; bill approved hours only.",
                 "Hours above the PO total are not payable without a PO amendment."]

        def create() -> None:
            got["po"] = self._po(fabrikam, person, number, "hours", FABRIKAM_RATE, 60, self.month_start,
                                 cap_minutes=hours - 120)
            self._po_document(got["po"], 1, fabrikam, person, number, issued=self.month_start, start=self.month_start,
                              end=self.today + timedelta(days=120), terms="Net 60",
                              lines=[("Contract services - {worker}", f"{(hours - 120) / 60:,.2f} HR",
                                      _money(FABRIKAM_RATE), _money((hours - 120) * FABRIKAM_RATE // 60))],
                              total=_money((hours - 120) * FABRIKAM_RATE // 60), instructions=rules)

        def invoice() -> None:
            purchase_orders.resolve_flag(self.db, self.admin, got["po"], PoFlagResolveIn(
                kind="terms", note="The client confirmed Net 45 from receipt applies until the contract renewal"))
            got["invoice"] = self._invoice(fabrikam, self.month_start)
            self._send(got["invoice"])

        def amend() -> None:
            purchase_orders.amend(self.db, self.admin, got["po"], PoAmendIn(
                cap_minutes=hours, end_date=self.today + timedelta(days=120), net_terms_days=60,
                reason="The client approved the 2 extra hours"))
            self._po_document(got["po"], 2, fabrikam, person, number, issued=closing + timedelta(days=3),
                              start=self.month_start, end=self.today + timedelta(days=120), terms="Net 60",
                              lines=[("Contract services - {worker}", f"{hours / 60:,.2f} HR", _money(FABRIKAM_RATE),
                                      _money(hours * FABRIKAM_RATE // 60)),
                                     ("Amendment 1: +2.00 HR approved by the client", "", "", "")],
                              total=_money(hours * FABRIKAM_RATE // 60), instructions=rules)
            got["supplementary"] = self._invoice(fabrikam, self.month_start)
            self._send(got["supplementary"])

        step(self.month_start, 8, create)
        step(closing, 9, invoice)
        step(closing + timedelta(days=2), 10, lambda: invoices.record_receipt_date(
            self.db, self.admin, got["invoice"], ReceiptDateIn(received_on=min(closing + timedelta(days=2), self.today))))
        step(closing + timedelta(days=3), 9, amend)
        step(closing + timedelta(days=5), 14, lambda: self._pay(fabrikam, [got["invoice"]], closing + timedelta(days=5),
                                                                amount=500_000))

    def _fabrikam_history(self, step: Callable, fabrikam: Party, person: Assignment) -> None:
        """P5-18: the months before the billing month, under an earlier PO that ends the day before
        the billing month's PO starts (an assignment is on one PO at a time). Fabrikam pays on time."""
        number = f"PO-{self.spec.code_prefix}-7700"
        cap, end = 4_000_000, self.month_start - timedelta(days=1)
        got: dict[date, int] = {}

        def create() -> None:
            po = self._po(fabrikam, person, number, "amount", FABRIKAM_RATE, 45, person.start_date, end=end,
                          cap_cents=cap)
            self._po_document(po, 1, fabrikam, person, number, issued=person.start_date, start=person.start_date,
                              end=end, terms="Net 45 from invoice receipt",
                              lines=[("Contract services - {worker}", "as worked", _money(FABRIKAM_RATE), "")],
                              total=_money(cap),
                              instructions=["Invoice monthly, one invoice per PO per month, after the month ends.",
                                            "Payment Net 45 from the day we receive a valid invoice.",
                                            "Notify the requester when 80% of the PO total has been invoiced."])

        step(person.start_date, 8, create)
        month = self.history_start
        while month < self.month_start:
            month_end = (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            if self._has_hours(fabrikam, month, month_end):
                billed = month_end + timedelta(days=1)

                def send(m: date = month) -> None:
                    got[m] = self._invoice(fabrikam, m)
                    self._send(got[m])

                step(billed, 9, send)
                received = billed + timedelta(days=2)
                step(received, 10, lambda m=month, on=received: invoices.record_receipt_date(
                    self.db, self.admin, got[m], ReceiptDateIn(received_on=on)))
                if received + timedelta(days=40) <= self.today:
                    step(received + timedelta(days=40), 14, lambda m=month, on=received + timedelta(days=40):
                         self._pay(fabrikam, [got[m]], on))
            month = month_end + timedelta(days=1)

    def _litware(self, step: Callable) -> None:
        """Semi-monthly, Net 30: every half month of the history up to the billing month's end is
        invoiced the day after it ends and none is paid, so the oldest are overdue. P5-18: a PO about
        85% used (past the 80% warning), and two invoices rejected by the client and resubmitted."""
        litware = self.parties[2]
        [person] = [a for a in self._linked(litware) if a.end_date is None]
        number = f"PO-{self.spec.code_prefix}-3300"
        rate = 7500  # the assignment's bill rate (_bill_rates): no rate flag
        used = sum(p.minutes for p in billing_hours.approved_pieces(self.db, [person.id], person.start_date, self.today))
        cap = -(-used * 100 // 85 // 60) * 60  # whole hours, so the used hours are about 85% of it

        def create() -> None:
            po = self._po(litware, person, number, "hours", rate, 30, person.start_date, cap_minutes=cap)
            self._po_document(po, 1, litware, person, number, issued=person.start_date, start=person.start_date,
                              end=self.today + timedelta(days=120), terms="Net 30",
                              lines=[("Contract services - {worker}", f"{cap // 60:,} HR", _money(rate),
                                      _money(cap // 60 * rate))],
                              total=_money(cap // 60 * rate),
                              instructions=["Invoice twice a month: the 1st to the 15th, and the 16th to the month end.",
                                            "Overtime is not billable on this PO.",
                                            "Quote the client manager's approval reference on every invoice.",
                                            "Notify the requester when 80% of the PO hours have been invoiced."])

        step(person.start_date, 8, create)
        rejections = ("The approval reference is missing: please quote the client manager's approval",
                      "Hours do not match the approved time: the approval shows 8.00 h less for this period")
        ids: dict[date, int] = {}
        day, n = self.history_start, 0
        while day <= self.month_end:
            period = period_containing(day, "semi_monthly")
            if self._has_hours(litware, period.start, period.end):
                billed = period.end + timedelta(days=1)
                step(billed, 9, lambda p=period: ids.__setitem__(p.start, self._invoice(litware, p.start)))
                step(billed, 10, lambda p=period: self._send(ids[p.start]))
                if n in (1, 3):  # the 2nd and 4th: returned by the client, sent again 3 days later
                    reason = rejections[n // 2]
                    step(billed + timedelta(days=3), 11, lambda p=period, r=reason: invoices.reject(
                        self.db, self.admin, ids[p.start], InvoiceReasonIn(reason=r)))
                    step(billed + timedelta(days=6), 10, lambda p=period: self._send(ids[p.start]))
                n += 1
            day = period.end + timedelta(days=1)

    def _tailspin(self, step: Callable) -> None:
        """P5-18: Tailspin is reached through the prime vendor, which issues the PO for Priya's second
        assignment. It ends in 10 days (the Assignments board shows "Expires"). No invoices: Tailspin
        bills through its portal, so these hours stay unbilled."""
        tailspin, person = self.parties[3], self.second_assignment
        terms = _COMPANY_POLICIES[self.spec.slug]["payment_terms_days"]
        number, cap, end = f"SUM-{self.spec.code_prefix}-5120", 6_000_000, self.today + timedelta(days=10)

        def create() -> None:
            po = self._po(tailspin, person, number, "amount", None, terms, person.start_date, end=end, cap_cents=cap)
            self._po_document(po, 1, tailspin, person, number, issued=person.start_date, start=person.start_date,
                              end=end, terms=f"Net {terms}, from receipt of a valid invoice",
                              lines=[("Contract services - {worker} (C2C via Ridge Staffing)", "as worked",
                                      "per assignment", "")],
                              total=_money(cap),
                              instructions=["Time is approved by the end-client manager in the Beeline portal.",
                                            "Submit invoices every two weeks through the Beeline portal.",
                                            "Weekend support is billed at double time (pre-approved).",
                                            "Payment is not contingent on payment from the end client."])

        step(person.start_date, 8, create)

    def _policies(self) -> None:
        """First versions start with the assignments (a scope's first version may be backdated), so
        the whole history falls under them; the future version must start after today."""
        start = self.weeks[0] - timedelta(days=60)

        def save(actor: User, scope: str, scope_id: int | None, changes: dict, on: date, reason: str) -> None:
            policies.create_version(self.db, actor, scope, scope_id,
                                    PolicyVersionIn(effective_from=on, changes=changes, reason=reason))

        save(self.owner, PolicyScope.COMPANY, None, _COMPANY_POLICIES[self.spec.slug], start, "Company standard terms")
        by_name = {p.name: p for p in self.parties}
        for name, changes in _CLIENT_POLICIES.items():
            if changes.get("invoice_frequency") == "biweekly":
                changes = {**changes, "period_anchor_date": self.weeks[0].isoformat()}
            save(self.admin, PolicyScope.PARTY, by_name[name].id, changes, start, f"From the {name} MSA")
        next_month = (self.today.replace(day=1) + timedelta(days=32)).replace(day=1)
        save(self.admin, PolicyScope.PARTY, by_name[_FUTURE_CLIENT].id, _FUTURE_CHANGE, next_month,
             "Contract renewal: Net 60")
        save(self.admin, PolicyScope.ASSIGNMENT, self.second_assignment.id, {"overtime_multiplier": "2"},
             self.weeks[2], "Weekend support at double time")

    def _finish_edge_cases(self) -> None:
        if len(self.employees) > DEACTIVATED:
            gone = self.employees[DEACTIVATED]
            gone.is_active = False
            gone.token_version += 1
            audit.record(self.db, self.admin, AuditAction.DEACTIVATED, gone)
        if len(self.employees) > NEW_HIRE:  # never signed in: must choose a password first
            new = self.employees[NEW_HIRE]
            new.must_change_password = True
            new.temp_password_expires_at = datetime.now(timezone.utc) + timedelta(hours=get_settings().temp_password_hours)


# ---------------------------------------------------------------- entry points
class BadDemoPassword(ValueError):
    """APP_ENV=demo without a usable DEMO_PASSWORD."""


def seed_password() -> str:
    """Development: SEED_PASSWORD, written above for anyone with the code. The public demo: DEMO_PASSWORD
    from the server's settings, so the code does not give away the demo's password."""
    s = get_settings()
    if not s.is_demo:
        return SEED_PASSWORD
    if len(s.demo_password) < 12 or s.demo_password == SEED_PASSWORD:
        raise BadDemoPassword("APP_ENV=demo needs DEMO_PASSWORD: at least 12 characters, and not the development "
                              "password written in scripts/seed.py. Nothing was changed.")
    return s.demo_password


def seed(reset: bool = False) -> int:
    try:
        require_demo_or_development()
        password = seed_password()  # before anything is deleted
    except (NotDevelopment, BadDemoPassword) as exc:
        print(exc)
        return 1
    if reset:
        removed = delete_seed_companies()
        print(f"Removed {len(removed)} seed compan{'y' if len(removed) == 1 else 'ies'} and their data.")
    with session_factory()() as db:
        if db.scalar(select(Company.id).where(Company.slug.in_(SEED_SLUGS))) is not None:
            print("The seed companies already exist. Run with --reset to delete and recreate them.")
            return 1
    password_hash = hash_password(password, full_strength=True)
    logins: list[tuple[str, str, str]] = []
    for spec in COMPANIES:
        with session_factory()() as db:
            logins += _Seeder(db, spec, password_hash).run()
    shown = "DEMO_PASSWORD (from the settings)" if get_settings().is_demo else SEED_PASSWORD
    print(f"\nSeeded {len(COMPANIES)} companies. Every account's password: {shown}\n")
    for company, role, email in logins:
        print(f"  {company:22} {role:6} {email}")
    print("\nnora.quinn@bluepeak.example must choose a new password at first sign-in; "
          "grace.liu@northwind.example and lucas.silva@bluepeak.example are deactivated.")
    print("Policies: each company, its four clients (not the prime vendor) and one assignment; "
          "see Admin > Policies as an owner or admin.")
    print("Billing: last month is fully confirmed and invoiced (Fabrikam 160 h + 2 h held, then a $100 "
          "supplementary; Contoso expired, rejected-and-resubmitted and paid weeks; Litware overdue). "
          f"Before it, {HISTORY_MONTHS} months of history: paid on time (Fabrikam), late (Contoso), not at all "
          "(Litware). See Billing > Invoices, Payments and Deadlines, and docs/demo-story.md.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Demo data for two fictional companies (development or demo).")
    parser.add_argument("--reset", action="store_true", help="delete the seed companies first, then recreate them")
    return seed(parser.parse_args(argv).reset)


if __name__ == "__main__":
    use_admin_login()  # a person on the server: the admin login, not the app's restricted one
    sys.exit(main())
