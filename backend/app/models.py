"""ORM models. All money is stored as integer cents — never floats."""
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import day_codes, get_settings
from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _first_of_this_month() -> date:
    return date.today().replace(day=1)


class Role:
    USER = "user"
    ADMIN = "admin"
    # Exactly one per company. Never granted by the API; set when a company is created, at startup
    # for the default company, or by scripts/recover_owner.py.
    OWNER = "owner"
    ADMINS = (ADMIN, OWNER)


_ONLY_OWNER_ROWS = text("role = 'owner'")


DEFAULT_TIME_ZONE = "America/Chicago"


class CompanyStatus:
    ACTIVE = "active"
    SUSPENDED = "suspended"  # nobody in the company can sign in


class Company(Base):
    """A firm using the product. Every company-owned row carries its company_id; a signed-in user
    only ever sees their own company's rows (see app/db.py, and row-level security on PostgreSQL)."""
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default=CompanyStatus.ACTIVE)
    # Settings (kept minimal): shown in the app and on outgoing email.
    display_name: Mapped[str] = mapped_column(String(200), default="")
    logo_path: Mapped[str] = mapped_column(String(500), default="")
    primary_color: Mapped[str] = mapped_column(String(7), default="")
    email_sender_name: Mapped[str] = mapped_column(String(200), default="")
    # Receives the public website's Contact Us / Free Business Assessment forms. At most one
    # company (enforced by the database); only Kalven for now.
    website_inquiries_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # IANA time zone; every policy date (billing periods, deadlines, due dates) is in it.
    time_zone: Mapped[str] = mapped_column(String(64), default=DEFAULT_TIME_ZONE, server_default=DEFAULT_TIME_ZONE)
    # From this date, work entries need a client assignment; unassigned ones are listed for an admin.
    # Earlier days are left as they are. Set by the owner on the Company page.
    assignment_cutoff_date: Mapped[date] = mapped_column(Date, default=_first_of_this_month)
    # When an admin confirmed the one-time conversion of profile client details into clients,
    # contacts and assignments (services/profile_clients.py). From then on the profile's client
    # fields are read-only, shown from the assignment. None = not converted yet.
    profile_clients_converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The seller on every invoice (Phase 3 Step 7). Set by the owner; invoices can't reach Ready without.
    legal_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    address: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Second-person check: whoever built an invoice can't submit it. Default off; can't be switched
    # on with fewer than two active admins/owner.
    second_person_check: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Bank details for invoices (7b): encrypted with INVOICE_BANK_KEY; only the last 4 digits of the
    # account number are kept readable. A change makes the next invoice to each client need "Confirm".
    bank_details_encrypted: Mapped[str] = mapped_column(Text, default="", server_default="")
    bank_last4: Mapped[str] = mapped_column(String(4), default="", server_default="")
    bank_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bank_changed_by_email: Mapped[str] = mapped_column(String(255), default="", server_default="")
    # When the reminder emails go out, in the company's time zone (Admin › Reminders, owner and
    # admins). Days are "thu,fri" codes; "" = none. A new company starts from the .env defaults.
    timesheet_reminder_days: Mapped[str] = mapped_column(
        String(30), default=lambda: day_codes(get_settings().timesheet_reminder_days), server_default="thu,fri")
    timesheet_reminder_hour: Mapped[int] = mapped_column(
        Integer, default=lambda: get_settings().timesheet_reminder_hour, server_default="9")
    admin_digest_days: Mapped[str] = mapped_column(
        String(30), default=lambda: day_codes(get_settings().admin_digest_days), server_default="fri,sat,sun")
    admin_digest_hour: Mapped[int] = mapped_column(
        Integer, default=lambda: get_settings().admin_digest_hour, server_default="9")
    # When the app's own client emails go out (P6-18, services/daily_messages.py): once a day at this
    # hour in each CLIENT's time zone (the company's when the client has none). Weekdays only = items
    # that come due on a Saturday or Sunday wait until Monday. Off by default: weekends are allowed on
    # purpose (owner, 2026-11-12), and the admins can switch it on.
    client_send_hour: Mapped[int] = mapped_column(Integer, default=9, server_default="9")
    client_weekdays_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Agents (Phase 6 Step 5). The monthly AI cost limit in US cents: NULL = the platform default for
    # this environment (config.ai_limit_cents_default); set with scripts/platform_admin.py.
    ai_monthly_limit_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The month ("2026-11") the owner was last emailed at 80% and at 100% of the limit: once each a month.
    ai_alert_80_month: Mapped[str] = mapped_column(String(7), default="", server_default="")
    ai_alert_100_month: Mapped[str] = mapped_column(String(7), default="", server_default="")
    # When the daily agent jobs are queued, "HH:MM" in the company's time zone.
    agents_daily_time: Mapped[str] = mapped_column(String(5), default="06:00", server_default="06:00")
    # Emergency stop (P6-17 item 1): every agent of the company, or the agents named in the list.
    agents_stopped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    agents_stopped_list: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CompanyOwned:
    """Mixin for every table whose rows belong to one company. The column is NOT NULL; the request's
    company is filled in automatically and every query is filtered by it (app/db.py)."""
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), index=True)


class PlatformAdmin(Base):
    """Runs the platform (creates companies and their owners). Not tied to any company and never in
    the users table. Managed with scripts/platform_admin.py; signs in on the platform address
    (P7-06a) with a password AND an authenticator code."""
    __tablename__ = "platform_admins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # The authenticator secret, encrypted with PLATFORM_TOTP_KEY ("" = not set up: no web sign-in).
    totp_secret_encrypted: Mapped[str] = mapped_column(Text, default="", server_default="")
    # The 30-second time step of the last code accepted: a code is never accepted twice.
    totp_last_step: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class PlatformSession(Base):
    """One signed-in browser on the platform address. The cookie holds a random token; only its
    SHA-256 hash is stored. Ends after PLATFORM_IDLE_MINUTES without a user action, after
    PLATFORM_SESSION_HOURS in all, at sign-out, or when the admin is deactivated."""
    __tablename__ = "platform_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    admin_id: Mapped[int] = mapped_column(ForeignKey("platform_admins.id", ondelete="CASCADE"), index=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)  # the admin's at sign-in
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    ip: Mapped[str] = mapped_column(String(64), default="")


class PlatformAuditEntry(Base):
    """Every platform sign-in, failed try, sign-out and action. The app's database login may only add
    and read rows (migration 0035): never change or delete one."""
    __tablename__ = "platform_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    admin_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    admin_email: Mapped[str] = mapped_column(String(255), default="")  # "" for an unknown email
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=dict)
    ip: Mapped[str] = mapped_column(String(64), default="")


class ReceiptStatus:
    PROCESSING = "processing"      # AI pipeline running in the background
    NEEDS_REVIEW = "needs_review"  # pipeline paused, waiting for the user to check/edit
    CONFIRMED = "confirmed"        # counted in weekly reports
    FAILED = "failed"              # AI could not read it; user can still enter it manually


class ExpenseKind:
    REIMBURSABLE = "reimbursable"  # reimbursed to the employee only
    BILLABLE = "billable"          # reimbursed to the employee AND billed to the client (bill_assignment_id)


class User(CompanyOwned, Base):
    __tablename__ = "users"
    # One owner per company, enforced by the database: a unique index over only owner rows.
    __table_args__ = (
        Index("uq_users_one_owner_per_company", "company_id", unique=True,
              sqlite_where=_ONLY_OWNER_ROWS, postgresql_where=_ONLY_OWNER_ROWS),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default=Role.USER)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    # Set while the account holds a system-generated temporary password; sign-in with it is refused
    # after this moment. NULL = the current password is the user's own.
    temp_password_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # APPROVED pay rates (cents per hour) — the only rates ever used for pay. NULL = none approved yet.
    hourly_rate_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overtime_rate_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Rates the user has REQUESTED, waiting for the admin. Cleared when approved or rejected.
    requested_hourly_rate_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requested_overtime_rate_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rate_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rate_admin_comment: Mapped[str] = mapped_column(Text, default="")  # reason for the last rejection
    # Stamped into every sign-in token. Bumped when the password changes or is reset, which makes
    # all older tokens invalid (signs the user out on other devices).
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Admins only: email this account when an employee submits a timesheet / expenses.
    # Switched on and off by the owner (Notifications page).
    notify_timesheets: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    notify_expenses: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    notify_advances: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    receipts: Mapped[list["Receipt"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Receipt(CompanyOwned, Base):
    __tablename__ = "receipts"
    __table_args__ = (
        UniqueConstraint("user_id", "image_sha256", name="uq_receipt_user_image"),
        CheckConstraint("(expense_kind = 'billable') = (bill_assignment_id IS NOT NULL)",
                        name="ck_receipt_billable_has_assignment"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default=ReceiptStatus.PROCESSING, index=True)

    image_path: Mapped[str] = mapped_column(String(500))
    image_sha256: Mapped[str] = mapped_column(String(64))
    original_filename: Mapped[str] = mapped_column(String(255), default="")

    merchant: Mapped[str] = mapped_column(String(255), default="")
    receipt_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    week_start: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)  # Sunday of the receipt's week
    subtotal_cents: Mapped[int] = mapped_column(Integer, default=0)
    tax_cents: Mapped[int] = mapped_column(Integer, default=0)
    tip_cents: Mapped[int] = mapped_column(Integer, default=0)
    total_cents: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="USD")

    draft_json: Mapped[str] = mapped_column(Text, default="")     # AI output awaiting review
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    error: Mapped[str] = mapped_column(Text, default="")
    pipeline_thread_id: Mapped[str] = mapped_column(String(64), default="")  # LangGraph checkpoint thread
    # Set when the user submits the receipt's week to the admin. Submitted receipts are locked.
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # ExpenseKind (Phase 3 Step 6). Set by the employee at confirm, pre-filled from the client's
    # policy; an admin may change it (audited) until it is invoiced. Billable = the assignment
    # whose client is billed; the client's policy says which part (categories) and the markup.
    expense_kind: Mapped[str] = mapped_column(String(20), default=ExpenseKind.REIMBURSABLE,
                                              server_default=ExpenseKind.REIMBURSABLE)
    bill_assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("assignments.id", ondelete="RESTRICT"), nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    user: Mapped[User] = relationship(back_populates="receipts")
    line_items: Mapped[list["LineItem"]] = relationship(
        back_populates="receipt", cascade="all, delete-orphan", order_by="LineItem.position"
    )


class LineItem(CompanyOwned, Base):
    __tablename__ = "line_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    receipt_id: Mapped[int] = mapped_column(ForeignKey("receipts.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(String(500))
    amount_cents: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(40), index=True)
    # Item amount + its proportional share of tax/tip/fees/discounts.
    # Summing allocated_cents over a receipt equals total_cents exactly.
    allocated_cents: Mapped[int] = mapped_column(Integer)

    receipt: Mapped[Receipt] = relationship(back_populates="line_items")


class EntryType:
    WORK = "work"
    HOLIDAY = "holiday"
    TIME_OFF = "time_off"
    ALL = (WORK, HOLIDAY, TIME_OFF)


class TimeEntry(CompanyOwned, Base):
    """Hours of one kind on one day: a user may have several entries a day, one per assignment and
    type (e.g. 4 h for client A + 4 h for client B, or 4 h work + 4 h time off). Time is integer
    minutes, never floats. Pay sums a day's entries first, so it is the same however a day is split
    (D-18). Regular/overtime are NOT stored: they depend on the whole week and are computed on read.
    Unique per (user, day, assignment, type), an empty assignment counting as one value: the index
    is defined below the class, because it uses COALESCE."""
    __tablename__ = "time_entries"
    __table_args__ = (CheckConstraint("NOT (internal AND assignment_id IS NOT NULL)",
                                      name="ck_time_entry_internal_no_assignment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_date: Mapped[date] = mapped_column(Date)
    week_start: Mapped[date] = mapped_column(Date, index=True)  # Sunday of the work date's week
    minutes: Mapped[int] = mapped_column(Integer)
    # EntryType. Affects billing only (holidays and time off never count toward billing overtime);
    # pay counts every minute as before (D-18).
    entry_type: Mapped[str] = mapped_column(String(20), default=EntryType.WORK, server_default=EntryType.WORK)
    # The client assignment worked on. NULL = internal work (internal = true), or not assigned yet
    # (internal = false; an admin assigns those from the company's cutoff date on;
    # services/time_entries.py).
    assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("assignments.id", ondelete="RESTRICT"), nullable=True, index=True)
    # "Internal" chosen explicitly (by the employee, or an admin). Never set with an assignment.
    internal: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # NULL = billable as policy says (work on an assignment; holidays and time off per policy).
    # true / false = an admin's override, audited. Billing only: pay never looks at it.
    billable_override: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    note: Mapped[str] = mapped_column(String(500), default="")
    # The submission this entry was sent in. NULL = not submitted yet (editable). A day is submitted
    # whole, so all its entries share it. Cleared again if the admin sends that submission back.
    submission_id: Mapped[int | None] = mapped_column(
        ForeignKey("timesheet_submissions.id", ondelete="SET NULL"), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


Index("uq_time_entry_slot", TimeEntry.user_id, TimeEntry.work_date, func.coalesce(TimeEntry.assignment_id, 0),
      TimeEntry.entry_type, unique=True)


class TimesheetStatus:
    DRAFT = "draft"          # collecting screenshots for the next submission
    SUBMITTED = "submitted"  # waiting for the admin; its days are locked
    APPROVED = "approved"    # admin approved; its days are locked for good
    RETURNED = "returned"    # admin sent it back with a comment; its days are editable again


class TimesheetSubmission(CompanyOwned, Base):
    """One batch of days a user sent for approval, plus the screenshots that back it up.

    A week can have several (e.g. Mon–Wed, then Thu–Fri). At most one per week is a DRAFT:
    it collects screenshots until the user submits the days logged since the last submission.
    Hours, rates and pay are snapshotted at submission, so the admin approves exactly what was sent.
    """
    __tablename__ = "timesheet_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    week_start: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default=TimesheetStatus.DRAFT, index=True)

    first_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    days_worked: Mapped[int] = mapped_column(Integer, default=0)
    total_minutes: Mapped[int] = mapped_column(Integer, default=0)
    regular_minutes: Mapped[int] = mapped_column(Integer, default=0)
    overtime_minutes: Mapped[int] = mapped_column(Integer, default=0)
    # Of total_minutes, the holiday and time-off hours (the rest is work).
    holiday_minutes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    time_off_minutes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Pay rates in force when submitted (cents per hour) and the resulting pay. NULL = rates not set.
    hourly_rate_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overtime_rate_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    regular_pay_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overtime_pay_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)

    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    admin_comment: Mapped[str] = mapped_column(Text, default="")
    # When the user acknowledged the send-back pop-up. NULL on a RETURNED submission = still to be seen.
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    attachments: Mapped[list["TimesheetAttachment"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan", order_by="TimesheetAttachment.id"
    )


class TimesheetAttachment(CompanyOwned, Base):
    """A screenshot of the approved timesheet (e.g. from a client's system) for one week."""
    __tablename__ = "timesheet_attachments"
    __table_args__ = (UniqueConstraint("submission_id", "image_sha256", name="uq_timesheet_attachment_image"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("timesheet_submissions.id", ondelete="CASCADE"), index=True)
    image_path: Mapped[str] = mapped_column(String(500))
    image_sha256: Mapped[str] = mapped_column(String(64))
    original_filename: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    submission: Mapped[TimesheetSubmission] = relationship(back_populates="attachments")


class ActivityEvent(CompanyOwned, Base):
    """Append-only usage log: who did what, when. Read by the admin Activity page.
    `detail` is a short JSON string with ids/counts only — never passwords, tokens or file contents."""
    __tablename__ = "activity_events"
    # NULL = not tied to a company (e.g. a failed sign-in with an unknown email).
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), nullable=True, index=True)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    event: Mapped[str] = mapped_column(String(50), index=True)
    detail: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class AuditAction:
    CREATED = "created"
    EDITED = "edited"
    DEACTIVATED = "deactivated"
    REACTIVATED = "reactivated"
    TEMPORARY_PASSWORD_ISSUED = "temporary_password_issued"  # admin reset (the password itself is never stored)
    PASSWORD_CHANGE_FORCED = "password_change_forced"  # no longer offered; kept so older entries read correctly
    DELETED = "deleted"
    PROMOTED_TO_SUPER_ADMIN = "promoted_to_super_admin"      # (older entries) before companies had owners
    PROMOTED_TO_OWNER = "promoted_to_owner"                  # startup, when the default company had no owner
    RECOVERY_PASSWORD_RESET = "recovery_password_reset"      # scripts/recover_owner.py
    RECOVERY_REASSIGNED = "recovery_reassigned"              # scripts/recover_owner.py
    POLICY_VERSION_CREATED = "policy_version_created"        # target_role "policy" (AUDIT_POLICY_TARGET)
    BILL_RATE_ADDED = "bill_rate_added"                      # target_role "policy": billing terms, seen by admins
    TIME_ENTRY_ASSIGNED = "time_entry_assigned"              # an admin set an entry's client (target: the employee)
    TIME_ENTRY_BILLABLE_SET = "time_entry_billable_set"      # an admin overrode an entry's billable flag
    PROFILE_CLIENTS_CONVERTED = "profile_clients_converted"  # target_role "policy": the one-time helper
    BULK_IMPORT = "bulk_import"                              # target_role "policy": a workbook imported (Step 10)
    PO_CREATED = "po_created"                                # target_role "policy": purchase orders (Step 4)
    PO_AMENDED = "po_amended"
    PO_ASSIGNMENTS_SET = "po_assignments_set"
    PO_STATUS_SET = "po_status_set"
    PO_DOCUMENT_ADDED = "po_document_added"
    PO_FLAG_RESOLVED = "po_flag_resolved"                    # a terms or rate mismatch resolved by a person
    CLIENT_APPROVAL_CONFIRMED = "client_approval_confirmed"  # target_role "policy": client approvals (Step 5)
    CLIENT_APPROVAL_DISPUTED = "client_approval_disputed"
    CLIENT_APPROVAL_WITHDRAWN = "client_approval_withdrawn"
    EXPENSE_TAG_CHANGED = "expense_tag_changed"              # an admin changed a receipt's reimbursable/billable tag
    INVOICE_BUILT = "invoice_built"                          # target_role "policy": invoices (Step 7)
    INVOICE_READY = "invoice_ready"
    INVOICE_SUBMITTED = "invoice_submitted"
    INVOICE_ACCEPTED = "invoice_accepted"
    INVOICE_REJECTED = "invoice_rejected"
    INVOICE_VOIDED = "invoice_voided"
    INVOICE_EXPIRED = "invoice_expired"
    COMPANY_BILLING_SET = "company_billing_set"              # legal name, address, second-person check
    BANK_DETAILS_CHANGED = "bank_details_changed"
    INVOICE_RECEIPT_DATE_SET = "invoice_receipt_date_set"    # target_role "policy": payments (Step 8)
    INVOICE_PAID = "invoice_paid"
    INVOICE_UNPAID = "invoice_unpaid"                        # a payment removed or voided: no longer paid in full
    PAYMENT_RECORDED = "payment_recorded"
    PAYMENT_ALLOCATED = "payment_allocated"
    PAYMENT_ALLOCATION_REMOVED = "payment_allocation_removed"
    PAYMENT_VOID_REQUESTED = "payment_void_requested"
    PAYMENT_VOIDED = "payment_voided"
    PAYMENT_CHECKED = "payment_checked"                      # the second person confirmed what was waiting
    PAYMENT_CHECK_DECLINED = "payment_check_declined"
    PAYMENT_REMINDER_SENT = "payment_reminder_sent"
    REMINDER_TIMES_SET = "reminder_times_set"                # target_role "policy": Admin › Reminders (Step 11)
    AGENT_PROPOSAL_ACCEPTED = "agent_proposal_accepted"      # Phase 6: a person (or an "act" rule) accepted it
    AGENT_PROPOSAL_EDITED = "agent_proposal_edited"          # accepted after a person changed the draft
    AGENT_PROPOSAL_REJECTED = "agent_proposal_rejected"
    AGENT_FLAG_RAISED = "agent_flag_raised"                  # an accepted internal flag
    AGENTS_STOPPED = "agents_stopped"                        # the emergency stop (target_role "policy": "Agents")
    AGENTS_RESTARTED = "agents_restarted"
    WAITING_MESSAGE_CANCELLED = "waiting_message_cancelled"  # P6-18: an admin cancelled a waiting client email


# audit_log.target_role of policy changes: the target is a policy scope (labelled in target_email), not an account.
AUDIT_POLICY_TARGET = "policy"


class AuditEntry(CompanyOwned, Base):
    """Append-only record of privileged account actions.

    No foreign keys on purpose: actor and target are copied in as plain text, so entries outlive
    the accounts they mention and are never cascade-deleted. The database refuses UPDATE and DELETE
    on this table (triggers in migration 0004); the API has no route that edits or deletes it.
    `changes` is JSON of changed fields — never passwords or hashes."""
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # NULL = the system (startup / script)
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(50), index=True)
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_email: Mapped[str] = mapped_column(String(255), default="")
    # The target's role when the action happened — decides who may see the entry.
    target_role: Mapped[str] = mapped_column(String(20), index=True)
    changes: Mapped[str] = mapped_column(Text, default="{}")
    # Agent work (P6-01a, D-24 decision 2): the person a delegated agent run acted for (copied in as
    # plain text like the actor), and the run that made the change. Blank for people's own actions.
    on_behalf_of_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    on_behalf_of_email: Mapped[str] = mapped_column(String(255), default="", server_default="")
    run_id: Mapped[str] = mapped_column(String(64), default="", server_default="", index=True)


class LoginFailure(Base):
    """One failed sign-in, kept briefly to slow down password guessing (see services/login_limits.py).
    The email is stored only as a SHA-256 hash: people sometimes type a password into the email box."""
    __tablename__ = "login_failures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email_hash: Mapped[str] = mapped_column(String(64), index=True)
    ip: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class InquiryKind:
    CONTACT = "contact"          # Contact Us form
    ASSESSMENT = "assessment"    # Free Business Assessment form


class EmailStatus:
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    NOT_CONFIGURED = "not_configured"  # SMTP or INQUIRY_NOTIFY_TO not set in .env


class Inquiry(CompanyOwned, Base):
    """A message sent from the public website (Contact Us / Free Business Assessment).
    Read in the admin portal's Inquiries page; an email alert is also sent when SMTP is configured."""
    __tablename__ = "inquiries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    # Contact: "Send to" (General, Sales, ...). Assessment: the chosen category.
    topic: Mapped[str] = mapped_column(String(200), default="")
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str] = mapped_column(String(50), default="")
    subject: Mapped[str] = mapped_column(String(300), default="")
    company: Mapped[str] = mapped_column(String(200), default="")
    job_title: Mapped[str] = mapped_column(String(200), default="")
    industry: Mapped[str] = mapped_column(String(200), default="")
    best_day: Mapped[str] = mapped_column(String(100), default="")
    best_time: Mapped[str] = mapped_column(String(100), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), index=True)
    email_status: Mapped[str] = mapped_column(String(20), default=EmailStatus.PENDING)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)



class EmployeeProfile(CompanyOwned, Base):
    """An employee's profile: their role and responsibilities and the client they work for
    (maintained by admins), plus contact details the employee keeps up to date themselves.
    One row per user, created on first save; no row = nothing filled in yet."""
    __tablename__ = "employee_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)

    # --- set by the employee
    phone: Mapped[str] = mapped_column(String(50), default="")
    address: Mapped[str] = mapped_column(Text, default="")
    emergency_contact_name: Mapped[str] = mapped_column(String(200), default="")
    emergency_contact_phone: Mapped[str] = mapped_column(String(50), default="")

    # --- set by an admin: role and responsibilities
    employee_code: Mapped[str] = mapped_column(String(50), default="")
    job_title: Mapped[str] = mapped_column(String(200), default="")
    department: Mapped[str] = mapped_column(String(200), default="")
    employment_type: Mapped[str] = mapped_column(String(50), default="")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    work_location: Mapped[str] = mapped_column(String(200), default="")
    reports_to: Mapped[str] = mapped_column(String(200), default="")
    # One responsibility per line.
    responsibilities: Mapped[str] = mapped_column(Text, default="")

    # --- set by an admin: the client the employee is placed with
    client_name: Mapped[str] = mapped_column(String(200), default="")
    client_project: Mapped[str] = mapped_column(String(200), default="")
    client_address: Mapped[str] = mapped_column(Text, default="")
    client_manager_name: Mapped[str] = mapped_column(String(200), default="")
    client_manager_email: Mapped[str] = mapped_column(String(255), default="")
    client_manager_phone: Mapped[str] = mapped_column(String(50), default="")
    assignment_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    assignment_end: Mapped[date | None] = mapped_column(Date, nullable=True)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class AdvanceCategory:
    SALARY = "Salary"
    TRAVEL = "Travel"
    ACCOMMODATION = "Accommodation"
    EXPENSES = "Expenses"
    OTHER = "Other"
    ALL = (SALARY, TRAVEL, ACCOMMODATION, EXPENSES, OTHER)


class AdvanceStatus:
    REQUESTED = "requested"  # employee asked; waiting for an admin
    APPROVED = "approved"    # admin agreed; not paid out yet
    REJECTED = "rejected"    # admin said no (with a reason)
    PAID = "paid"            # money given to the employee; repayments reduce the balance
    SETTLED = "settled"      # repayments cover the full amount (set automatically)


class Advance(CompanyOwned, Base):
    """Money the company gives an employee ahead of time (salary, travel, accommodation, ...).
    The employee requests it (or an admin records it), an admin approves and marks it paid, then
    admins record repayments until the balance reaches zero. Amounts are integer cents."""
    __tablename__ = "advances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(30))
    amount_cents: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, default="")
    needed_by: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=AdvanceStatus.REQUESTED, index=True)

    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # Set when an admin records the advance directly instead of the employee requesting it.
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    admin_comment: Mapped[str] = mapped_column(Text, default="")
    paid_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_method: Mapped[str] = mapped_column(String(50), default="")
    payment_reference: Mapped[str] = mapped_column(String(100), default="")

    repayments: Mapped[list["AdvanceRepayment"]] = relationship(
        back_populates="advance", cascade="all, delete-orphan", order_by="AdvanceRepayment.repaid_on"
    )

    @property
    def repaid_cents(self) -> int:
        return sum(r.amount_cents for r in self.repayments)

    @property
    def balance_cents(self) -> int:
        """What the employee still owes: only once the advance has been paid out."""
        return self.amount_cents - self.repaid_cents if self.status in (AdvanceStatus.PAID, AdvanceStatus.SETTLED) else 0


class AdvanceRepayment(CompanyOwned, Base):
    """Part of an advance paid back (or deducted from pay), recorded by an admin."""
    __tablename__ = "advance_repayments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    advance_id: Mapped[int] = mapped_column(ForeignKey("advances.id", ondelete="CASCADE"), index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    repaid_on: Mapped[date] = mapped_column(Date)
    method: Mapped[str] = mapped_column(String(50), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    advance: Mapped[Advance] = relationship(back_populates="repayments")


class ReminderLog(CompanyOwned, Base):
    """One reminder email sent to one user on one day. The unique key is the claim: whichever
    process inserts the row first sends the email, so restarts or several workers never send twice."""
    __tablename__ = "reminder_log"
    __table_args__ = (UniqueConstraint("user_id", "kind", "sent_on", name="uq_reminder_user_kind_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # "timesheet"
    sent_on: Mapped[date] = mapped_column(Date)    # the day in the company's time zone
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class OutboxStatus:
    PENDING = "pending"  # waiting to be sent (first try, or a retry after a failure)
    SENDING = "sending"  # a process is sending it right now
    SENT = "sent"
    FAILED = "failed"    # gave up after the last attempt; see last_error


class OutgoingEmail(CompanyOwned, Base):
    """A notification email. Queued first, then sent; a failed send is retried with growing gaps
    (services/email_outbox.py), so a mail-server hiccup or a restart never loses an email."""
    __tablename__ = "email_outbox"
    # NULL = not tied to a company (a platform email, e.g. to the product team).
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), nullable=True, index=True)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))  # e.g. "timesheet_status", "timesheet_reminder"
    # "chasing" or "transactional", from the kind's tag (app/email_kinds.py). Only chasing client
    # emails count toward a contact's limits.
    category: Mapped[str] = mapped_column(String(20), default="transactional", server_default="transactional")
    to_addresses: Mapped[str] = mapped_column(Text)  # comma-separated
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    # The body holds a temporary password: it is wiped once the email is sent or given up.
    contains_secret: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20), default=OutboxStatus.PENDING, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str] = mapped_column(Text, default="", server_default="")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Where replies go (e.g. the visitor who sent a lead). Empty = replies go to the sender.
    reply_to: Mapped[str] = mapped_column(String(255), default="", server_default="")
    # Comma-separated, like to_addresses. BCC never appears in a header (app/mailer.py).
    cc_addresses: Mapped[str] = mapped_column(Text, default="", server_default="")
    bcc_addresses: Mapped[str] = mapped_column(Text, default="", server_default="")
    # One stored file sent with it (an invoice's PDF, as submitted): its storage key, and the file
    # name the recipient sees. Empty = no attachment.
    attachment_key: Mapped[str] = mapped_column(String(500), default="", server_default="")
    attachment_name: Mapped[str] = mapped_column(String(200), default="", server_default="")


class LeadKind:
    DEMO = "demo"          # Book a demo
    QUESTION = "question"  # Ask us anything


class Lead(Base):
    """A Book a demo or Ask us anything submission from the product's landing page. Platform-level:
    it belongs to no company (and is never Kalven's), so it has no company_id. The app's database
    login may only INSERT here (migration 0017), so inserts must not read anything back."""
    __tablename__ = "leads"
    __table_args__ = {"implicit_returning": False}  # no INSERT ... RETURNING: that would need SELECT

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str] = mapped_column(String(255))
    company: Mapped[str] = mapped_column(String(200), default="")
    consultants_placed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    question: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class LeadRateLimit(Base):
    """One landing-page form submission, for the per-network hourly limit: a keyed hash of the IP
    (never the IP itself) and when. Rows older than 24 hours are deleted as new ones arrive."""
    __tablename__ = "lead_rate_limits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ip_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


# ---------------------------------------------------------------- parties and assignments (Phase 2)
class PartyType:
    CLIENT = "client"
    PRIME_VENDOR = "prime_vendor"
    SUB_VENDOR = "sub_vendor"
    END_CLIENT_REFERENCE = "end_client_reference"  # the end client named on paperwork, never billed directly
    ALL = (CLIENT, PRIME_VENDOR, SUB_VENDOR, END_CLIENT_REFERENCE)


class Party(CompanyOwned, Base):
    """A company the firm bills or works through. parent_party_id links a vendor chain (e.g. an end
    client reached via a prime vendor); the chain logic comes in Phase 3."""
    __tablename__ = "parties"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_party_company_name"),
        CheckConstraint("type IN ('client', 'prime_vendor', 'sub_vendor', 'end_client_reference')",
                        name="ck_party_type"),
        CheckConstraint("parent_party_id IS NULL OR parent_party_id <> id", name="ck_party_not_own_parent"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(30))
    legal_name: Mapped[str] = mapped_column(String(200), default="")
    address: Mapped[str] = mapped_column(Text, default="")
    # IANA time zone for the app's daily client emails (P6-18). NULL = the company's time zone.
    time_zone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # No ON DELETE rule: checked at the end of each statement, so a whole chain can go in one DELETE.
    parent_party_id: Mapped[int | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class EngagementType:
    """How the person is engaged on an assignment. Recorded only in Phase 3: shown and exported,
    no behaviour depends on it yet."""
    W2 = "w2"        # employee
    C2C = "c2c"      # corp-to-corp via a sub-vendor (pay_to_party_id)
    TEN99 = "1099"   # independent contractor
    ALL = (W2, C2C, TEN99)


class Assignment(CompanyOwned, Base):
    """An employee placed with a party from start_date to end_date (None = ongoing). One person may
    have overlapping assignments. Time entries link to it (time_entries.assignment_id); its bill
    rates are dated rows in assignment_bill_rates; POs come later in Phase 3."""
    __tablename__ = "assignments"
    __table_args__ = (
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="ck_assignment_dates"),
        CheckConstraint("engagement_type IS NULL OR engagement_type IN ('w2', 'c2c', '1099')",
                        name="ck_assignment_engagement_type"),
        CheckConstraint("pay_to_party_id IS NULL OR engagement_type = 'c2c'", name="ck_assignment_pay_to_only_c2c"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # EngagementType. NULL = not set (assignments from before Phase 3 Step 2); required on new and
    # edited ones (services/clients.py).
    engagement_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # C2C only: the sub-vendor paid for the work.
    pay_to_party_id: Mapped[int | None] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), nullable=True, index=True)
    # Optional: the client's project, shown on the employee's profile.
    project_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class PartyContact(CompanyOwned, Base):
    """A person at a party (Phase 3 Step 3). Party data, not policy. "can approve" replaces the
    retired authorised_approvers policy field; the escalation contact is copied in on reminders
    once escalation_after_days pass without action. Never deleted: deactivated instead. A contact
    with no email (an approver named in the old policy field) stays inactive until one is added."""
    __tablename__ = "party_contacts"
    __table_args__ = (
        UniqueConstraint("party_id", "email", name="uq_party_contact_email"),
        CheckConstraint("email IS NOT NULL OR NOT active", name="ck_party_contact_active_has_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)  # lower case
    role: Mapped[str] = mapped_column(String(100), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    can_approve: Mapped[bool] = mapped_column(Boolean, default=False)
    is_escalation: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class MessageType:
    """Client-facing messages that have default recipients."""
    PO_REQUEST = "po_request"                  # PO request or amendment
    APPROVAL_REQUEST = "approval_request"      # approval request and its reminders
    INVOICE_SUBMISSION = "invoice_submission"
    PAYMENT_REMINDER = "payment_reminder"
    ALL = (PO_REQUEST, APPROVAL_REQUEST, INVOICE_SUBMISSION, PAYMENT_REMINDER)
    # Not a type with default recipients: the app's daily email that gathers two or more waiting
    # messages for one contact (P6-18, services/daily_messages.py).
    COMBINED = "combined"


class RecipientSlot:
    TO = "to"
    CC = "cc"
    ALL = (TO, CC)


class PartyRecipientDefault(CompanyOwned, Base):
    """One contact on the To or CC line of one message type for a party. BCC is not here: it is
    the company's internal list (company_internal_bcc), never a client contact."""
    __tablename__ = "party_recipient_defaults"
    __table_args__ = (
        UniqueConstraint("party_id", "message_type", "contact_id", name="uq_recipient_default"),
        CheckConstraint("message_type IN ('po_request', 'approval_request', 'invoice_submission', 'payment_reminder')",
                        name="ck_recipient_default_message_type"),
        CheckConstraint("slot IN ('to', 'cc')", name="ck_recipient_default_slot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    message_type: Mapped[str] = mapped_column(String(30))
    contact_id: Mapped[int] = mapped_column(ForeignKey("party_contacts.id", ondelete="RESTRICT"), index=True)
    slot: Mapped[str] = mapped_column(String(5))


class CompanyInternalBcc(CompanyOwned, Base):
    """A member of staff copied in BCC on every client-facing email. Staff only: an account of the
    company, never a client contact."""
    __tablename__ = "company_internal_bcc"
    __table_args__ = (UniqueConstraint("user_id", name="uq_internal_bcc_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class ClientEmailStatus:
    DRAFT = "draft"
    SENT = "sent"


class ClientEmail(CompanyOwned, Base):
    """A client-facing one-off email: a draft whose To/CC/BCC an admin can edit, then sent through
    the outbox. Addresses are JSON lists. related_kind/related_id point at what it is about (an
    invoice or PO, from later steps); empty for a free-standing email."""
    __tablename__ = "client_emails"
    __table_args__ = (
        CheckConstraint("message_type IN ('po_request', 'approval_request', 'invoice_submission', 'payment_reminder', "
                        "'combined')", name="ck_client_email_message_type"),
        CheckConstraint("status IN ('draft', 'sent')", name="ck_client_email_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    message_type: Mapped[str] = mapped_column(String(30))
    to_addresses: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    cc_addresses: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    bcc_addresses: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default=ClientEmailStatus.DRAFT, index=True)
    related_kind: Mapped[str] = mapped_column(String(30), default="")
    related_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the email_outbox row, once sent
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    sent_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClientEmailActionKind:
    """What the client did. Opens are never tracked."""
    LINK_CLICKED = "link_clicked"
    REPLY_RECORDED = "reply_recorded"
    EVIDENCE_UPLOADED = "evidence_uploaded"
    ALL = (LINK_CLICKED, REPLY_RECORDED, EVIDENCE_UPLOADED)


class ClientEmailAction(CompanyOwned, Base):
    """One action on a sent client email. The table comes in Step 3; approvals (Step 5) record rows."""
    __tablename__ = "client_email_actions"
    __table_args__ = (
        CheckConstraint("action IN ('link_clicked', 'reply_recorded', 'evidence_uploaded')",
                        name="ck_client_email_action"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_email_id: Mapped[int] = mapped_column(ForeignKey("client_emails.id", ondelete="RESTRICT"), index=True)
    action: Mapped[str] = mapped_column(String(30))
    note: Mapped[str] = mapped_column(Text, default="")
    actor_email: Mapped[str] = mapped_column(String(255), default="")  # who recorded it; empty for a link click
    promised_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # a reply's promised payment date
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PoStatus:
    OPEN = "open"
    CLOSED = "closed"  # nothing more is linked or amended; its usage still shows


class CapType:
    HOURS = "hours"
    AMOUNT = "amount"
    BOTH = "both"
    ALL = (HOURS, AMOUNT, BOTH)


class PurchaseOrder(CompanyOwned, Base):
    """A client's purchase order (Phase 3 Step 4). The number and bill-to party never change; the
    terms (cap, dates, net terms, rate) are in purchase_order_versions, one row per amendment.
    The cap is shared by every linked assignment and used up in date order (services/po_usage.py)."""
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("party_id", "number", name="uq_po_party_number"),
        CheckConstraint("status IN ('open', 'closed')", name="ck_po_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    number: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default=PoStatus.OPEN)
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class PurchaseOrderVersion(CompanyOwned, Base):
    """One version of a PO's terms: version 1 as issued, then one per amendment. The latest applies
    to the whole PO. Immutable: the database refuses UPDATE and DELETE (migration 0024). The start
    date never changes between versions. Caps: cap_minutes for hours, cap_cents for amount (labour
    only), both for "both". net_terms_days and rate_cents are as printed on the PO (None = not
    printed); a difference from the policy or the bill rate is flagged for a person to resolve."""
    __tablename__ = "purchase_order_versions"
    __table_args__ = (
        UniqueConstraint("purchase_order_id", "version", name="uq_po_version"),
        CheckConstraint("cap_type IN ('hours', 'amount', 'both')", name="ck_po_cap_type"),
        CheckConstraint("(cap_minutes IS NOT NULL) = (cap_type IN ('hours', 'both')) AND "
                        "(cap_cents IS NOT NULL) = (cap_type IN ('amount', 'both'))", name="ck_po_cap_values"),
        CheckConstraint("cap_minutes IS NULL OR cap_minutes >= 0", name="ck_po_cap_minutes"),
        CheckConstraint("cap_cents IS NULL OR cap_cents >= 0", name="ck_po_cap_cents"),
        CheckConstraint("end_date >= start_date", name="ck_po_dates"),
        CheckConstraint("version >= 1", name="ck_po_version_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="RESTRICT"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    cap_type: Mapped[str] = mapped_column(String(10))
    cap_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cap_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    net_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rate_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)  # reference only
    reason: Mapped[str] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PurchaseOrderDocument(CompanyOwned, Base):
    """The PDF of one PO version (the PO as issued, or an amendment). One per version; kept for good."""
    __tablename__ = "purchase_order_documents"
    __table_args__ = (UniqueConstraint("purchase_order_id", "version", name="uq_po_document_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="RESTRICT"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    file_key: Mapped[str] = mapped_column(String(500))
    filename: Mapped[str] = mapped_column(String(255), default="")
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PurchaseOrderAssignment(CompanyOwned, Base):
    """An assignment the PO covers (from its start to its end date). An assignment is on at most
    one PO on any day: POs of one assignment never overlap (services/purchase_orders.py)."""
    __tablename__ = "purchase_order_assignments"
    __table_args__ = (UniqueConstraint("purchase_order_id", "assignment_id", name="uq_po_assignment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="RESTRICT"), index=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="RESTRICT"), index=True)


class PoFlagKind:
    TERMS = "terms"  # the PO's net terms differ from the client's payment_terms_days
    RATE = "rate"    # the PO's rate differs from a linked assignment's bill rate


class PoFlagResolution(CompanyOwned, Base):
    """A person's decision on a PO mismatch, for exactly these two values: if either changes later,
    the flag opens again. Until resolved, the policy (or bill rate) applies and no invoice on the PO
    can reach Ready (Step 7). Audited."""
    __tablename__ = "po_flag_resolutions"
    __table_args__ = (CheckConstraint("kind IN ('terms', 'rate')", name="ck_po_flag_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    assignment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # rate flags: which assignment
    po_value: Mapped[int] = mapped_column(Integer)
    other_value: Mapped[int] = mapped_column(Integer)  # the policy's terms, or the bill rate
    note: Mapped[str] = mapped_column(Text)
    resolved_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ApprovalChannel:
    EMAIL = "email"
    SIGNED_TIMESHEET = "signed_timesheet"
    PORTAL = "portal"  # e.g. Beeline: nothing is emailed; an admin records what the portal shows
    ALL = (EMAIL, SIGNED_TIMESHEET, PORTAL)


class ApprovalStatus:
    REQUESTED = "requested"
    REMINDED = "reminded"
    RECEIVED = "received"    # the client answered; confirmed once the hours match and the approver may approve
    CONFIRMED = "confirmed"  # these hours count as client-confirmed for POs and invoices
    DISPUTED = "disputed"    # the client asked for changes, or the hours differ
    WITHDRAWN = "withdrawn"  # set aside (e.g. the timesheet is being fixed) so a new request can cover the dates
    OPEN = (REQUESTED, REMINDED, RECEIVED, DISPUTED)
    ALL = (REQUESTED, REMINDED, RECEIVED, CONFIRMED, DISPUTED, WITHDRAWN)


class ClientApproval(CompanyOwned, Base):
    """A client's approval of one assignment's hours over a date range (a Sunday→Saturday week by
    default; Phase 3 Step 5). The internal figures are what was internally approved when the request
    went out (per day in client_approval_days); the client figures are what the client approved.
    It can only be confirmed while both match the hours internally approved now. Ranges of one
    assignment never overlap, withdrawn records aside (services/client_approvals.py)."""
    __tablename__ = "client_approvals"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_client_approval_dates"),
        CheckConstraint("channel IN ('email', 'signed_timesheet', 'portal')", name="ck_client_approval_channel"),
        CheckConstraint("status IN ('requested', 'reminded', 'received', 'confirmed', 'disputed', 'withdrawn')",
                        name="ck_client_approval_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="RESTRICT"), index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    channel: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default=ApprovalStatus.REQUESTED, index=True)
    internal_regular_minutes: Mapped[int] = mapped_column(Integer, default=0)
    internal_overtime_minutes: Mapped[int] = mapped_column(Integer, default=0)
    client_regular_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    client_overtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Who approved: a contact of the party (manual entry), or as typed on the one-click page.
    approver_contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("party_contacts.id", ondelete="RESTRICT"), nullable=True)
    approver_name: Mapped[str] = mapped_column(String(200), default="")
    approver_email: Mapped[str] = mapped_column(String(255), default="")
    note: Mapped[str] = mapped_column(Text, default="")  # the client's change request, or the admin's note
    requested_by_email: Mapped[str] = mapped_column(String(255), default="")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    reminders_sent: Mapped[int] = mapped_column(Integer, default=0)
    first_reminder_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class ClientApprovalDay(CompanyOwned, Base):
    """The billable minutes of one day as internally approved when the request went out: what the
    client was shown."""
    __tablename__ = "client_approval_days"
    __table_args__ = (UniqueConstraint("client_approval_id", "work_date", name="uq_client_approval_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_approval_id: Mapped[int] = mapped_column(ForeignKey("client_approvals.id", ondelete="CASCADE"), index=True)
    work_date: Mapped[date] = mapped_column(Date)
    regular_minutes: Mapped[int] = mapped_column(Integer, default=0)
    overtime_minutes: Mapped[int] = mapped_column(Integer, default=0)


class ClientApprovalEvidence(CompanyOwned, Base):
    """A file backing an approval: a signed timesheet, a portal screenshot, the client's email."""
    __tablename__ = "client_approval_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_approval_id: Mapped[int] = mapped_column(ForeignKey("client_approvals.id", ondelete="RESTRICT"), index=True)
    file_key: Mapped[str] = mapped_column(String(500))
    filename: Mapped[str] = mapped_column(String(255), default="")
    mime_type: Mapped[str] = mapped_column(String(100))
    uploaded_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ApprovalLink(CompanyOwned, Base):
    """A one-click approval link (5b): single use, expiring, for one approval. Only the token's
    SHA-256 is stored. A newer link (each reminder sends one) cancels the older ones."""
    __tablename__ = "approval_links"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_approval_link_token"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_approval_id: Mapped[int] = mapped_column(ForeignKey("client_approvals.id", ondelete="RESTRICT"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64))
    client_email_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the email that carried it
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class InvoiceStatus:
    DRAFT = "draft"          # built; lines can be rebuilt; a rejected invoice comes back here
    READY = "ready"          # every check passed
    SUBMITTED = "submitted"  # number, date and PDF fixed
    ACCEPTED = "accepted"
    PAID = "paid"            # confirmed payments cover the total (Step 8)
    VOID = "void"            # discarded draft: its lines are free again; a number it had is never reused
    OPEN = (DRAFT, READY)    # lines can still change
    BILLED = (READY, SUBMITTED, ACCEPTED, PAID)
    SENT = (SUBMITTED, ACCEPTED, PAID)  # with the client: payments can be applied (unless paid)


class InvoiceLineKind:
    REGULAR = "regular"
    OVERTIME = "overtime"
    HOLIDAY = "holiday"
    TIME_OFF = "time_off"
    EXPENSE = "expense"


class Invoice(CompanyOwned, Base):
    """One invoice (Phase 3 Step 7): a bill-to party's confirmed hours and billable expenses for one
    billing period, on one PO or (no PO) the party's own. A supplementary invoice bills hours of the
    same group released after the original was built. Totals count billed lines only; held lines
    (above a PO cap) are shown, never billed. Overdue and Expired are computed, never stored.
    The bill-to and seller details, PO number and terms are copied in at submission and stay."""
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("company_id", "number", name="uq_invoice_number"),
        CheckConstraint("period_end >= period_start", name="ck_invoice_period"),
        CheckConstraint("status IN ('draft', 'ready', 'submitted', 'accepted', 'paid', 'void')", name="ck_invoice_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    purchase_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_orders.id", ondelete="RESTRICT"), nullable=True, index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default=InvoiceStatus.DRAFT, index=True)
    # Set at the first submission. With resubmission_numbering "new", a rejection voids it (kept in
    # the submission history) and the next submission allocates a new one.
    number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # None while "from receipt" terms wait
    received_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # the client received it (Step 8)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # window missed (Step 9)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    total_cents: Mapped[int] = mapped_column(Integer, default=0)
    supplements_invoice_id: Mapped[int | None] = mapped_column(
        ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True, index=True)
    partial: Mapped[bool] = mapped_column(Boolean, default=False)  # built before every day was confirmed
    partial_reason: Mapped[str] = mapped_column(Text, default="")
    prepared_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # who built it last
    prepared_by_email: Mapped[str] = mapped_column(String(255), default="")
    # Copied in at submission (never typed): who bills whom, the PO and its terms.
    seller_name: Mapped[str] = mapped_column(String(200), default="")
    seller_address: Mapped[str] = mapped_column(Text, default="")
    buyer_name: Mapped[str] = mapped_column(String(200), default="")
    buyer_address: Mapped[str] = mapped_column(Text, default="")
    po_number: Mapped[str] = mapped_column(String(100), default="")
    terms_text: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    lines: Mapped[list["InvoiceLine"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLine.position")


class InvoiceLine(CompanyOwned, Base):
    """Hours of one kind for one consultant at one rate, or one billable expense (cost + markup).
    Held lines are hours above the PO cap: shown on the invoice record, not billed or counted."""
    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(20))
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="RESTRICT"), index=True)
    description: Mapped[str] = mapped_column(String(300), default="")
    minutes: Mapped[int] = mapped_column(Integer, default=0)
    rate_cents: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)  # per hour; None = no bill rate
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)
    held: Mapped[bool] = mapped_column(Boolean, default=False)
    receipt_id: Mapped[int | None] = mapped_column(ForeignKey("receipts.id", ondelete="RESTRICT"), nullable=True, index=True)
    cost_cents: Mapped[int] = mapped_column(Integer, default=0)     # expenses: the client's part
    markup_pct: Mapped[str] = mapped_column(String(12), default="")

    invoice: Mapped[Invoice] = relationship(back_populates="lines")
    days: Mapped[list["InvoiceLineDay"]] = relationship(cascade="all, delete-orphan")


class InvoiceLineDay(CompanyOwned, Base):
    """The minutes an hours line bills per day: what makes an hour billable only once (later
    invoices skip it) and lets a supplementary invoice bill only what was released since."""
    __tablename__ = "invoice_line_days"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_line_id: Mapped[int] = mapped_column(ForeignKey("invoice_lines.id", ondelete="CASCADE"), index=True)
    assignment_id: Mapped[int] = mapped_column(Integer, index=True)
    work_date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(20))
    minutes: Mapped[int] = mapped_column(Integer)


class InvoiceSubmission(CompanyOwned, Base):
    """One submission of an invoice to the client: the number and dates it carried, how it went,
    the exact PDF sent (7b), and the client's answer. Never deleted: the invoice's history."""
    __tablename__ = "invoice_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), index=True)
    attempt: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(String(60))
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_cents: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(10))  # email | portal
    reference: Mapped[str] = mapped_column(String(200), default="")
    submitted_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    submitted_by_email: Mapped[str] = mapped_column(String(255), default="")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    pdf_key: Mapped[str] = mapped_column(String(500), default="")
    pdf_sha256: Mapped[str] = mapped_column(String(64), default="")
    bank_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # "Confirm" ticked after a bank change
    outcome: Mapped[str] = mapped_column(String(10), default="")  # "" (waiting) | accepted | rejected
    reason: Mapped[str] = mapped_column(Text, default="")
    number_voided: Mapped[bool] = mapped_column(Boolean, default=False)
    decided_by_email: Mapped[str] = mapped_column(String(255), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InvoiceNumberCounter(CompanyOwned, Base):
    """The last sequence number used in a year. Locked while a number is allocated, so numbers are
    unique and never reused, also under concurrent submissions."""
    __tablename__ = "invoice_number_counters"
    __table_args__ = (UniqueConstraint("company_id", "year", name="uq_invoice_counter_year"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    last_seq: Mapped[int] = mapped_column(Integer, default=0)


class InvoiceEvent(CompanyOwned, Base):
    """The invoice record's timeline: what happened, who did it, when. Financial actions are also
    in the audit trail."""
    __tablename__ = "invoice_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PaymentStatus:
    AWAITING_CHECK = "awaiting_check"  # second-person check on: counts nowhere until someone else confirms
    CONFIRMED = "confirmed"
    VOID = "void"                      # voided with a reason (or declined at the check): counts nowhere


class PaymentMethod:
    ALL = ("ach", "wire", "check", "card", "other")


class AllocationStatus:
    PENDING = "pending"  # waits for the second person's check: counts nowhere yet
    ACTIVE = "active"
    REMOVED = "removed"  # kept in the history


class Payment(CompanyOwned, Base):
    """Money received from a bill-to party (Phase 3 Step 8), allocated to its invoices; what isn't
    allocated stays visible as unapplied. Never edited: a mistake is voided with a reason and
    recorded again, the new payment linked to the one it replaces. With the second-person check on,
    a new payment (and a void request) waits for a different admin or owner to confirm it."""
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="ck_payment_amount_positive"),
        CheckConstraint("status IN ('awaiting_check', 'confirmed', 'void')", name="ck_payment_status"),
        CheckConstraint("method IN ('ach', 'wire', 'check', 'card', 'other')", name="ck_payment_method"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    received_on: Mapped[date] = mapped_column(Date)
    amount_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    method: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), index=True)
    replaces_payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT"), nullable=True, index=True)
    recorded_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recorded_by_email: Mapped[str] = mapped_column(String(255), default="")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    confirmed_by_email: Mapped[str] = mapped_column(String(255), default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    void_reason: Mapped[str] = mapped_column(Text, default="")
    # A void asked for with the second-person check on: the payment still counts until confirmed.
    void_requested_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    void_requested_by_email: Mapped[str] = mapped_column(String(255), default="")
    void_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by_email: Mapped[str] = mapped_column(String(255), default="")
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    allocations: Mapped[list["PaymentAllocation"]] = relationship(
        back_populates="payment", order_by="PaymentAllocation.id")


class PaymentAllocation(CompanyOwned, Base):
    """Part of a payment settling one invoice. It counts toward the invoice only while active and
    its payment is confirmed. Removing one keeps the row (removed, with who, when and why)."""
    __tablename__ = "payment_allocations"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="ck_allocation_amount_positive"),
        CheckConstraint("status IN ('pending', 'active', 'removed')", name="ck_allocation_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    confirmed_by_email: Mapped[str] = mapped_column(String(255), default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removal_reason: Mapped[str] = mapped_column(Text, default="")
    # A removal asked for with the second-person check on: the allocation still counts until confirmed.
    removal_requested_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    removal_requested_by_email: Mapped[str] = mapped_column(String(255), default="")
    removal_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_by_email: Mapped[str] = mapped_column(String(255), default="")
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    payment: Mapped[Payment] = relationship(back_populates="allocations")


class AssignmentBillRate(CompanyOwned, Base):
    """What the client is billed per hour on an assignment, from a date (cents per hour). The rate
    on a day is the row with the latest effective_from on or before it; a correction is a new row
    on the same date (the later row wins). Immutable: the database refuses UPDATE and DELETE
    (migration 0022). Bill rates never touch pay (D-18); employees never see them."""
    __tablename__ = "assignment_bill_rates"
    __table_args__ = (CheckConstraint("rate_cents > 0", name="ck_bill_rate_positive"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="RESTRICT"), index=True)
    rate_cents: Mapped[int] = mapped_column(Integer)
    effective_from: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PolicyScope:
    COMPANY = "company"
    PARTY = "party"
    ASSIGNMENT = "assignment"
    ALL = (COMPANY, PARTY, ASSIGNMENT)  # also the resolution order: the most specific wins


class PolicyVersion(CompanyOwned, Base):
    """One dated version of a scope's billing rules (app/policy). Immutable: the database refuses
    UPDATE and DELETE (migration 0019); a newer version replaces it instead. `values` is sparse:
    only the fields set at this scope (app/policy/fields.py); the rest is inherited. The author is
    copied in as plain values, so versions outlive accounts."""
    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("company_id", "scope_key", "version", name="uq_policy_scope_version"),
        CheckConstraint(
            "(scope = 'company' AND party_id IS NULL AND assignment_id IS NULL) OR "
            "(scope = 'party' AND party_id IS NOT NULL AND assignment_id IS NULL) OR "
            "(scope = 'assignment' AND assignment_id IS NOT NULL AND party_id IS NULL)",
            name="ck_policy_scope_shape"),
        CheckConstraint("version >= 1", name="ck_policy_version_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope: Mapped[str] = mapped_column(String(20))
    scope_key: Mapped[str] = mapped_column(String(40))  # "company", "party:12", "assignment:7"
    party_id: Mapped[int | None] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), nullable=True, index=True)
    assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("assignments.id", ondelete="RESTRICT"), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer)
    values: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    effective_from: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# ---------------------------------------------------------------- Phase 6: agent proposals and contact limits
class ProposalStatus:
    PROPOSED = "proposed"  # waiting for a person
    ACCEPTED = "accepted"  # accepted as written (by a person, or by an "act" rule)
    EDITED = "edited"      # accepted after a person changed the draft
    REJECTED = "rejected"  # a person said no, with a reason
    EXPIRED = "expired"    # nobody answered in time
    FAILED = "failed"      # accepted, but carrying it out failed (e.g. the email was given up)
    CLOSED = "closed"      # no longer true (decision_reason says why: "resolved"); never blocks a new one
    ALL = (PROPOSED, ACCEPTED, EDITED, REJECTED, EXPIRED, FAILED, CLOSED)
    DECIDED = (ACCEPTED, EDITED, REJECTED, EXPIRED, FAILED, CLOSED)
    RESOLVED = "resolved"  # the only reason a proposal is closed (Step 7)


class ProposalAction:
    """What a proposal asks for. Each has its own carry-out code (services/proposals.py)."""
    INTERNAL_FLAG = "internal_flag"    # a note for the company's admins
    CLIENT_EMAIL = "client_email"      # an email to client contacts, through client_emails and the outbox
    STAFF_REMINDER = "staff_reminder"  # a reminder to the company's own staff (on the act list; built later)
    ALL = (INTERNAL_FLAG, CLIENT_EMAIL, STAFF_REMINDER)
    # The only actions that may be set to "act" (D-24 decision 1; owner, 2026-11-10): internal flags
    # and reminders to the company's own staff. Never anything to a client contact, never money.
    ACT_ALLOWED = (INTERNAL_FLAG, STAFF_REMINDER)


PROPOSAL_DEDUPE_WHERE = "status <> 'closed'"
# Why a proposal's text is the app's fixed sentence, not an AI draft ("" = the AI wrote it; migration 0038).
# demo_standard_wording (migration 0039): the Deadline guard in the public demo, which shows standard
# wording only until the Ollama run meets its targets (owner 2026-11-19). Never counted against a model.
STANDARD_WORDING = ("checks_failed_twice", "ai_limit_reached", "time_limit_reached", "no_ai_provider",
                    "demo_standard_wording")


class AgentProposal(CompanyOwned, Base):
    """What an agent suggests (Phase 6 Step 4, P6-01b): the one thing an agent run saves. A person
    accepts, edits or rejects it; accepting runs the app's existing code. The draft's text holds
    placeholders ({{name}}); `facts` says where each value comes from (tool, input, field), so code
    fills them in and fetches them again when it is accepted. Never deleted."""
    __tablename__ = "agent_proposals"
    __table_args__ = (
        # The same agent can't propose the same action, about the same record, to the same people,
        # twice on one day (company time zone); the Deadline guard's flags, twice at one step
        # (services/proposals._dedupe_key). A flag closed as resolved doesn't count: if its condition
        # becomes true again, it may be raised again (migration 0037). Rejected still blocks it.
        Index("ux_agent_proposal_dedupe_open", "company_id", "dedupe_key", unique=True,
              postgresql_where=text(PROPOSAL_DEDUPE_WHERE), sqlite_where=text(PROPOSAL_DEDUPE_WHERE)),
        CheckConstraint("status IN ('proposed', 'accepted', 'edited', 'rejected', 'expired', 'failed', 'closed')",
                        name="ck_agent_proposal_status"),
        CheckConstraint("status <> 'closed' OR decision_reason = 'resolved'", name="ck_agent_proposal_closed_reason"),
        CheckConstraint("standard_wording IN ('', " + ", ".join(f"'{r}'" for r in STANDARD_WORDING) + ")",
                        name="ck_agent_proposal_standard_wording"),
        CheckConstraint("action IN ('internal_flag', 'client_email', 'staff_reminder')", name="ck_agent_proposal_action"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    agent: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(30))
    message_type: Mapped[str] = mapped_column(String(30), default="", server_default="")  # client_email only
    target_kind: Mapped[str] = mapped_column(String(40))  # what it is about, e.g. "invoice"
    target_id: Mapped[int] = mapped_column(Integer)
    party_id: Mapped[int | None] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), nullable=True, index=True)
    recipient_contact_ids: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    subject: Mapped[str] = mapped_column(String(300), default="", server_default="")  # as the AI wrote it
    body: Mapped[str] = mapped_column(Text, default="", server_default="")           # as the AI wrote it
    facts: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=dict)
    evidence: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    on_behalf_of_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # a delegated run's person
    dedupe_key: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default=ProposalStatus.PROPOSED, index=True)
    proposed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)  # None = never
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decided_by_email: Mapped[str] = mapped_column(String(255), default="", server_default="")
    decision_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    # A person's edit: the text they accepted (placeholders still filled by code). Empty = not edited.
    edited_subject: Mapped[str] = mapped_column(String(300), default="", server_default="")
    edited_body: Mapped[str] = mapped_column(Text, default="", server_default="")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # carried out
    client_email_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
    # The run had read text a person typed (P6-12): shown to the reviewer; such a run never "acts".
    read_untrusted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    standard_wording: Mapped[str] = mapped_column(String(30), default="", server_default="")


class MessageSource:
    PERSON = "person"        # a person pressed Send: counted, never held back
    AUTOMATIC = "automatic"  # the app's own rules (Phase 3 reminders): waits for the daily send, held at the limit
    AGENT = "agent"          # an accepted agent proposal: held back at the limit
    ALL = (PERSON, AUTOMATIC, AGENT)


class ContactMessage(CompanyOwned, Base):
    """One email sent through Hourwisely to one client contact (To or CC), for the per-contact limits
    (services/contact_limits.py). Counted by contact id, never by address text. Only chasing
    emails count; transactional ones are kept for the record."""
    __tablename__ = "contact_messages"
    __table_args__ = (
        CheckConstraint("category IN ('chasing', 'transactional')", name="ck_contact_message_category"),
        CheckConstraint("source IN ('person', 'automatic', 'agent')", name="ck_contact_message_source"),
        Index("ix_contact_messages_contact_sent", "contact_id", "sent_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("party_contacts.id", ondelete="RESTRICT"))
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    client_email_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(20))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class WaitingStatus:
    WAITING = "waiting"      # goes out at the next daily send (or later, if a contact is at the limit)
    SENT = "sent"
    DROPPED = "dropped"      # no longer needed (approved meanwhile, paid, contact gone, too old): reason says
    CANCELLED = "cancelled"  # an admin cancelled it
    ALL = (WAITING, SENT, DROPPED, CANCELLED)


class WaitingMessage(CompanyOwned, Base):
    """A client email the app sends by itself, waiting for the daily send (P6-18,
    services/daily_messages.py): an approval reminder (Phase 3) or an accepted agent proposal.
    At the company's send time, in the client's time zone, every contact gets ONE email with all of
    their waiting items. An approval reminder's text and its one-click link are made at sending, so
    the hours are current and one link serves every contact; an agent's text is the accepted one.
    At most one waiting item per dedupe_key ("approval:12"): a reminder that comes due while one
    waits is the same item."""
    __tablename__ = "waiting_messages"
    __table_args__ = (
        CheckConstraint("status IN ('waiting', 'sent', 'dropped', 'cancelled')", name="ck_waiting_message_status"),
        CheckConstraint("source IN ('automatic', 'agent')", name="ck_waiting_message_source"),
        Index("uq_waiting_message_dedupe", "company_id", "dedupe_key", unique=True,
              postgresql_where=text("status = 'waiting' AND dedupe_key <> ''"),
              sqlite_where=text("status = 'waiting' AND dedupe_key <> ''")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="RESTRICT"), index=True)
    source: Mapped[str] = mapped_column(String(20))  # MessageSource.AUTOMATIC or AGENT
    message_type: Mapped[str] = mapped_column(String(30))
    related_kind: Mapped[str] = mapped_column(String(40), default="", server_default="")
    related_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(80), default="", server_default="")
    # An agent's accepted email: its contacts and text. Empty for an approval reminder (made at sending).
    to_contact_ids: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    subject: Mapped[str] = mapped_column(String(300), default="", server_default="")
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default=WaitingStatus.WAITING, index=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")  # why it waits, or why it ended
    # The last client-zone day the daily send looked at it (claimed: never twice a day, never by two
    # workers), and the earliest day it can go when a contact is at the limit.
    tried_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    held_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # admins told once
    client_email_ids: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # sent/dropped/cancelled
    closed_by_email: Mapped[str] = mapped_column(String(255), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# ---------------------------------------------------------------- Phase 6 Step 5: the agent runner
class PlatformSetting(Base):
    """One row (id 1) of platform-wide switches, set from scripts/platform_admin.py and read by the
    runner on every check, so a change takes effect without a restart. Not company data."""
    __tablename__ = "platform_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agents_off: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # the off switch
    runner_paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # demo reset
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    updated_by: Mapped[str] = mapped_column(String(255), default="", server_default="")


class JobStatus:
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"  # stopped, or over the AI limit: logged as a run, never retried
    ALL = (QUEUED, RUNNING, DONE, FAILED, SKIPPED)


class AgentJob(CompanyOwned, Base):
    """Work waiting for the runner: one agent, one company, one trigger key ("daily:2026-11-11",
    "invoice_built:42"). The key exists once per company and agent, so a job is never queued twice."""
    __tablename__ = "agent_jobs"
    __table_args__ = (
        UniqueConstraint("company_id", "agent", "key", name="uq_agent_job_key"),
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed', 'skipped')", name="ck_agent_job_status"),
        Index("ix_agent_jobs_due", "status", "run_after"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent: Mapped[str] = mapped_column(String(40))
    trigger: Mapped[str] = mapped_column(String(20))  # daily | event | manual
    key: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=dict)
    status: Mapped[str] = mapped_column(String(20), default=JobStatus.QUEUED)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="", server_default="")
    note: Mapped[str] = mapped_column(String(200), default="", server_default="")  # e.g. "made by the demo reset"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RunStatus:
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"            # the error says why: "timed out", "provider quota reached", ...
    STOPPED = "stopped"          # an emergency stop
    OVER_BUDGET = "over_budget"  # the company's monthly AI limit
    ALL = (RUNNING, DONE, FAILED, STOPPED, OVER_BUDGET)


class AgentRun(CompanyOwned, Base):
    """The run log (P6-14): one summary row per agent run, kept. Its tool calls are in agent_run_steps."""
    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'done', 'failed', 'stopped', 'over_budget')",
                        name="ck_agent_run_status"),
        Index("ix_agent_runs_company_started", "company_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    agent: Mapped[str] = mapped_column(String(40))
    agent_version: Mapped[str] = mapped_column(String(20), default="", server_default="")
    trigger: Mapped[str] = mapped_column(String(20), default="", server_default="")
    on_behalf_of_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provider: Mapped[str] = mapped_column(String(40), default="", server_default="")  # who handled the data (P6-13)
    model: Mapped[str] = mapped_column(String(120), default="", server_default="")
    prompt_version: Mapped[str] = mapped_column(String(40), default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.RUNNING)
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    model_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_micros: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # millionths of a US dollar
    tool_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    proposal_ids: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    read_untrusted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class AgentRunStep(CompanyOwned, Base):
    """One tool call of a run: the full trace (P6-14). Deleted after AGENT_TRACE_DAYS (default 90)."""
    __tablename__ = "agent_run_steps"
    __table_args__ = (
        CheckConstraint("outcome IN ('ok', 'refused', 'error')", name="ck_agent_run_step_outcome"),
        Index("ix_agent_run_steps_company_created", "company_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    step: Mapped[int] = mapped_column(Integer)
    tool: Mapped[str] = mapped_column(String(60))
    input: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=dict)
    outcome: Mapped[str] = mapped_column(String(20))
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
