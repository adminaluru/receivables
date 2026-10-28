"""Typed models for every boundary: LLM output, agent state payloads, and the HTTP API.

Money crosses the API as integer cents. The LLM-facing schemas use dollars because
models read and write receipts in dollars; conversion happens once, in the pipeline.
"""
import re
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Literal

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
    """User-approved data. Stricter than a draft: a date, a total and at least one item."""
    receipt_date: date
    total_cents: int = Field(gt=0)
    line_items: list[DraftLineItem] = Field(min_length=1)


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


class CompanySettingsIn(BaseModel):
    """What the owner sets on the Company page (the logo has its own upload route)."""
    display_name: str = Field(min_length=1, max_length=200)
    primary_color: str = Field(default="", max_length=7)
    email_sender_name: str = Field(default="", max_length=100)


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
    created_at: datetime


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
class TimeEntryIn(BaseModel):
    work_date: date
    minutes: int = Field(ge=0, le=24 * 60)
    note: str = Field(default="", max_length=500)


class TimesheetWeekIn(BaseModel):
    """A whole Sunday→Saturday week, saved at once. Days left out are cleared; a day sent with
    0 minutes is kept as a logged 0-hour day (submitted and locked like any other). Saving the
    same body twice gives the same result."""
    week_start: date
    days: list[TimeEntryIn] = Field(default_factory=list, max_length=7)


class TimesheetDay(BaseModel):
    work_date: date
    minutes: int
    regular_minutes: int
    overtime_minutes: int
    note: str
    submission_id: int | None          # set = part of a submission waiting for / given approval
    locked: bool                       # true for submitted days; they can't be edited
    logged: bool                       # the user entered this day, even as 0 hours (false = left blank)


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
