"""Typed models for every boundary: LLM output, agent state payloads, and the HTTP API.

Money crosses the API as integer cents. The LLM-facing schemas use dollars because
models read and write receipts in dollars; conversion happens once, in the pipeline.
"""
import re
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, model_validator


class Category(str, Enum):
    GROCERIES = "Groceries"
    DINING = "Dining & Food"
    GAS = "Gas & Fuel"
    TRANSPORTATION = "Transportation"
    HOUSEHOLD = "Household"
    PERSONAL_CARE = "Personal Care"
    HEALTH = "Health & Pharmacy"
    SHOPPING = "Shopping"
    ENTERTAINMENT = "Entertainment"
    UTILITIES = "Utilities & Bills"
    # Business travel (Phase 3 Step 6), so clients' billable_expense_categories can name them.
    AIRFARE = "Airfare"
    LODGING = "Lodging"
    MEALS = "Meals"  # a business meal: chosen by the employee; the AI files restaurants under Dining & Food
    OTHER = "Other"


# ---------------------------------------------------------------- LLM output schemas
class ExtractedItem(BaseModel):
    description: str = Field(description="Item name exactly as printed, expanded if abbreviated")
    amount: float = Field(description="Line price in dollars for this item (quantity already applied)")
    # Plain string (not the enum) so one odd label never fails the whole extraction; mapped leniently.
    category: str | None = Field(default=None, description="Spending category of this item")


class ExtractedReceipt(BaseModel):
    """What the vision model must return. Unknown values must be null, never guessed."""
    merchant: str | None = Field(default=None, description="Store or business name")
    date: str | None = Field(default=None, description="Purchase date as YYYY-MM-DD, null if unreadable")
    subtotal: float | None = Field(default=None, description="Subtotal before tax in dollars")
    tax: float | None = Field(default=None, description="Total tax in dollars")
    tip: float | None = Field(default=None, description="Tip/gratuity in dollars")
    total: float | None = Field(default=None, description="Final amount paid in dollars")
    items: list[ExtractedItem] = Field(default_factory=list, description="Purchased line items")


class ItemCategory(BaseModel):
    index: int = Field(description="0-based index of the item in the input list")
    category: Category


class CategorizedItems(BaseModel):
    items: list[ItemCategory]


# ---------------------------------------------------------------- review draft / payload
class DraftLineItem(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    amount_cents: int = Field(ge=0)
    category: Category = Category.OTHER


class ReceiptDraft(BaseModel):
    """AI result shown to the user for review. Also the shape the user sends back."""
    merchant: str = Field(default="", max_length=255)
    receipt_date: date | None = None
    subtotal_cents: int = Field(default=0, ge=0)
    tax_cents: int = Field(default=0, ge=0)
    tip_cents: int = Field(default=0, ge=0)
    total_cents: int = Field(default=0, ge=0)
    line_items: list[DraftLineItem] = Field(default_factory=list)


class ReceiptConfirm(ReceiptDraft):
    """User-approved data. Stricter than a draft: a date, a total and at least one item.
    bill_assignment_id: set = billable to that assignment's client; None = reimbursable only."""
    receipt_date: date
    total_cents: int = Field(gt=0)
    line_items: list[DraftLineItem] = Field(min_length=1)
    bill_assignment_id: int | None = None


# ---------------------------------------------------------------- auth / users
class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)  # lookup only; format was validated at creation
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    must_change_password: bool


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


# Account-management payloads forbid unknown fields: a smuggled "role" (or anything else) is a 422,
# never silently ignored. The role of a new account comes from the route (/users or /admins).
class AccountCreate(BaseModel):
    """First and last name are stored together as `full_name`. The employee ID is saved to the
    profile and is required for users (see services/users.create_account)."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: EmailStr
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    employee_code: str = Field(default="", max_length=50)


class AccountUpdate(BaseModel):
    """Edit name and/or email. Omitted fields stay as they are."""
    model_config = ConfigDict(extra="forbid")
    email: EmailStr | None = None
    full_name: str | None = Field(default=None, max_length=255)


class ActiveUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_active: bool


class DeleteAccountRequest(BaseModel):
    """Typed confirmation: must equal the account's email (case-insensitive)."""
    model_config = ConfigDict(extra="forbid")
    confirm_email: str = Field(min_length=3, max_length=255)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    must_change_password: bool
    temp_password_expires_at: datetime | None = None
    created_at: datetime


class CompanyBrief(BaseModel):
    """The signed-in user's company, as the app needs it: its branding and which features it has.
    Built by services/company_settings.brief (has_logo isn't a column)."""
    name: str
    display_name: str
    website_inquiries_enabled: bool
    has_logo: bool
    primary_color: str  # "#rrggbb", or "" for the product's own colour
    email_sender_name: str
    time_zone: str  # IANA name, e.g. "America/Chicago"
    assignment_cutoff_date: date  # from this date, work entries need a client assignment


class CompanySettingsIn(BaseModel):
    """What the owner sets on the Company page (the logo has its own upload route)."""
    display_name: str = Field(min_length=1, max_length=200)
    primary_color: str = Field(default="", max_length=7)
    email_sender_name: str = Field(default="", max_length=100)
    time_zone: str | None = Field(default=None, max_length=64)  # None = keep the current one
    assignment_cutoff_date: date | None = None  # None = keep the current one


class MeOut(UserOut):
    company: CompanyBrief


class AccountListItem(BaseModel):
    """A row of the admin list. The owner's account status (active, temporary password,
    created) is shown only to the owner: for everyone else those fields are null."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool | None
    must_change_password: bool | None
    temp_password_expires_at: datetime | None = None
    created_at: datetime | None


class AccountWithPassword(BaseModel):
    """Returned ONCE when an account is created or its temporary password is reset. The password
    is system-generated, never stored in readable form, and can't be fetched again. For an admin it
    is emailed to them instead: temporary_password is then None and emailed_to says where it went."""
    user: UserOut
    temporary_password: str | None = None
    emailed_to: str | None = None
    expires_at: datetime


class AuditEntryOut(BaseModel):
    id: int
    created_at: datetime
    actor_id: int | None
    actor_email: str
    action: str
    target_id: int | None
    target_email: str
    target_role: str
    changes: dict
    on_behalf_of_email: str = ""  # agent work (P6-01a): the person a delegated run acted for
    run_id: str = ""              # agent work: the run that made the change


class NewAdminAlert(BaseModel):
    audit_id: int
    created_at: datetime
    admin_id: int | None
    admin_email: str
    created_by_email: str


# ---------------------------------------------------------------- receipts
class LineItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    description: str
    amount_cents: int
    category: str
    allocated_cents: int


class ReceiptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    status: str
    original_filename: str
    merchant: str
    receipt_date: date | None
    week_start: date | None
    subtotal_cents: int
    tax_cents: int
    tip_cents: int
    total_cents: int
    currency: str
    error: str
    warnings: list[str] = Field(default_factory=list)
    draft: ReceiptDraft | None = None
    line_items: list[LineItemOut] = Field(default_factory=list)
    submitted_at: datetime | None = None  # set = sent to the admin and locked
    expense_kind: str = "reimbursable"     # "reimbursable" | "billable"
    bill_assignment_id: int | None = None  # billable: the assignment whose client is billed
    created_at: datetime


class ExpenseBillingOption(BaseModel):
    """An assignment an expense can be billed to, active on the receipt's date, with what its
    client's policy pays for: the review screen pre-fills the tag from it."""
    assignment_id: int
    client_name: str
    project_name: str
    expenses_billable: str          # "yes" | "no" | "some"
    billable_categories: list[str]  # used when "some"


class ExpenseTagIn(BaseModel):
    """An admin's change of a submitted receipt's tag. None = reimbursable only."""
    bill_assignment_id: int | None
    reason: str = Field(min_length=3, max_length=500)


class ReceiptBillingOut(BaseModel):
    """A receipt's billing as an admin sees it: the client's part, the markup, and the choices."""
    expense_kind: str
    bill_assignment_id: int | None
    client_name: str             # "" when reimbursable
    cost_cents: int              # the billable part (policy categories), tax and tip shared in
    markup_pct: str
    markup_cents: int
    billed_cents: int            # cost + markup
    currency: str
    options: list[ExpenseBillingOption]


class BillableExpenseOut(BaseModel):
    """A submitted billable expense not invoiced yet, in its client's billing period."""
    receipt_id: int
    user_id: int
    user_name: str
    merchant: str
    receipt_date: date
    assignment_id: int
    party_id: int
    client_name: str
    period_start: date
    period_end: date
    cost_cents: int
    markup_pct: str
    markup_cents: int
    billed_cents: int
    currency: str


class SubmitWeekRequest(BaseModel):
    week_start: date


class SubmitWeekResult(BaseModel):
    week_start: date
    submitted_count: int  # receipts newly submitted by this call (0 if nothing was left to submit)


# ---------------------------------------------------------------- reports
class CategoryTotal(BaseModel):
    category: str
    amount_cents: int


class DayTotal(BaseModel):
    day: date
    amount_cents: int


class WeekTotal(BaseModel):
    week_start: date
    total_cents: int


class WeeklyReport(BaseModel):
    week_start: date
    week_end: date
    total_cents: int
    receipt_count: int
    previous_week_total_cents: int
    pending_review_count: int          # uploaded but not yet confirmed (not included in totals)
    unsubmitted_count: int             # confirmed receipts in this week not yet sent to the admin
    by_category: list[CategoryTotal]
    by_day: list[DayTotal]             # always 7 entries, Sunday..Saturday
    trend: list[WeekTotal]             # last 8 weeks ending with this one, oldest first, zero-filled


class WeekSummary(BaseModel):
    week_start: date
    week_end: date
    total_cents: int
    receipt_count: int


# ---------------------------------------------------------------- timesheets (time = integer minutes)
EntryTypeName = Literal["work", "holiday", "time_off"]  # models.EntryType


MAX_ENTRIES_PER_WEEK = 70  # 7 days × up to 10 lines


class TimeEntryIn(BaseModel):
    work_date: date
    assignment_id: int | None = None  # the client worked for
    internal: bool = False            # true = internal work; no assignment and not internal = not assigned yet
    minutes: int = Field(ge=0, le=24 * 60)
    entry_type: EntryTypeName = "work"
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _internal_has_no_client(self) -> "TimeEntryIn":
        if self.internal and self.assignment_id is not None:
            raise ValueError("A line is either for a client or internal, not both")
        return self


class TimesheetWeekIn(BaseModel):
    """A whole Sunday→Saturday week, saved at once: every entry of the week, several a day allowed
    (one per assignment and type). Entries left out are cleared; an entry sent with 0 minutes is
    kept, so the day counts as logged (submitted and locked like any other). Saving the same body
    twice gives the same result."""
    week_start: date
    entries: list[TimeEntryIn] = Field(default_factory=list, max_length=MAX_ENTRIES_PER_WEEK)


class TimeEntryOut(BaseModel):
    """One line of a day: the client (assignment), the type and the hours. Never shows rates."""
    id: int
    work_date: date
    assignment_id: int | None          # None = internal work (internal true), or not assigned yet
    internal: bool
    client_name: str                   # the assignment's client; "" when there is none
    entry_type: EntryTypeName
    minutes: int
    note: str
    billable_override: bool | None     # None = as policy says


class TimesheetDay(BaseModel):
    """A day's totals (what pay and the week's overtime split use) and its entries."""
    work_date: date
    minutes: int                       # all the day's entries together
    entry_type: EntryTypeName          # the day's main type: the one with the most minutes (work on a tie)
    regular_minutes: int
    overtime_minutes: int
    submission_id: int | None          # set = part of a submission waiting for / given approval
    locked: bool                       # true for submitted days; they can't be edited
    logged: bool                       # the user entered this day, even as 0 hours (false = left blank)
    entries: list[TimeEntryOut]


class MyAssignmentOut(BaseModel):
    """An employee's own assignment, as the timesheet editor offers it: client and dates only."""
    id: int
    client_name: str
    start_date: date
    end_date: date | None


class UnassignedEntryOut(BaseModel):
    """A work entry since the company's cutoff date with no client, on a day the person had an
    assignment: an admin picks which assignment it was (`choices` = those active that day)."""
    id: int
    user_id: int
    user_name: str
    user_email: str
    work_date: date
    minutes: int
    note: str
    submitted: bool
    choices: list[MyAssignmentOut]


class TimeEntryEdit(BaseModel):
    """An admin's correction of one entry. Only the fields sent change: assignment_id (None =
    internal, stored as such) and billable_override (None = back to policy). Billing only: pay
    never changes."""
    assignment_id: int | None = None
    billable_override: bool | None = None

    @model_validator(mode="after")
    def _something(self) -> "TimeEntryEdit":
        if not self.model_fields_set & {"assignment_id", "billable_override"}:
            raise ValueError("Send assignment_id or billable_override")
        return self


class TimeEntryAdminOut(TimeEntryOut):
    user_id: int
    submission_id: int | None


class PayRates(BaseModel):
    """Pay rates in cents per hour. null = not set (pay is then not calculated)."""
    hourly_rate_cents: int | None = Field(default=None, ge=0, le=1_000_000)
    overtime_rate_cents: int | None = Field(default=None, ge=0, le=1_000_000)


class RateRequestIn(BaseModel):
    """A user's request for new pay rates. Both are required; the admin must approve them."""
    hourly_rate_cents: int = Field(ge=1, le=1_000_000)
    overtime_rate_cents: int = Field(ge=1, le=1_000_000)


class RateStatus(BaseModel):
    """The user's approved rates (used for pay) and any request waiting for the admin."""
    approved: PayRates
    requested: PayRates | None
    requested_at: datetime | None
    admin_comment: str  # why the last request was rejected ("" if none)


class RateRequestReview(BaseModel):
    """A pending rate request, as the admin sees it."""
    user_id: int
    user_email: str
    user_name: str
    approved: PayRates
    requested: PayRates
    requested_at: datetime | None


class RejectRateRequest(BaseModel):
    comment: str = Field(min_length=1, max_length=1000)


class TimesheetAttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    original_filename: str
    created_at: datetime


class TimesheetSubmissionOut(BaseModel):
    """One batch of days sent for approval, with hours, rates and pay as they were submitted."""
    id: int
    user_id: int
    week_start: date
    week_end: date
    first_day: date | None
    last_day: date | None
    days_worked: int
    status: str
    total_minutes: int
    regular_minutes: int
    overtime_minutes: int
    holiday_minutes: int               # of total_minutes; the rest is work
    time_off_minutes: int
    hourly_rate_cents: int | None
    overtime_rate_cents: int | None
    regular_pay_cents: int | None
    overtime_pay_cents: int | None
    total_pay_cents: int | None
    submitted_at: datetime | None
    decided_at: datetime | None
    admin_comment: str
    acknowledged_at: datetime | None   # sent back: when the user acknowledged it (None = not yet)
    attachments: list[TimesheetAttachmentOut]


class TimesheetReview(TimesheetSubmissionOut):
    """What the admin sees: a submission plus who sent it."""
    user_email: str
    user_name: str
    # Purchase orders these hours take beyond their cap (single reviews only; lists leave it empty).
    # Approval for pay always goes ahead: the warning says what happens on the billing side.
    po_warnings: list[str] = []


class WeekPay(BaseModel):
    """Pay for the week: frozen pay of submitted days + current rates × days not yet submitted.
    Each figure is null when a rate it depends on is not set."""
    regular_pay_cents: int | None
    overtime_pay_cents: int | None
    total_pay_cents: int | None


class TimesheetWeek(WeekPay):
    week_start: date
    week_end: date
    days: list[TimesheetDay]           # always 7 entries, Sunday..Saturday
    total_minutes: int
    regular_minutes: int
    overtime_minutes: int
    daily_regular_minutes: int | None  # None = no daily rule (weekly 40h only); the limits in force, so the UI can explain the split
    weekly_regular_minutes: int
    pending_minutes: int               # logged on days not submitted yet
    pending_attachments: list[TimesheetAttachmentOut]  # screenshots for the next submission
    submissions: list[TimesheetSubmissionOut]          # this week's submissions, oldest first
    rates: PayRates                    # the user's current rates


class TimesheetHistoryRow(WeekPay):
    """One row of the user's timesheet history: a submission, or the days of a week not
    submitted yet (submission_id null, status "draft")."""
    submission_id: int | None
    week_start: date
    week_end: date
    first_day: date | None
    last_day: date | None
    days_worked: int
    total_minutes: int
    regular_minutes: int
    overtime_minutes: int
    status: str  # draft (not submitted) | submitted | approved


# ---------------------------------------------------------------- monthly overview (landing page)
class OverviewWeek(BaseModel):
    """One Sunday→Saturday week of the month. Only days inside the month are counted."""
    week_start: date
    week_end: date
    regular_minutes: int
    overtime_minutes: int
    expense_cents: int


class HoursByApproval(BaseModel):
    approved_minutes: int
    submitted_minutes: int       # waiting for the admin
    not_submitted_minutes: int


class MonthlyOverview(BaseModel):
    month_start: date
    month_end: date
    total_minutes: int
    regular_minutes: int
    overtime_minutes: int
    regular_pay_cents: int | None   # None when a needed pay rate is not set
    overtime_pay_cents: int | None
    total_pay_cents: int | None
    hours_by_approval: HoursByApproval
    expense_cents: int              # confirmed receipts dated in the month
    receipt_count: int
    pending_review_count: int       # uploaded but not confirmed yet (not in the totals)
    by_category: list[CategoryTotal]
    weeks: list[OverviewWeek]       # every week touching the month, zero-filled, oldest first


class ReturnTimesheetRequest(BaseModel):
    comment: str = Field(min_length=1, max_length=1000)


class UploadAccepted(BaseModel):
    receipt_id: int
    status: str
    duplicate: bool = False


# ---------------------------------------------------------------- activity log
class ActivityEventOut(BaseModel):
    id: int
    user_id: int | None
    user_email: str | None
    event: str
    detail: dict
    created_at: datetime


class ActivityDay(BaseModel):
    day: date
    active_users: int
    events: int


class ActivitySummary(BaseModel):
    days: int
    active_users: int                 # distinct users with any activity in the period
    events_by_type: dict[str, int]
    by_day: list[ActivityDay]         # oldest first, zero-filled
    recent: list[ActivityEventOut]    # newest first


# ---------------------------------------------------------------- shared field rules
# Phone: digits with the usual separators (spaces, - . ( ) and a leading +), 7 to 15 digits
# (the ITU E.164 maximum). Empty means "not given". Same rule as frontend/src/utils/validation.ts.
_PHONE_CHARS = re.compile(r"^\+?[0-9\s().-]+$")
# Names: letters (any language), spaces, apostrophes, hyphens and dots; at least one letter.
_NAME_CHARS = re.compile(r"^[^\W\d_]+(?:[\s'.-]+[^\W\d_]+)*\.?$")


def _phone(value: str) -> str:
    if not value:
        return value
    digits = sum(c.isdigit() for c in value)
    if not _PHONE_CHARS.match(value) or not 7 <= digits <= 15:
        raise ValueError("Enter a valid phone number: digits only, with optional spaces, + ( ) - . (7 to 15 digits)")
    return value


def _person_name(value: str) -> str:
    if value and not _NAME_CHARS.match(value):
        raise ValueError("Enter a valid name: letters, spaces, apostrophes, hyphens and dots only")
    return value


Phone = Annotated[str, Field(default="", max_length=30), AfterValidator(_phone)]
PersonName = Annotated[str, Field(max_length=200), AfterValidator(_person_name)]


# ---------------------------------------------------------------- website inquiries
# The choices offered on the two forms (same lists as frontend/src/site/InquiryPages.tsx).
CONTACT_TOPICS = ("General", "Sales", "Support", "Employment")
ASSESSMENT_CATEGORIES = (
    "Supply Chain requires restructuring (Re-engineering)",
    "Operations optimization (Process Improvement)",
    "Under utilization of resources (Resource Optimization)",
    "Marketing Plan using Probability Study (Marketing)",
    "Improve Promotion/Warranty/Guarantee methods",
    "Enhance Production, Materials, Inventory Planning",
    "Improve Transportation, Logistics Planning (Planning)",
    "Re-Strategizing business (Strategy Planning)",
)


class InquiryIn(BaseModel):
    """A Contact Us or Free Business Assessment submission from the public site. The fields each
    form marks as required are required here too, so the rules hold even if the page is bypassed."""
    model_config = ConfigDict(str_strip_whitespace=True)

    kind: Literal["contact", "assessment"]
    topic: str = Field(default="", max_length=200)
    name: PersonName = Field(min_length=1)
    email: EmailStr
    phone: Phone = ""
    subject: str = Field(default="", max_length=300)
    company: str = Field(default="", max_length=200)
    job_title: str = Field(default="", max_length=200)
    industry: str = Field(default="", max_length=200)
    best_day: str = Field(default="", max_length=100)
    best_time: str = Field(default="", max_length=100)
    message: str = Field(default="", max_length=5000)
    # Hidden field people never see; bots that fill every input give themselves away.
    website: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _required_for_form(self) -> "InquiryIn":
        if self.kind == "contact":
            if self.topic not in CONTACT_TOPICS:
                raise ValueError(f"Send to must be one of: {', '.join(CONTACT_TOPICS)}")
            if not self.subject:
                raise ValueError("Subject is required")
        else:
            if self.topic not in ASSESSMENT_CATEGORIES:
                raise ValueError("Choose a category from the list")
            missing = [label for label, value in (("Company Name", self.company), ("Title", self.job_title),
                                                  ("Industry", self.industry)) if not value]
            if missing:
                raise ValueError(f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} required")
        return self


class InquiryAccepted(BaseModel):
    ok: bool = True


class InquiryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    topic: str
    name: str
    email: str
    phone: str
    subject: str
    company: str
    job_title: str
    industry: str
    best_day: str
    best_time: str
    message: str
    email_status: str
    handled_at: datetime | None
    created_at: datetime


class InquiryHandledUpdate(BaseModel):
    handled: bool


# ---------------------------------------------------------------- employee profile
class ProfilePersonalIn(BaseModel):
    """Contact details the employee maintains themselves."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phone: Phone = ""
    address: str = Field(default="", max_length=1000)
    emergency_contact_name: PersonName = ""
    emergency_contact_phone: Phone = ""


class ProfileAssignmentIn(BaseModel):
    """Role, responsibilities and client placement, maintained by admins."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    employee_code: str = Field(default="", max_length=50)
    job_title: str = Field(default="", max_length=200)
    department: str = Field(default="", max_length=200)
    employment_type: Literal["", "Full-time", "Part-time", "Contract", "Intern"] = ""
    start_date: date | None = None
    work_location: str = Field(default="", max_length=200)
    reports_to: str = Field(default="", max_length=200)
    responsibilities: str = Field(default="", max_length=5000)
    client_name: str = Field(default="", max_length=200)
    client_project: str = Field(default="", max_length=200)
    client_address: str = Field(default="", max_length=1000)
    client_manager_name: PersonName = ""
    client_manager_email: EmailStr | Literal[""] = ""
    client_manager_phone: Phone = ""
    assignment_start: date | None = None
    assignment_end: date | None = None

    @model_validator(mode="after")
    def _assignment_dates_in_order(self) -> "ProfileAssignmentIn":
        if self.assignment_end and not self.assignment_start:
            raise ValueError("Set the assignment start date before its end date")
        if self.assignment_start and self.assignment_end and self.assignment_end < self.assignment_start:
            raise ValueError("Assignment end date can't be before its start date")
        return self


class EmployeeProfileOut(ProfilePersonalIn, ProfileAssignmentIn):
    model_config = ConfigDict(extra="ignore")
    user_id: int
    email: str
    full_name: str
    role: str
    updated_at: datetime | None
    # True once the company converted profile client details (Phase 3 Step 3): the client fields
    # are read-only, shown from the employee's assignment and its contacts.
    client_from_assignment: bool = False


# ---------------------------------------------------------------- admin email notifications
class NotificationSettingOut(BaseModel):
    """One admin (or the owner) and which submission emails they receive."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    notify_timesheets: bool
    notify_expenses: bool
    notify_advances: bool


class NotificationSettings(BaseModel):
    email_configured: bool  # False = SMTP not set up, so nothing is sent yet
    admins: list[NotificationSettingOut]


class NotificationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notify_timesheets: bool
    notify_expenses: bool
    notify_advances: bool


# ---------------------------------------------------------------- advances
AdvanceCategoryName = Literal["Salary", "Travel", "Accommodation", "Expenses", "Other"]
PaymentMethod = Literal["Bank transfer", "Cash", "Check", "Other"]
RepaymentMethod = Literal["Deducted from pay", "Bank transfer", "Cash", "Check", "Settled with expenses", "Other"]
# $1,000,000 in cents: a sanity ceiling, not a policy.
_MAX_ADVANCE_CENTS = 100_000_000


class AdvanceRequestIn(BaseModel):
    """An employee asks for an advance."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: AdvanceCategoryName
    amount_cents: int = Field(gt=0, le=_MAX_ADVANCE_CENTS)
    reason: str = Field(min_length=1, max_length=1000)
    needed_by: date | None = None


class AdvancePaidIn(BaseModel):
    """Payout details, when an admin marks an approved advance as paid."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    paid_on: date
    payment_method: PaymentMethod
    payment_reference: str = Field(default="", max_length=100)

    @model_validator(mode="after")
    def _not_in_future(self) -> "AdvancePaidIn":
        if self.paid_on > date.today():
            raise ValueError("The paid date can't be in the future")
        return self


class AdvanceRecordIn(AdvancePaidIn):
    """An admin records an advance that was already given (no request step)."""
    user_id: int
    category: AdvanceCategoryName
    amount_cents: int = Field(gt=0, le=_MAX_ADVANCE_CENTS)
    reason: str = Field(min_length=1, max_length=1000)


class AdvanceRejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    comment: str = Field(min_length=1, max_length=1000)


class RepaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    amount_cents: int = Field(gt=0, le=_MAX_ADVANCE_CENTS)
    repaid_on: date
    method: RepaymentMethod
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _not_in_future(self) -> "RepaymentIn":
        if self.repaid_on > date.today():
            raise ValueError("The repayment date can't be in the future")
        return self


class RepaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    amount_cents: int
    repaid_on: date
    method: str
    note: str
    created_at: datetime


class AdvanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    user_email: str
    user_name: str
    category: str
    amount_cents: int
    reason: str
    needed_by: date | None
    status: str
    requested_at: datetime
    recorded_by_admin: bool
    decided_at: datetime | None
    admin_comment: str
    paid_on: date | None
    payment_method: str
    payment_reference: str
    repaid_cents: int
    balance_cents: int
    repayments: list[RepaymentOut]


class AdvanceSummary(BaseModel):
    """An employee's advances and their totals (paid out, repaid, still owed)."""
    paid_cents: int
    repaid_cents: int
    outstanding_cents: int
    advances: list[AdvanceOut]


# ---------------------------------------------------------------- the user's notifications feed
class FeedItem(BaseModel):
    """One thing the user sent or started (a timesheet batch, a week of expenses, an advance,
    a pay-rate request): where it stands and whose move it is."""
    kind: Literal["timesheet", "expenses", "advance", "pay_rates"]
    key: str                                   # stable id for the UI, e.g. "timesheet-12"
    title: str                                 # "Timesheet · Mon Sep 28 – Wed Sep 30"
    detail: str                                # "24h · $480.00"
    status: str                                # machine status, e.g. "returned"
    status_label: str                          # "Sent back"
    next_action: Literal["you", "admin", "none"]
    action: str                                # what happens next, in words
    comment: str = ""                          # the admin's comment, if any
    link: str                                  # app path where the user can act or look
    happened_at: datetime | None               # the latest change, for ordering


class PendingCounts(BaseModel):
    """What is waiting for an admin, for the counts on the admin tabs."""
    timesheets: int            # submissions waiting for approval
    rate_requests: int         # pay-rate requests waiting for approval
    advances_to_approve: int   # advance requests not decided yet
    advances_to_pay: int       # approved advances not paid out yet


# ---------------------------------------------------------------- landing page leads
class LeadIn(BaseModel):
    """Book a demo or Ask us anything, from the product landing page. Each form's required fields
    are required here too, so the rules hold even if the page is bypassed."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    kind: Literal["demo", "question"]
    name: PersonName = ""
    email: EmailStr
    company: str = Field(default="", max_length=200)
    consultants_placed: int | None = Field(default=None, ge=0, le=1_000_000)
    question: str = Field(default="", max_length=4000)
    # Hidden field people never see; bots that fill every input give themselves away.
    website: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _required_for_form(self) -> "LeadIn":
        if self.kind == "demo" and not (self.name and self.company):
            raise ValueError("Name and company are required to book a demo")
        if self.kind == "question" and not self.question:
            raise ValueError("Write your question")
        return self


class LeadAccepted(BaseModel):
    ok: bool = True


class MetaOut(BaseModel):
    """GET /api/meta: the public demo or not, and when it resets (company time)."""
    demo: bool
    demo_reset_time: str | None = None   # "03:00"
    demo_time_zone: str | None = None    # "America/Chicago"


# ---------------------------------------------------------------- parties and assignments (Phase 2)
PartyTypeName = Literal["client", "prime_vendor", "sub_vendor", "end_client_reference"]  # models.PartyType


class PartyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: PartyTypeName
    legal_name: str = Field(default="", max_length=200)
    address: str = Field(default="", max_length=2000)
    parent_party_id: int | None = None  # the party this one works through (vendor chains)
    # IANA name for the app's daily client emails (P6-18); "" = the company's time zone.
    time_zone: str | None = Field(default="", max_length=64)


class PartyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    type: str
    legal_name: str
    address: str
    parent_party_id: int | None
    time_zone: str | None = None  # None = the company's (P6-18)
    created_at: datetime


EngagementTypeName = Literal["w2", "c2c", "1099"]  # models.EngagementType


class AssignmentIn(BaseModel):
    user_id: int
    party_id: int
    start_date: date
    end_date: date | None = None  # None = ongoing
    engagement_type: EngagementTypeName  # required on every new or edited assignment
    pay_to_party_id: int | None = None  # C2C only: the sub-vendor paid for the work
    project_name: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _dates_in_order(self) -> "AssignmentIn":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("The end date can't be before the start date")
        return self


SpreadStatus = Literal["ok", "c2c", "no_bill_rate", "no_pay_rate"]


class AssignmentOut(BaseModel):
    """An assignment as admins see it. Never sent to employees (they get MyAssignmentOut)."""
    id: int
    user_id: int
    user_name: str
    user_email: str
    party_id: int
    party_name: str
    start_date: date
    end_date: date | None
    engagement_type: EngagementTypeName | None  # None = not set yet
    pay_to_party_id: int | None
    pay_to_party_name: str
    project_name: str
    bill_rate_cents: int | None        # today's bill rate (cents per hour); None = none set
    # Bill rate minus the employee's approved hourly pay rate, before employer costs. Computed on
    # read, never stored. None unless spread_status is "ok" (C2C: the sub-vendor rate isn't recorded).
    spread_cents: int | None
    spread_status: SpreadStatus


class BillRateIn(BaseModel):
    rate_cents: int = Field(ge=1, le=10_000_000)
    effective_from: date
    reason: str = Field(min_length=1, max_length=1000)


class BillRateOut(BaseModel):
    id: int
    rate_cents: int
    effective_from: date
    reason: str
    created_by_email: str
    created_at: datetime
    replaces: int | None   # the earlier row on the same date this one corrects
    in_force: bool         # the rate that applies today


# ---------------------------------------------------------------- contacts and client email (Phase 3 Step 3)
MessageTypeName = Literal["po_request", "approval_request", "invoice_submission", "payment_reminder"]  # models.MessageType


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr | Literal[""] = ""  # "" = not known yet: the contact can't be active until it has one
    role: str = Field(default="", max_length=100)
    phone: Phone = ""
    can_approve: bool = False
    is_escalation: bool = False
    active: bool = True


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    party_id: int
    name: str
    email: str | None
    role: str
    phone: str
    can_approve: bool
    is_escalation: bool
    active: bool


class RecipientLine(BaseModel):
    """Contact ids on the To and CC lines."""
    to: list[int] = Field(default_factory=list, max_length=20)
    cc: list[int] = Field(default_factory=list, max_length=20)


class RecipientDefaultsIn(BaseModel):
    """The whole set for a party; a message type left out has no default recipients."""
    defaults: dict[MessageTypeName, RecipientLine]


class RecipientDefaultsOut(BaseModel):
    defaults: dict[MessageTypeName, RecipientLine]
    internal_bcc: list[str]  # the company's staff copied in BCC on every client-facing email


class InternalBccIn(BaseModel):
    emails: list[EmailStr] = Field(max_length=20)


class InternalBccOut(BaseModel):
    emails: list[str]


class ClientEmailCreate(BaseModel):
    message_type: MessageTypeName
    subject: str = Field(default="", max_length=300)
    body: str = Field(default="", max_length=20000)


class ClientEmailEdit(BaseModel):
    to: list[EmailStr] = Field(max_length=20)
    cc: list[EmailStr] = Field(default_factory=list, max_length=20)
    bcc: list[EmailStr] = Field(default_factory=list, max_length=20)
    subject: str = Field(max_length=300)
    body: str = Field(max_length=20000)


class ClientEmailOut(BaseModel):
    id: int
    party_id: int
    message_type: MessageTypeName | Literal["combined"]  # combined: the daily email of several items (P6-18)
    to: list[str]
    cc: list[str]
    bcc: list[str]
    subject: str
    body: str
    status: Literal["draft", "sent"]
    attachment_name: str          # e.g. the invoice PDF it carries; empty = none
    created_by_email: str
    sent_by_email: str
    created_at: datetime
    sent_at: datetime | None
    # Only right after a person sends a chasing email that puts a contact at or over the weekly
    # limit: it went out anyway, and agents pause for that contact (services/contact_limits.py).
    limit_note: str = ""


class ProfileClientParty(BaseModel):
    name: str
    address: str
    new: bool  # False = a client with this name already exists
    looks_like: list[str] = Field(default_factory=list)  # a new one: existing clients with a very similar name


class ProfileClientContact(BaseModel):
    party_name: str
    name: str
    email: str | None
    phone: str
    new: bool              # False = the client already has a contact with this email
    needs_email: bool      # no email on the profile: added inactive
    sets_can_approve: bool  # the contact will be marked "can approve"


class ProfileClientAssignment(BaseModel):
    user_id: int
    user_name: str
    party_name: str
    start_date: date
    end_date: date | None
    project_name: str


class ProfileClientSkipped(BaseModel):
    user_name: str
    reason: str


class ProfileClientsPreview(BaseModel):
    """What confirming would create. Nothing is saved by the preview."""
    converted_at: datetime | None  # set = already done; the helper runs once
    parties: list[ProfileClientParty]
    contacts: list[ProfileClientContact]
    assignments: list[ProfileClientAssignment]
    skipped: list[ProfileClientSkipped]
    preview_token: str  # confirm with it: refused if the profiles changed since


class ProfileClientsConfirm(BaseModel):
    preview_token: str = Field(min_length=1, max_length=100)


class ProfileClientsResult(BaseModel):
    converted_at: datetime
    parties_created: int
    contacts_created: int
    contacts_marked_can_approve: int
    assignments_created: int


# ---------------------------------------------------------------- bulk import (Phase 3 Step 10)
class ImportIssue(BaseModel):
    sheet: str           # "Clients" | "Contacts" | "Assignments" | "POs", or "" for the workbook itself
    row: int | None      # the Excel row number
    column: str          # the column header, or ""
    message: str


class ImportCounts(BaseModel):
    clients: int = 0
    contacts: int = 0
    recipient_defaults: int = 0
    assignments: int = 0
    bill_rates: int = 0
    pos: int = 0


class ImportCreated(BaseModel):
    sheet: str
    row: int
    label: str  # e.g. "Contoso (client)", "PO 4500-1 at Contoso: 2 people"


class ImportPreview(BaseModel):
    """What confirming would create. Nothing is saved; any error means nothing would be."""
    counts: ImportCounts
    created: list[ImportCreated]
    errors: list[ImportIssue]
    warnings: list[ImportIssue]
    preview_token: str  # "" while there are errors


class ImportResult(BaseModel):
    counts: ImportCounts


# ---------------------------------------------------------------- purchase orders (Phase 3 Step 4)
CapTypeName = Literal["hours", "amount", "both"]  # models.CapType
_MAX_CAP_MINUTES = 100_000 * 60
_MAX_CAP_CENTS = 1_000_000_000


class PoAmendIn(BaseModel):
    """An amendment: the cap (up or down, never below what is used), the end date (later or
    earlier), the net terms and a reason. The cap type, number, client and start date stay fixed."""
    cap_minutes: int | None = Field(default=None, ge=0, le=_MAX_CAP_MINUTES)
    cap_cents: int | None = Field(default=None, ge=0, le=_MAX_CAP_CENTS)
    end_date: date
    net_terms_days: int | None = Field(default=None, ge=0, le=365)  # as printed; None = not printed
    reason: str = Field(min_length=1, max_length=1000)


class PoIn(PoAmendIn):
    party_id: int  # the bill-to party
    number: str = Field(min_length=1, max_length=100)
    cap_type: CapTypeName
    start_date: date
    rate_cents: int | None = Field(default=None, ge=1, le=10_000_000)  # as printed; a reference only
    assignment_ids: list[int] = Field(default_factory=list, max_length=200)
    reason: str = Field(default="Issued", min_length=1, max_length=1000)


class PoAssignmentsIn(BaseModel):
    assignment_ids: list[int] = Field(max_length=200)


class PoStatusIn(BaseModel):
    status: Literal["open", "closed"]


class PoFlagResolveIn(BaseModel):
    kind: Literal["terms", "rate"]
    assignment_id: int | None = None  # rate flags: the assignment whose bill rate differs
    note: str = Field(min_length=1, max_length=1000)


class PoVersionOut(BaseModel):
    version: int
    cap_type: CapTypeName
    cap_minutes: int | None
    cap_cents: int | None
    start_date: date
    end_date: date
    net_terms_days: int | None
    rate_cents: int | None
    reason: str
    created_by_email: str
    created_at: datetime
    has_document: bool


class PoUsageOut(BaseModel):
    used_minutes: int
    used_cents: int
    over_minutes: int   # beyond the cap: held or blocked (over_label)
    over_cents: int


class PoAssignmentOut(PoUsageOut):
    assignment_id: int
    user_name: str
    start_date: date
    end_date: date | None
    bill_rate_cents: int | None  # today's


class PoOverDayOut(BaseModel):
    work_date: date
    assignment_id: int
    user_name: str
    minutes: int
    cents: int


class PoFlagOut(BaseModel):
    kind: Literal["terms", "rate"]
    assignment_id: int | None
    label: str           # e.g. "PO says Net 45; the client's policy is Net 30"
    po_value: int
    other_value: int
    resolved: bool
    note: str            # the resolution's note
    resolved_by_email: str


class PoOut(PoUsageOut):
    id: int
    party_id: int
    party_name: str
    number: str
    status: Literal["open", "closed"]
    version: int          # the latest, which applies
    cap_type: CapTypeName
    cap_minutes: int | None
    cap_cents: int | None
    start_date: date
    end_date: date
    net_terms_days: int | None
    rate_cents: int | None
    assignment_ids: list[int]
    over_label: Literal["held", "blocked"]  # from the client's overrun_behavior
    unpriced_minutes: int  # hours on days with no bill rate: counted, amount unknown
    open_flags: int        # terms or rate mismatches still to resolve


class PoDetailOut(PoOut):
    versions: list[PoVersionOut]       # newest first
    assignments: list[PoAssignmentOut]
    over_days: list[PoOverDayOut]
    flags: list[PoFlagOut]


# ---------------------------------------------------------------- client approvals (Phase 3 Step 5)
ApprovalChannelName = Literal["email", "signed_timesheet", "portal"]  # models.ApprovalChannel
ApprovalStatusName = Literal["requested", "reminded", "received", "confirmed", "disputed", "withdrawn"]


class ClientApprovalRequestIn(BaseModel):
    """Ask the client to approve one assignment's hours over a range (a week by default). Email and
    signed-timesheet requests are emailed to the default approval recipients; portal ones are not."""
    assignment_id: int
    start_date: date
    end_date: date
    channel: ApprovalChannelName | None = None  # None = the client's approval_channel policy (email if unset)


class ClientApprovalReceivedIn(BaseModel):
    """What the client approved, entered by an admin (any channel; evidence uploaded separately)."""
    regular_minutes: int = Field(ge=0, le=24 * 60 * 31)
    overtime_minutes: int = Field(default=0, ge=0, le=24 * 60 * 31)
    approver_contact_id: int
    note: str = Field(default="", max_length=2000)


class ClientApprovalNoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class ApprovalDayOut(BaseModel):
    work_date: date
    regular_minutes: int
    overtime_minutes: int


class ApprovalEvidenceOut(BaseModel):
    id: int
    filename: str
    mime_type: str
    uploaded_by_email: str
    created_at: datetime


class ClientApprovalOut(BaseModel):
    id: int
    assignment_id: int
    user_name: str
    party_id: int
    party_name: str
    start_date: date
    end_date: date
    channel: ApprovalChannelName
    status: ApprovalStatusName
    internal_regular_minutes: int   # as shown to the client when requested
    internal_overtime_minutes: int
    current_regular_minutes: int    # internally approved now
    current_overtime_minutes: int
    client_regular_minutes: int | None
    client_overtime_minutes: int | None
    approver_name: str
    approver_email: str
    note: str
    reminders_sent: int
    requested_by_email: str
    requested_at: datetime
    received_at: datetime | None
    confirmed_at: datetime | None
    confirmed_by_email: str
    problems: list[str]   # why it can't be confirmed (or no longer counts), in plain words
    days: list[ApprovalDayOut]
    evidence: list[ApprovalEvidenceOut]


class ApprovalToRequestOut(BaseModel):
    """A week of an assignment with internally approved hours and no client approval yet."""
    assignment_id: int
    user_name: str
    party_name: str
    start_date: date
    end_date: date
    regular_minutes: int
    overtime_minutes: int
    channel: ApprovalChannelName


class PublicApprovalOut(BaseModel):
    """What the one-click page shows: that timesheet only."""
    company_name: str
    person_name: str
    client_name: str
    start_date: date
    end_date: date
    days: list[ApprovalDayOut]
    regular_minutes: int
    overtime_minutes: int
    po_numbers: list[str]
    requested_by: str
    expires_at: datetime
    state: Literal["open", "approved", "changes_requested", "used", "expired"]


class PublicApprovalIn(BaseModel):
    name: PersonName = Field(min_length=1)
    email: EmailStr


class PublicChangesIn(PublicApprovalIn):
    note: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------- policies (Phase 2; app/policy)
PolicyScopeName = Literal["company", "party", "assignment"]
PolicySource = Literal["default", "company", "party", "assignment"]


class PolicyFieldOut(BaseModel):
    """One field of the registry (app/policy/fields.py), for the Policies screen."""
    name: str
    group: str
    group_label: str
    label: str
    kind: str
    default: Any
    levels: list[PolicyScopeName]
    choices: list[str]
    nullable: bool
    minimum: str | None
    maximum: str | None
    help: str
    retired: str  # non-empty = can't be set any more (why); hidden from the editor, shown in history


class PolicyValueOut(BaseModel):
    name: str
    value: Any
    source: PolicySource  # where the value comes from (UI spec 4.10)


class PolicyVersionOut(BaseModel):
    id: int
    version: int
    effective_from: date
    values: dict[str, Any]  # only the fields set at this level
    reason: str
    created_by_email: str
    created_at: datetime
    status: Literal["in_force", "scheduled", "past", "replaced"]  # as of today, in the company's time zone
    replaced_by_version: int | None


class PolicyDetailOut(BaseModel):
    scope: PolicyScopeName
    scope_id: int | None
    label: str
    today: date
    as_of: date
    values: list[PolicyValueOut]                 # every field, in registry order
    version_ids: dict[str, int | None]           # level → version used on as_of
    versions: list[PolicyVersionOut]             # this level's history, newest first
    can_edit: bool


class PolicyChangeIn(BaseModel):
    """A change to one level = the version in force on effective_from (at this level) with
    `changes` applied and the `reset` fields removed (inherited again). Never a full replacement."""
    effective_from: date
    changes: dict[str, Any] = Field(default_factory=dict)
    reset: list[str] = Field(default_factory=list, max_length=50)


class PolicyVersionIn(PolicyChangeIn):
    reason: str = Field(min_length=1, max_length=500)
    # From the dry run: the newest version id across every level that fed the preview (the company,
    # the client, the assignments reached; 0 = none). If any of them got a version since, the save is
    # refused (409), so nobody confirms a preview that no longer holds.
    preview_token: int | None = None


class PolicyScopeSummary(BaseModel):
    scope: PolicyScopeName
    scope_id: int | None
    label: str
    summary: str                      # one line of the key rules
    version: int | None               # the version in force today (None: none yet)
    scheduled_from: date | None       # the next scheduled version's start, if any


class PolicyPartySummary(PolicyScopeSummary):
    assignments: list[PolicyScopeSummary]


class PolicyScopesOut(BaseModel):
    company: PolicyScopeSummary
    parties: list[PolicyPartySummary]


class PolicyChangeLine(BaseModel):
    """One field the change affects at this level, as of the evaluation date."""
    name: str
    label: str
    before: Any
    after: Any
    before_source: PolicySource
    after_source: PolicySource


class PolicyItemChange(BaseModel):
    """One fact of an open item that changes. kind: "date" (YYYY-MM-DD or None), "due" (a date, or
    "Net N from receipt"), "days" (an aging threshold or None), "minutes", "bool"."""
    field: Literal["deadline", "voids", "due", "aging", "regular", "overtime", "holiday", "time_off"]
    label: str
    kind: Literal["date", "due", "days", "minutes", "bool"]
    before: Any
    after: Any


class PolicyOpenItemOut(BaseModel):
    assignment_id: int
    person: str
    client: str
    period_start: date  # the period, within the assignment's dates
    period_end: date
    approximate: bool   # the person has an overlapping assignment: hours approximate until Phase 3
    changes: list[PolicyItemChange]


class PolicyPeriodChangeOut(BaseModel):
    """The billing periods themselves change (frequency or anchor date): old and new open periods."""
    assignment_id: int
    person: str
    client: str
    approximate: bool
    before: list[str]  # "2026-10-01..2026-10-31"
    after: list[str]


class BillableHoursOut(BaseModel):
    regular_minutes: int = 0
    overtime_minutes: int = 0
    holiday_minutes: int = 0
    time_off_minutes: int = 0


class PolicyPreviewOut(BaseModel):
    """The dry run: nothing is saved. Open items = an assignment's billing periods that ended in
    the last OPEN_ITEM_DAYS days with approved hours."""
    scope: PolicyScopeName
    scope_id: int | None
    label: str
    effective_from: date
    evaluated_on: date                 # the later of today and effective_from
    due_date_label: str                # "Due date if invoiced on Dec 1, 2026"
    preview_token: int                 # send back with the save
    replaces: list[int]                # version numbers this one replaces
    changes: list[PolicyChangeLine]
    open_items: int                    # open items the change reaches (after the change)
    affected_items: int                # of those, how many change
    approximate_items: int             # left out of the hour totals
    items: list[PolicyOpenItemOut]     # the affected items, largest date change first, at most 200
    period_changes: list[PolicyPeriodChangeOut]
    hours_before: BillableHoursOut     # billable hours of open items, overlaps left out
    hours_after: BillableHoursOut
    notes: list[str]


# ---------------------------------------------------------------- invoices (Phase 3 Step 7)
class PeriodToBuildOut(BaseModel):
    """An ended billing period of a client with something left to bill."""
    party_id: int
    client_name: str
    period_start: date
    period_end: date
    minutes: int          # confirmed hours not billed yet (inside PO caps)
    people: list[str]     # whose work it is (from each piece's assignment), by name
    amount_cents: int     # their amount (days with a bill rate)
    expense_cents: int    # billable expenses not billed yet, markup included
    complete: bool        # every day approved and, where required, client-confirmed
    missing: list[str]    # what isn't, when not complete


class InvoiceBuildIn(BaseModel):
    party_id: int
    period_start: date
    partial: bool = False  # bill what is confirmed before every day is
    reason: str = Field(default="", max_length=500)


class InvoiceLineOut(BaseModel):
    id: int
    kind: str
    assignment_id: int
    description: str
    minutes: int
    rate_cents: str | None   # per hour, exact; None = no bill rate (or an expense)
    amount_cents: int
    held: bool               # above the PO cap: shown, not billed
    receipt_id: int | None
    receipt_user_id: int | None
    cost_cents: int
    markup_pct: str


class InvoiceSubmissionOut(BaseModel):
    attempt: int
    number: str
    invoice_date: date
    due_date: date | None
    total_cents: int
    channel: str
    reference: str
    submitted_by_email: str
    submitted_at: datetime
    has_pdf: bool
    email_draft_id: int | None    # the client email made at this submission (7b), if any
    bank_confirmed: bool
    outcome: str
    reason: str
    number_voided: bool
    decided_by_email: str
    decided_at: datetime | None


class InvoiceEventOut(BaseModel):
    at: datetime
    actor_email: str
    text: str


class InvoiceOut(BaseModel):
    """An invoice in the list. display_status: draft, blocked (a draft failing a check), ready,
    submitted, accepted, partially_paid, overdue, paid, expired or void."""
    id: int
    number: str | None
    party_id: int
    client_name: str
    purchase_order_id: int | None
    po_number: str
    period_start: date
    period_end: date
    status: str
    display_status: str
    total_cents: int
    held_cents: int
    currency: str
    invoice_date: date | None
    due_date: date | None
    received_on: date | None          # the client received it ("from receipt" terms: sets the due date)
    expired_at: datetime | None = None  # its client's submission window closed before it was submitted
    expired_on: date | None = None    # that day, in the company's time zone (for "this year")
    people: list[str] = []            # the consultants on its lines, by name
    paid_cents: int                   # confirmed payments allocated to it
    balance_cents: int
    submission_deadline: date | None
    supplements_invoice_id: int | None
    partial: bool
    partial_reason: str
    prepared_by_email: str
    problems: list[str]  # why it can't be Ready (open invoices only)


class InvoiceDetailOut(InvoiceOut):
    lines: list[InvoiceLineOut]
    rules: list[str]                  # the rules applied, in plain language
    submissions: list[InvoiceSubmissionOut]
    events: list[InvoiceEventOut]     # newest first
    default_channel: str              # the client's submission_channel
    bank_confirmation_needed: bool    # bank details changed since this client's last confirmed invoice (7b)
    bank_changed_on: date | None
    terms_from_receipt: bool          # the due date waits for the receipt date (Step 8)
    payments: list["InvoicePaymentOut"]
    reminders: list["PaymentReminderOut"]  # newest first
    reminder_block: str               # why a payment reminder can't be drafted now ("" = it can)


class InvoiceSubmitIn(BaseModel):
    channel: Literal["email", "portal"]
    reference: str = Field(default="", max_length=200)  # the portal's invoice id, or a note
    confirm_bank_details: bool = False
    email_draft: bool = False  # 7b: also prepare an email draft to the invoice recipients


class InvoiceReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


# ---------------------------------------------------------------- payments and aging (Phase 3 Step 8)
class InvoicePaymentOut(BaseModel):
    """One allocation of a payment to this invoice."""
    payment_id: int
    allocation_id: int
    received_on: date
    method: str
    reference: str
    amount_cents: int
    state: str  # counted | awaiting_check | removal_requested | void_requested | removed | void


class PaymentReminderOut(BaseModel):
    email_id: int
    status: str            # draft | sent
    to: list[str]
    cc: list[str]
    created_by_email: str
    sent_by_email: str
    sent_at: datetime | None
    replied: bool          # a reply from the client was recorded on it
    promised_on: date | None = None  # the payment date promised in the latest reply, if any


class ReceiptDateIn(BaseModel):
    """The day the client received the invoice ("from receipt" terms). Correcting it needs a reason."""
    received_on: date
    reason: str = Field(default="", max_length=1000)


class ReminderReplyIn(BaseModel):
    """The client's answer to a reminder, with the payment date they promised (optional)."""
    note: str = Field(min_length=1, max_length=2000)
    promised_on: date | None = None


PaymentMethodName = Literal["ach", "wire", "check", "card", "other"]  # models.PaymentMethod


class AllocationIn(BaseModel):
    invoice_id: int
    amount_cents: int = Field(gt=0, le=100_000_000_000)


class PaymentIn(BaseModel):
    party_id: int
    received_on: date
    amount_cents: int = Field(gt=0, le=100_000_000_000)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")  # None: the client's currency
    method: PaymentMethodName
    reference: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=1000)
    allocations: list[AllocationIn] = Field(default_factory=list, max_length=200)
    replaces_payment_id: int | None = None  # a void payment this one records again


class AllocationsIn(BaseModel):
    allocations: list[AllocationIn] = Field(min_length=1, max_length=200)


class PaymentReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class AllocationOut(BaseModel):
    id: int
    invoice_id: int
    invoice_number: str | None
    amount_cents: int
    status: str                 # pending | active | removed
    removal_requested: bool     # waiting for the second person's check
    removal_reason: str
    created_by_email: str
    created_at: datetime
    removed_by_email: str
    removed_at: datetime | None


class PaymentOut(BaseModel):
    id: int
    party_id: int
    client_name: str
    received_on: date
    amount_cents: int
    currency: str
    method: str
    reference: str
    note: str
    status: str                 # awaiting_check | confirmed | void
    void_requested: bool
    void_reason: str
    void_requested_by_email: str
    replaces_payment_id: int | None
    replaced_by_ids: list[int]
    recorded_by_email: str
    recorded_at: datetime
    confirmed_by_email: str
    confirmed_at: datetime | None
    voided_by_email: str
    voided_at: datetime | None
    allocated_cents: int        # allocations not removed
    unapplied_cents: int        # what is left to allocate (0 for a void payment)
    allocations: list[AllocationOut]
    waiting_for_check: list[str]  # what waits for the second person, in plain words
    can_check: bool             # the viewer may confirm it: someone else asked for all of it


class AgingRowOut(BaseModel):
    party_id: int | None        # None: every client
    client_name: str
    currency: str
    cents: list[int]            # per bucket, in the order of AgingOut.labels
    total_cents: int
    minutes: int = 0            # unbilled aging: hours not on a sent invoice (with or without a bill rate)
    held_cents: int = 0         # unbilled aging: of the total, above a PO cap


class AgingOut(BaseModel):
    as_of: date
    labels: list[str]
    rows: list[AgingRowOut]
    totals: list[AgingRowOut]   # one per currency


InvoiceDetailOut.model_rebuild()  # payments and reminders are defined after it


class CompanyBillingIn(BaseModel):
    """The seller on invoices, and the second-person check. Owner only."""
    legal_name: str = Field(default="", max_length=200)
    address: str = Field(default="", max_length=1000)
    second_person_check: bool = False


class BankDetailsIn(BaseModel):
    """The bank details printed on invoices. Owner only, with their password re-entered."""
    password: str = Field(min_length=1, max_length=200)
    account_name: str = Field(min_length=1, max_length=200)
    bank_name: str = Field(min_length=1, max_length=200)
    account_number: str = Field(min_length=4, max_length=40)   # up to an IBAN
    routing_number: str = Field(default="", max_length=30)     # ABA routing number, sort code, …
    swift: str = Field(default="", max_length=11)
    bank_address: str = Field(default="", max_length=500)


class PasswordConfirmIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class CompanyBillingOut(CompanyBillingIn):
    has_bank_details: bool
    bank_last4: str               # the only digits of the account number the app shows
    bank_changed_at: datetime | None
    bank_changed_by_email: str


DayCode = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]  # config.DAY_CODES


class ReminderTimesIn(BaseModel):
    """When the company's reminder emails go out (Admin › Reminders, owner and admins). No days = none."""
    timesheet_reminder_days: list[DayCode] = Field(max_length=7)
    timesheet_reminder_hour: int = Field(ge=0, le=23)
    admin_digest_days: list[DayCode] = Field(max_length=7)
    admin_digest_hour: int = Field(ge=0, le=23)
    # The app's own client emails (approval reminders, accepted agent emails): once a day at this
    # hour in each client's time zone (P6-18). None = keep the current setting.
    client_send_hour: int | None = Field(default=None, ge=0, le=23)
    client_weekdays_only: bool | None = None


class ReminderTimesOut(ReminderTimesIn):
    time_zone: str  # the hours are in it; only the owner changes it (Company page)


# ---------------------------------------------------------------- Phase 6: agent proposals (P6-01b)
ProposalStatusName = Literal["proposed", "accepted", "edited", "rejected", "expired", "failed", "closed"]


class ProposalRecipientOut(BaseModel):
    contact_id: int
    name: str
    email: str


class ProposalFactOut(BaseModel):
    """One placeholder: where its value comes from and what it reads as."""
    name: str
    tool: str
    path: str
    format: str
    value: object = None
    shown_as: str


class AgentProposalOut(BaseModel):
    id: int
    run_id: str
    agent: str
    action: Literal["internal_flag", "client_email", "staff_reminder"]
    message_type: str
    target_kind: str
    target_id: int
    party_id: int | None
    recipients: list[ProposalRecipientOut]
    subject: str       # as it will be sent: placeholders filled in (a person's edit, if any)
    body: str
    draft_subject: str  # as the agent wrote it, with placeholders
    draft_body: str
    facts: list[ProposalFactOut]
    evidence: list[dict]
    status: ProposalStatusName
    proposed_at: datetime
    expires_at: datetime | None  # None = never expires (Step 7: overdue and ageing flags)
    decided_at: datetime | None
    decided_by_email: str
    decision_reason: str
    edited: bool
    applied_at: datetime | None
    error: str
    read_untrusted: bool = False  # the run read text a person typed: check it with extra care
    standard_wording: str = ""  # why the text is the app's fixed sentence ("" = the AI wrote it)
    client_name: str = ""  # the client it is about (a PO: the client the PO is for), for grouping
    # An accepted client email waits for the client's daily send (P6-18): when it goes out.
    sends_at: datetime | None = None


class WaitingMessageOut(BaseModel):
    """A client email waiting for the daily send (P6-18), on the client's page."""
    id: int
    party_id: int
    source: Literal["automatic", "agent"]
    message_type: str
    description: str        # "Approval reminder: Priya Shah, Nov 02 to Nov 08", or the agent's subject
    recipients: list[str]   # names; "(escalation)" after a contact copied in
    status: Literal["waiting", "sent", "dropped", "cancelled"]
    reason: str             # why it waits (a contact at the limit), or why it ended
    created_at: datetime
    sends_at: datetime | None  # the next send time it can go out at
    proposal_id: int | None
    closed_at: datetime | None
    closed_by_email: str


class AgentNoteOut(BaseModel):
    """Something about today's runs of an agent, shown above its suggestions (Step 7):
    cap_reached: `count` flags not raised (the daily limit of suggestions);
    time_limit_reached: `count` flags raised with the fixed sentence (no time left for the AI);
    run_failed: the latest run today failed, at `at`."""
    kind: Literal["cap_reached", "time_limit_reached", "run_failed", "fact_changed_outside_app"]
    count: int = 0
    at: datetime


class ProposalAcceptIn(BaseModel):
    """Accept as written (no fields), or with a person's changes to the draft. Placeholders such as
    {{invoice_total}} may stay in the text: code fills them in."""
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=10000)


class ProposalRejectIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------- Phase 6 Step 5: agents' status and stop
class AgentsStatusOut(BaseModel):
    stopped: bool                 # every agent of the company is stopped
    stopped_agents: list[str]     # agents stopped one by one
    platform_off: bool            # the platform's own off switch
    daily_time: str               # "HH:MM", company time
    agents: list[str]             # the agents that exist
    limit_cents: int | None       # the monthly AI limit; None = no limit
    spent_cents: float            # this month so far
    percent_used: float | None
    can_restart: bool             # only the owner starts agents again


class AgentStopIn(BaseModel):
    agent: str | None = Field(default=None, max_length=40)  # None = every agent
