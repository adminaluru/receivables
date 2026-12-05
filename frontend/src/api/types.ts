// Mirrors backend/app/schemas.py. Money is always integer cents; time is integer minutes.

export const CATEGORIES = [
  'Groceries',
  'Dining & Food',
  'Gas & Fuel',
  'Transportation',
  'Household',
  'Personal Care',
  'Health & Pharmacy',
  'Shopping',
  'Entertainment',
  'Utilities & Bills',
  'Airfare',
  'Lodging',
  'Meals',
  'Other',
] as const
export type Category = (typeof CATEGORIES)[number]

export type Role = 'user' | 'admin' | 'owner'
export type ReceiptStatus = 'processing' | 'needs_review' | 'confirmed' | 'failed'

export interface TokenResponse {
  access_token: string
  token_type: string
  role: Role
  must_change_password: boolean
}

/** New account. `employee_code` is required for users and optional for admins. */
export interface AccountCreate {
  email: string
  first_name: string
  last_name: string
  employee_code: string
}

export interface UserOut {
  id: number
  email: string
  full_name: string
  role: Role
  is_active: boolean
  must_change_password: boolean
  /** Set while the account holds a system-generated temporary password. */
  temp_password_expires_at: string | null
  created_at: string
}

/** The signed-in user's company, as the app needs it: its branding and which features it has. */
export interface CompanyBrief {
  name: string
  display_name: string
  website_inquiries_enabled: boolean
  has_logo: boolean
  /** "#rrggbb", or "" for the product's own colour. */
  primary_color: string
  email_sender_name: string
  /** IANA name, e.g. "America/Chicago". Every policy date uses it. */
  time_zone: string
  /** From this date (YYYY-MM-DD), work entries need a client assignment. */
  assignment_cutoff_date: string
}

/** What the owner sets on the Company page (the logo has its own upload). */
export interface CompanySettingsIn {
  display_name: string
  primary_color: string
  email_sender_name: string
  time_zone: string
  assignment_cutoff_date?: string
}

/** GET /api/auth/me: the signed-in user and their company. */
export interface MeOut extends UserOut {
  company: CompanyBrief
}

/** A row of the account lists. For anyone but the owner, the owner's account
 *  status (active, temporary password, created) comes back as null. */
export interface AccountListItem {
  id: number
  email: string
  full_name: string
  role: Role
  is_active: boolean | null
  must_change_password: boolean | null
  temp_password_expires_at: string | null
  created_at: string | null
}

/** Returned once when an account is created or its password reset; never retrievable again.
 *  For an admin the password is emailed instead: temporary_password is null, emailed_to is set. */
export interface AccountWithPassword {
  user: UserOut
  temporary_password: string | null
  emailed_to: string | null
  expires_at: string
}

export interface AuditEntry {
  id: number
  created_at: string
  actor_id: number | null
  actor_email: string
  action: string
  target_id: number | null
  /** For policy changes (target_role 'policy'): the scope's label, e.g. "Client: Contoso". */
  target_email: string
  target_role: Role | 'policy'
  changes: Record<string, unknown>
  /** Set when an agent acted for a person (Phase 6). */
  on_behalf_of_email: string
  /** The agent run that made this entry; empty for people's own actions. */
  run_id: string
}

export interface NewAdminAlert {
  audit_id: number
  created_at: string
  admin_id: number | null
  admin_email: string
  created_by_email: string
}

export interface DraftLineItem {
  description: string
  amount_cents: number
  category: Category
}

export interface ReceiptDraft {
  merchant: string
  receipt_date: string | null
  subtotal_cents: number
  tax_cents: number
  tip_cents: number
  total_cents: number
  line_items: DraftLineItem[]
}

/** What the user confirms: the reviewed data plus the tag. bill_assignment_id null = reimbursable only. */
export interface ReceiptConfirm extends ReceiptDraft {
  bill_assignment_id: number | null
}

export type ExpenseKind = 'reimbursable' | 'billable'

/** An assignment an expense can be billed to (active on the receipt's date) and what its client pays for. */
export interface ExpenseBillingOption {
  assignment_id: number
  client_name: string
  project_name: string
  expenses_billable: 'yes' | 'no' | 'some'
  billable_categories: string[]
}

export interface ExpenseTagIn {
  bill_assignment_id: number | null
  reason: string
}

/** A submitted receipt's billing, as an admin sees it. */
export interface ReceiptBillingOut {
  expense_kind: ExpenseKind
  bill_assignment_id: number | null
  client_name: string
  cost_cents: number
  markup_pct: string
  markup_cents: number
  billed_cents: number
  currency: string
  options: ExpenseBillingOption[]
}

/** A submitted billable expense not invoiced yet, in its client's billing period. */
export interface BillableExpenseOut {
  receipt_id: number
  user_id: number
  user_name: string
  merchant: string
  receipt_date: string
  assignment_id: number
  party_id: number
  client_name: string
  period_start: string
  period_end: string
  cost_cents: number
  markup_pct: string
  markup_cents: number
  billed_cents: number
  currency: string
}

export interface LineItemOut {
  id: number
  description: string
  amount_cents: number
  category: string
  allocated_cents: number
}

export interface ReceiptOut {
  id: number
  status: ReceiptStatus
  original_filename: string
  merchant: string
  receipt_date: string | null
  week_start: string | null
  subtotal_cents: number
  tax_cents: number
  tip_cents: number
  total_cents: number
  currency: string
  error: string
  warnings: string[]
  draft: ReceiptDraft | null
  line_items: LineItemOut[]
  /** Set once the user has submitted the receipt's week to the admin; the receipt is then locked. */
  submitted_at: string | null
  /** Billable = reimbursed to the user AND billed to the client of bill_assignment_id. */
  expense_kind: ExpenseKind
  bill_assignment_id: number | null
  created_at: string
}

export interface SubmitWeekResult {
  week_start: string
  submitted_count: number
}

export interface UploadAccepted {
  receipt_id: number
  status: ReceiptStatus
  duplicate: boolean
}

export interface CategoryTotal {
  category: string
  amount_cents: number
}

export interface WeeklyReport {
  week_start: string
  week_end: string
  total_cents: number
  receipt_count: number
  previous_week_total_cents: number
  pending_review_count: number
  unsubmitted_count: number
  by_category: CategoryTotal[]
  by_day: { day: string; amount_cents: number }[]
  trend: { week_start: string; total_cents: number }[]
}

// Monthly overview (landing page)
export interface OverviewWeek {
  week_start: string
  week_end: string
  regular_minutes: number
  overtime_minutes: number
  expense_cents: number
}

export interface MonthlyOverview {
  month_start: string
  month_end: string
  total_minutes: number
  regular_minutes: number
  overtime_minutes: number
  regular_pay_cents: number | null
  overtime_pay_cents: number | null
  total_pay_cents: number | null
  hours_by_approval: { approved_minutes: number; submitted_minutes: number; not_submitted_minutes: number }
  expense_cents: number
  receipt_count: number
  pending_review_count: number
  by_category: CategoryTotal[]
  /** Every week touching the month, zero-filled, oldest first. */
  weeks: OverviewWeek[]
}

// Timesheets. Time is always integer minutes.
/** An entry's type. It affects billing only; pay counts every hour the same. */
export type EntryType = 'work' | 'holiday' | 'time_off'

/** One line of a day. A day may have several: one per assignment and type. */
export interface TimeEntryIn {
  work_date: string
  /** The client worked for. */
  assignment_id: number | null
  /** true = internal work. No assignment and not internal = not assigned yet. */
  internal: boolean
  minutes: number
  entry_type: EntryType
  note: string
}

export interface TimesheetWeekIn {
  week_start: string
  /** Every entry of the week (at most 70). Entries left out are cleared. */
  entries: TimeEntryIn[]
}

export interface TimeEntryOut {
  id: number
  work_date: string
  /** null = internal work (internal true), or not assigned yet. */
  assignment_id: number | null
  internal: boolean
  /** The assignment's client; "" when there is none. */
  client_name: string
  entry_type: EntryType
  minutes: number
  note: string
  /** null = billable as policy says; true / false = an admin's override. */
  billable_override: boolean | null
}

export interface TimesheetDay {
  work_date: string
  /** All the day's entries together: what pay and the overtime split use. */
  minutes: number
  /** The day's main type (the one with the most minutes). */
  entry_type: EntryType
  regular_minutes: number
  overtime_minutes: number
  submission_id: number | null
  /** Part of a submission waiting for or given approval; can't be edited. */
  locked: boolean
  /** The user entered this day, even as 0 hours. false = left blank. */
  logged: boolean
  entries: TimeEntryOut[]
}

/** The employee's own assignment, for the timesheet's client list. Never shows rates. */
export interface MyAssignmentOut {
  id: number
  client_name: string
  start_date: string
  /** null = ongoing. */
  end_date: string | null
}

/** A work entry since the cutoff date with no client, for an admin to assign. */
export interface UnassignedEntryOut {
  id: number
  user_id: number
  user_name: string
  user_email: string
  work_date: string
  minutes: number
  note: string
  submitted: boolean
  /** The person's assignments active that day. */
  choices: MyAssignmentOut[]
}

/** An admin's correction of one entry: only the fields sent change. */
export interface TimeEntryEdit {
  /** null = internal (stored as such). */
  assignment_id?: number | null
  /** null = back to policy. */
  billable_override?: boolean | null
}

export interface TimeEntryAdminOut extends TimeEntryOut {
  user_id: number
  submission_id: number | null
}

/** Status of a submission ('draft' = days not submitted yet). */
export type TimesheetStatus = 'draft' | 'submitted' | 'approved' | 'returned'

export interface TimesheetAttachment {
  id: number
  original_filename: string
  created_at: string
}

/** Pay rates in cents per hour; null = not set. */
export interface PayRates {
  hourly_rate_cents: number | null
  overtime_rate_cents: number | null
}

/** The user's admin-approved rates (used for pay) and any request still waiting for the admin. */
export interface RateStatus {
  approved: PayRates
  requested: PayRates | null
  requested_at: string | null
  /** Why the admin rejected the last request ('' if none). */
  admin_comment: string
}

/** A pending rate request, as the admin sees it. */
export interface RateRequestReview {
  user_id: number
  user_email: string
  user_name: string
  approved: PayRates
  requested: PayRates
  requested_at: string | null
}

export interface ActivityEvent {
  id: number
  user_id: number | null
  user_email: string | null
  event: string
  detail: Record<string, unknown>
  created_at: string
}

export interface ActivitySummary {
  days: number
  active_users: number
  events_by_type: Record<string, number>
  /** Oldest first, one entry per day (zero-filled). */
  by_day: { day: string; active_users: number; events: number }[]
  /** Newest first. */
  recent: ActivityEvent[]
}

/** Weekly pay; each figure is null when a rate it depends on is not set. */
export interface WeekPay {
  regular_pay_cents: number | null
  overtime_pay_cents: number | null
  total_pay_cents: number | null
}

/** One batch of days sent for approval, with hours, rates and pay as submitted. */
export interface TimesheetSubmission {
  id: number
  user_id: number
  week_start: string
  week_end: string
  first_day: string | null
  last_day: string | null
  days_worked: number
  status: TimesheetStatus
  total_minutes: number
  regular_minutes: number
  overtime_minutes: number
  /** Of total_minutes, the holiday and time-off hours (the rest is work). */
  holiday_minutes: number
  time_off_minutes: number
  hourly_rate_cents: number | null
  overtime_rate_cents: number | null
  regular_pay_cents: number | null
  overtime_pay_cents: number | null
  total_pay_cents: number | null
  submitted_at: string | null
  decided_at: string | null
  admin_comment: string
  /** Sent back: when the user acknowledged the pop-up (null = not yet). */
  acknowledged_at: string | null
  attachments: TimesheetAttachment[]
}

/** The admin's view: a submission plus who sent it. */
export interface TimesheetReview extends TimesheetSubmission {
  user_email: string
  user_name: string
  /** POs these hours take beyond their cap (single review only). Approval for pay always goes ahead. */
  po_warnings: string[]
}

export interface TimesheetWeek extends WeekPay {
  week_start: string
  week_end: string
  days: TimesheetDay[]
  total_minutes: number
  regular_minutes: number
  overtime_minutes: number
  /** null = no daily limit (overtime is weekly only: hours beyond 40 in the week). */
  daily_regular_minutes: number | null
  weekly_regular_minutes: number
  /** Logged on days not submitted yet. */
  pending_minutes: number
  /** Screenshots for the next submission. */
  pending_attachments: TimesheetAttachment[]
  /** This week's submissions, oldest first. */
  submissions: TimesheetSubmission[]
  rates: PayRates
}

/** A row of the user's history: one submission, or a week's days not submitted yet
 *  (submission_id null, status 'draft'). */
export interface TimesheetHistoryRow extends WeekPay {
  submission_id: number | null
  week_start: string
  week_end: string
  first_day: string | null
  last_day: string | null
  days_worked: number
  total_minutes: number
  regular_minutes: number
  overtime_minutes: number
  status: TimesheetStatus
}

// ---------------------------------------------------------------- website inquiries
export type InquiryKind = 'contact' | 'assessment'
export type InquiryEmailStatus = 'pending' | 'sent' | 'failed' | 'not_configured'

/** A Contact Us or Free Business Assessment submission from the public site. */
export interface InquiryIn {
  kind: InquiryKind
  topic: string
  name: string
  email: string
  phone: string
  subject: string
  company: string
  job_title: string
  industry: string
  best_day: string
  best_time: string
  message: string
  /** Hidden from people; bots that fill it are dropped. */
  website: string
}

export interface InquiryOut {
  id: number
  kind: InquiryKind
  topic: string
  name: string
  email: string
  phone: string
  subject: string
  company: string
  job_title: string
  industry: string
  best_day: string
  best_time: string
  message: string
  email_status: InquiryEmailStatus
  handled_at: string | null
  created_at: string
}

// ---------------------------------------------------------------- employee profile
/** Contact details the employee keeps up to date. */
export interface ProfilePersonalIn {
  phone: string
  address: string
  emergency_contact_name: string
  emergency_contact_phone: string
}

/** Role, responsibilities and client placement, set by admins. Dates are YYYY-MM-DD. */
export interface ProfileAssignmentIn {
  employee_code: string
  job_title: string
  department: string
  employment_type: string
  start_date: string | null
  work_location: string
  reports_to: string
  /** One responsibility per line. */
  responsibilities: string
  client_name: string
  client_project: string
  client_address: string
  client_manager_name: string
  client_manager_email: string
  client_manager_phone: string
  assignment_start: string | null
  assignment_end: string | null
}

export interface EmployeeProfileOut extends ProfilePersonalIn, ProfileAssignmentIn {
  user_id: number
  email: string
  full_name: string
  role: Role
  /** null = nothing saved yet. */
  updated_at: string | null
  /** True once profile client details were converted: the client fields are read-only, from the assignment. */
  client_from_assignment: boolean
}

// ---------------------------------------------------------------- admin email notifications
/** An admin (or the owner) and which submission emails they receive. */
export interface NotificationSettingOut {
  id: number
  email: string
  full_name: string
  role: Role
  is_active: boolean
  notify_timesheets: boolean
  notify_expenses: boolean
  notify_advances: boolean
}

export interface NotificationSettings {
  /** false = SMTP isn't set up in backend/.env, so nothing is sent yet. */
  email_configured: boolean
  admins: NotificationSettingOut[]
}

// ---------------------------------------------------------------- advances
export type AdvanceCategory = 'Salary' | 'Travel' | 'Accommodation' | 'Expenses' | 'Other'
export type AdvanceStatus = 'requested' | 'approved' | 'rejected' | 'paid' | 'settled'
export type PaymentMethod = 'Bank transfer' | 'Cash' | 'Check' | 'Other'
export type RepaymentMethod = 'Deducted from pay' | 'Bank transfer' | 'Cash' | 'Check' | 'Settled with expenses' | 'Other'

export interface AdvanceRequestIn {
  category: AdvanceCategory
  amount_cents: number
  reason: string
  /** YYYY-MM-DD, optional. */
  needed_by: string | null
}

export interface AdvancePaidIn {
  paid_on: string
  payment_method: PaymentMethod
  payment_reference: string
}

/** An admin records an advance that was already given (it starts as paid). */
export interface AdvanceRecordIn extends AdvancePaidIn {
  user_id: number
  category: AdvanceCategory
  amount_cents: number
  reason: string
}

export interface RepaymentIn {
  amount_cents: number
  repaid_on: string
  method: RepaymentMethod
  note: string
}

export interface RepaymentOut {
  id: number
  amount_cents: number
  repaid_on: string
  method: string
  note: string
  created_at: string
}

export interface AdvanceOut {
  id: number
  user_id: number
  user_email: string
  user_name: string
  category: AdvanceCategory
  amount_cents: number
  reason: string
  needed_by: string | null
  status: AdvanceStatus
  requested_at: string
  recorded_by_admin: boolean
  decided_at: string | null
  admin_comment: string
  paid_on: string | null
  payment_method: string
  payment_reference: string
  repaid_cents: number
  /** Still owed; 0 until the advance is paid out. */
  balance_cents: number
  repayments: RepaymentOut[]
}

export interface AdvanceSummary {
  paid_cents: number
  repaid_cents: number
  outstanding_cents: number
  advances: AdvanceOut[]
}

/** One item in the user's notifications feed: something they sent or started, and whose move it is. */
export interface FeedItem {
  kind: 'timesheet' | 'expenses' | 'advance' | 'pay_rates'
  key: string
  title: string
  detail: string
  status: string
  status_label: string
  next_action: 'you' | 'admin' | 'none'
  action: string
  comment: string
  /** App path where the user can act or look. */
  link: string
  happened_at: string | null
}

/** What is waiting for an admin, for the counts on the admin tabs. */
export interface PendingCounts {
  timesheets: number
  rate_requests: number
  advances_to_approve: number
  advances_to_pay: number
}

/** Book a demo or Ask us anything, from the product landing page. `website` is the honeypot. */
/** GET /api/meta: the public demo or not, and when it resets (company time). */
export interface MetaOut {
  demo: boolean
  demo_reset_time?: string | null
  demo_time_zone?: string | null
}

export interface LeadIn {
  kind: 'demo' | 'question'
  name: string
  email: string
  company: string
  consultants_placed: number | null
  question: string
  website: string
}

// ---------------------------------------------------------------- clients and assignments (Phase 2)
export type PartyType = 'client' | 'prime_vendor' | 'sub_vendor' | 'end_client_reference'

export interface PartyIn {
  name: string
  type: PartyType
  legal_name: string
  address: string
  /** The party this one works through (vendor chains). */
  parent_party_id: number | null
  /** IANA time zone for the app's daily client emails; empty or null = the company's. */
  time_zone?: string | null
}

export interface Party extends PartyIn {
  id: number
  created_at: string
}

/** How the person is engaged. Recorded only: no behaviour depends on it yet. */
export type EngagementType = 'w2' | 'c2c' | '1099'

export interface AssignmentIn {
  user_id: number
  party_id: number
  start_date: string
  /** null = ongoing. */
  end_date: string | null
  /** Required on every new or edited assignment. */
  engagement_type: EngagementType
  /** C2C only: the sub-vendor paid for the work. */
  pay_to_party_id: number | null
  /** Optional: the client's project, shown on the employee's profile. */
  project_name: string
}

/** ok, or why there is no spread: C2C (sub-vendor rate not recorded), no bill rate, no approved pay rate. */
export type SpreadStatus = 'ok' | 'c2c' | 'no_bill_rate' | 'no_pay_rate'

/** An assignment as admins see it (employees never get bill rates or the spread). */
export interface Assignment extends Omit<AssignmentIn, 'engagement_type'> {
  id: number
  user_name: string
  user_email: string
  party_name: string
  /** null = not set yet (assignments from before engagement types). */
  engagement_type: EngagementType | null
  pay_to_party_name: string
  /** Today's bill rate, cents per hour. */
  bill_rate_cents: number | null
  /** Bill rate minus the approved hourly pay rate, before employer costs. Computed, never stored. */
  spread_cents: number | null
  spread_status: SpreadStatus
}

export interface BillRateIn {
  rate_cents: number
  effective_from: string
  reason: string
}

export interface BillRateOut extends BillRateIn {
  id: number
  created_by_email: string
  created_at: string
  /** The earlier row on the same date that this one corrects. */
  replaces: number | null
  /** The rate that applies today. */
  in_force: boolean
}

// ---------------------------------------------------------------- contacts and client email (Phase 3 Step 3)
export type MessageType = 'po_request' | 'approval_request' | 'invoice_submission' | 'payment_reminder'

export interface ContactIn {
  name: string
  /** '' = not known yet: the contact can't be active until it has one. */
  email: string
  role: string
  phone: string
  can_approve: boolean
  is_escalation: boolean
  active: boolean
}

export interface ContactOut extends Omit<ContactIn, 'email'> {
  id: number
  party_id: number
  /** null = no email yet ("needs an email"). */
  email: string | null
}

/** Contact ids on the To and CC lines. */
export interface RecipientLine {
  to: number[]
  cc: number[]
}

export interface RecipientDefaultsIn {
  defaults: Partial<Record<MessageType, RecipientLine>>
}

export interface RecipientDefaultsOut extends RecipientDefaultsIn {
  /** Staff copied in BCC on every client-facing email. */
  internal_bcc: string[]
}

export interface InternalBccIn {
  emails: string[]
}

export interface ClientEmailCreate {
  message_type: MessageType
  subject: string
  body: string
}

export interface ClientEmailEdit {
  to: string[]
  cc: string[]
  bcc: string[]
  subject: string
  body: string
}

export interface ClientEmailOut extends ClientEmailEdit {
  id: number
  party_id: number
  /** combined: the app's daily email gathering several waiting items for one contact. */
  message_type: MessageType | 'combined'
  status: 'draft' | 'sent'
  /** A file it carries (an invoice's PDF, as submitted); empty = none. */
  attachment_name: string
  created_by_email: string
  sent_by_email: string
  created_at: string
  sent_at: string | null
  /** Only right after a person sends a chasing email that puts a contact at or over the weekly
   *  limit: it went out anyway, and agents pause for that contact this week. */
  limit_note?: string
}

export interface ProfileClientParty {
  name: string
  address: string
  /** false = a client with this name already exists. */
  new: boolean
  /** A new one: existing clients with a very similar name (a warning; only an exact name is merged). */
  looks_like: string[]
}

export interface ProfileClientContact {
  party_name: string
  name: string
  email: string | null
  phone: string
  new: boolean
  needs_email: boolean
  sets_can_approve: boolean
}

export interface ProfileClientAssignment {
  user_id: number
  user_name: string
  party_name: string
  start_date: string
  end_date: string | null
  project_name: string
}

export interface ProfileClientsPreview {
  /** Set = already converted (the helper runs once). */
  converted_at: string | null
  parties: ProfileClientParty[]
  contacts: ProfileClientContact[]
  assignments: ProfileClientAssignment[]
  skipped: { user_name: string, reason: string }[]
  preview_token: string
}

export interface ProfileClientsResult {
  converted_at: string
  parties_created: number
  contacts_created: number
  contacts_marked_can_approve: number
  assignments_created: number
}

// ---------------------------------------------------------------- bulk import (Phase 3 Step 10)
export interface ImportIssue {
  /** "Clients" | "Contacts" | "Assignments" | "POs", or "" for the workbook itself. */
  sheet: string
  row: number | null
  column: string
  message: string
}

export interface ImportCounts {
  clients: number
  contacts: number
  recipient_defaults: number
  assignments: number
  bill_rates: number
  pos: number
}

export interface ImportCreated {
  sheet: string
  row: number
  label: string
}

export interface ImportPreview {
  counts: ImportCounts
  created: ImportCreated[]
  errors: ImportIssue[]
  warnings: ImportIssue[]
  /** "" while there are errors. */
  preview_token: string
}

export interface ImportResult {
  counts: ImportCounts
}

// ---------------------------------------------------------------- reminder times (Phase 3 Step 11)
export type DayCode = 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun'

/** When the company's reminder emails go out, in its time zone. No days = not sent. */
export interface ReminderTimesIn {
  timesheet_reminder_days: DayCode[]
  timesheet_reminder_hour: number
  admin_digest_days: DayCode[]
  admin_digest_hour: number
  /** The app's own client emails: once a day at this hour, in each client's time zone. */
  client_send_hour?: number
  /** Saturday and Sunday are skipped (off by default: weekends allowed). */
  client_weekdays_only?: boolean
}

export interface ReminderTimesOut {
  timesheet_reminder_days: DayCode[]
  timesheet_reminder_hour: number
  admin_digest_days: DayCode[]
  admin_digest_hour: number
  client_send_hour: number
  client_weekdays_only: boolean
  /** Read-only here: only the owner changes it (Company page). */
  time_zone: string
}

/** A client email the app sends by itself, waiting for the client's daily send. */
export interface WaitingEmailOut {
  id: number
  party_id: number
  source: 'automatic' | 'agent'
  message_type: string
  description: string
  /** Names; "(escalation)" after a contact copied in. */
  recipients: string[]
  status: 'waiting' | 'sent' | 'dropped' | 'cancelled'
  /** Why it waits (a contact at the limit), or why it ended. */
  reason: string
  created_at: string
  sends_at: string | null
  proposal_id: number | null
  closed_at: string | null
  closed_by_email: string
}

// ---------------------------------------------------------------- purchase orders (Phase 3 Step 4)
export type CapType = 'hours' | 'amount' | 'both'

/** An amendment: cap up or down (never below what is used), end date, net terms. */
export interface PoAmendIn {
  cap_minutes: number | null
  cap_cents: number | null
  end_date: string
  /** As printed on the PO; null = not printed. */
  net_terms_days: number | null
  reason: string
}

export interface PoIn extends PoAmendIn {
  party_id: number
  number: string
  cap_type: CapType
  start_date: string
  /** As printed on the PO; a reference only. */
  rate_cents: number | null
  assignment_ids: number[]
}

export interface PoUsage {
  used_minutes: number
  used_cents: number
  /** Beyond the cap: held or blocked (over_label). */
  over_minutes: number
  over_cents: number
}

export interface PoOut extends PoUsage {
  id: number
  party_id: number
  party_name: string
  number: string
  status: 'open' | 'closed'
  version: number
  cap_type: CapType
  cap_minutes: number | null
  cap_cents: number | null
  start_date: string
  end_date: string
  net_terms_days: number | null
  rate_cents: number | null
  assignment_ids: number[]
  over_label: 'held' | 'blocked'
  unpriced_minutes: number
  open_flags: number
}

export interface PoVersionOut {
  version: number
  cap_type: CapType
  cap_minutes: number | null
  cap_cents: number | null
  start_date: string
  end_date: string
  net_terms_days: number | null
  rate_cents: number | null
  reason: string
  created_by_email: string
  created_at: string
  has_document: boolean
}

export interface PoAssignmentOut extends PoUsage {
  assignment_id: number
  user_name: string
  start_date: string
  end_date: string | null
  bill_rate_cents: number | null
}

export interface PoFlagOut {
  kind: 'terms' | 'rate'
  assignment_id: number | null
  label: string
  po_value: number
  other_value: number
  resolved: boolean
  note: string
  resolved_by_email: string
}

export interface PoDetailOut extends PoOut {
  versions: PoVersionOut[]
  assignments: PoAssignmentOut[]
  over_days: { work_date: string, assignment_id: number, user_name: string, minutes: number, cents: number }[]
  flags: PoFlagOut[]
}

// ---------------------------------------------------------------- client approvals (Phase 3 Step 5)
export type ApprovalChannel = 'email' | 'signed_timesheet' | 'portal'
export type ApprovalStatus = 'requested' | 'reminded' | 'received' | 'confirmed' | 'disputed' | 'withdrawn'

export interface ClientApprovalRequestIn {
  assignment_id: number
  start_date: string
  end_date: string
  /** null = the client's approval_channel policy (email if unset). */
  channel: ApprovalChannel | null
}

export interface ClientApprovalReceivedIn {
  regular_minutes: number
  overtime_minutes: number
  approver_contact_id: number
  note: string
}

export interface ApprovalDayOut {
  work_date: string
  regular_minutes: number
  overtime_minutes: number
}

export interface ApprovalEvidenceOut {
  id: number
  filename: string
  mime_type: string
  uploaded_by_email: string
  created_at: string
}

export interface ClientApprovalOut {
  id: number
  assignment_id: number
  user_name: string
  party_id: number
  party_name: string
  start_date: string
  end_date: string
  channel: ApprovalChannel
  status: ApprovalStatus
  /** As shown to the client when requested. */
  internal_regular_minutes: number
  internal_overtime_minutes: number
  /** Internally approved now. */
  current_regular_minutes: number
  current_overtime_minutes: number
  client_regular_minutes: number | null
  client_overtime_minutes: number | null
  approver_name: string
  approver_email: string
  note: string
  reminders_sent: number
  requested_by_email: string
  requested_at: string
  received_at: string | null
  confirmed_at: string | null
  confirmed_by_email: string
  /** Why it can't be confirmed (or no longer counts). */
  problems: string[]
  days: ApprovalDayOut[]
  evidence: ApprovalEvidenceOut[]
}

export interface ApprovalToRequestOut {
  assignment_id: number
  user_name: string
  party_name: string
  start_date: string
  end_date: string
  regular_minutes: number
  overtime_minutes: number
  channel: ApprovalChannel
}

export interface PublicApprovalOut {
  company_name: string
  person_name: string
  client_name: string
  start_date: string
  end_date: string
  days: ApprovalDayOut[]
  regular_minutes: number
  overtime_minutes: number
  po_numbers: string[]
  requested_by: string
  expires_at: string
  state: 'open' | 'approved' | 'changes_requested' | 'used' | 'expired'
}

// ---------------------------------------------------------------- policies (Phase 2)
export type PolicyScope = 'company' | 'party' | 'assignment'
export type PolicySource = 'default' | PolicyScope

/** One field of the policy registry (backend app/policy/fields.py). */
export interface PolicyField {
  name: string
  group: string
  group_label: string
  label: string
  kind: 'int' | 'bool' | 'choice' | 'date' | 'decimal' | 'money' | 'text' | 'text_list' | 'choice_list' | 'int_list'
    | 'autonomy' | 'number_format' | 'currency'
  default: unknown
  levels: PolicyScope[]
  choices: string[]
  nullable: boolean
  minimum: string | null
  maximum: string | null
  help: string
  /** Non-empty = retired (why): can't be set, hidden from the editor, still shown in history. */
  retired: string
}

export interface PolicyValue {
  name: string
  value: unknown
  /** Where the value comes from. */
  source: PolicySource
}

export interface PolicyVersion {
  id: number
  version: number
  effective_from: string
  /** Only the fields set at this level. */
  values: Record<string, unknown>
  reason: string
  created_by_email: string
  created_at: string
  status: 'in_force' | 'scheduled' | 'past' | 'replaced'
  replaced_by_version: number | null
}

export interface PolicyDetail {
  scope: PolicyScope
  scope_id: number | null
  label: string
  today: string
  as_of: string
  values: PolicyValue[]
  version_ids: Record<string, number | null>
  /** Newest first. */
  versions: PolicyVersion[]
  can_edit: boolean
}

export interface PolicyScopeSummary {
  scope: PolicyScope
  scope_id: number | null
  label: string
  summary: string
  version: number | null
  scheduled_from: string | null
}

export interface PolicyPartySummary extends PolicyScopeSummary {
  assignments: PolicyScopeSummary[]
}

export interface PolicyScopes {
  company: PolicyScopeSummary
  parties: PolicyPartySummary[]
}

/** A change = the version in force on effective_from + `changes`, minus the `reset` fields. */
export interface PolicyChangeIn {
  effective_from: string
  changes: Record<string, unknown>
  reset: string[]
}

export interface PolicyVersionIn extends PolicyChangeIn {
  reason: string
  /** From the preview: the save is refused (409) if any level feeding it changed since. */
  preview_token: number | null
}

export interface PolicyChangeLine {
  name: string
  label: string
  before: unknown
  after: unknown
  before_source: PolicySource
  after_source: PolicySource
}

export interface PolicyItemChange {
  field: 'deadline' | 'voids' | 'due' | 'aging' | 'regular' | 'overtime' | 'holiday' | 'time_off'
  label: string
  kind: 'date' | 'due' | 'days' | 'minutes' | 'bool'
  before: string | number | boolean | null
  after: string | number | boolean | null
}

export interface PolicyOpenItem {
  assignment_id: number
  person: string
  client: string
  period_start: string
  period_end: string
  approximate: boolean
  changes: PolicyItemChange[]
}

export interface PolicyPeriodChange {
  assignment_id: number
  person: string
  client: string
  approximate: boolean
  before: string[]
  after: string[]
}

export interface BillableHours {
  regular_minutes: number
  overtime_minutes: number
  holiday_minutes: number
  time_off_minutes: number
}

/** The dry run: nothing is saved. */
export interface PolicyPreview {
  scope: PolicyScope
  scope_id: number | null
  label: string
  effective_from: string
  evaluated_on: string
  due_date_label: string
  preview_token: number
  replaces: number[]
  changes: PolicyChangeLine[]
  open_items: number
  affected_items: number
  approximate_items: number
  items: PolicyOpenItem[]
  period_changes: PolicyPeriodChange[]
  hours_before: BillableHours
  hours_after: BillableHours
  notes: string[]
}

// ---------------------------------------------------------------- invoices (Phase 3 Step 7)
/** An ended billing period of a client with something left to bill. */
export interface PeriodToBuildOut {
  party_id: number
  client_name: string
  period_start: string
  period_end: string
  minutes: number
  /** Whose work it is, by name. */
  people: string[]
  amount_cents: number
  expense_cents: number
  /** Every day approved and, where required, client-confirmed. */
  complete: boolean
  missing: string[]
}

export interface InvoiceBuildIn {
  party_id: number
  period_start: string
  partial: boolean
  reason: string
}

export type InvoiceStatus = 'draft' | 'ready' | 'submitted' | 'accepted' | 'paid' | 'void'
/** status, plus what is computed: blocked (a draft failing a check), overdue, expired. */
export type InvoiceDisplayStatus = InvoiceStatus | 'blocked' | 'partially_paid' | 'overdue' | 'expired'

export interface InvoiceOut {
  id: number
  number: string | null
  party_id: number
  client_name: string
  purchase_order_id: number | null
  po_number: string
  period_start: string
  period_end: string
  status: InvoiceStatus
  display_status: InvoiceDisplayStatus
  total_cents: number
  held_cents: number
  currency: string
  invoice_date: string | null
  due_date: string | null
  /** The client received it ("from receipt" terms: sets the due date). */
  received_on: string | null
  /** When its client's submission window closed before it was submitted (kept once voided). */
  expired_at: string | null
  /** That day, in the company's time zone. */
  expired_on: string | null
  /** The consultants on its lines, by name. */
  people: string[]
  /** Confirmed payments allocated to it. */
  paid_cents: number
  balance_cents: number
  submission_deadline: string | null
  supplements_invoice_id: number | null
  partial: boolean
  partial_reason: string
  prepared_by_email: string
  /** Why it can't be Ready (open invoices only). */
  problems: string[]
}

export interface InvoiceLineOut {
  id: number
  /** regular, overtime, … or expense. */
  kind: string
  assignment_id: number
  description: string
  minutes: number
  /** Per hour, exact; null = no bill rate (or an expense). */
  rate_cents: string | null
  amount_cents: number
  /** Above the PO cap: shown, not billed. */
  held: boolean
  receipt_id: number | null
  receipt_user_id: number | null
  cost_cents: number
  markup_pct: string
}

export interface InvoiceSubmissionOut {
  attempt: number
  number: string
  invoice_date: string
  due_date: string | null
  total_cents: number
  channel: 'email' | 'portal'
  reference: string
  submitted_by_email: string
  submitted_at: string
  has_pdf: boolean
  email_draft_id: number | null
  bank_confirmed: boolean
  outcome: '' | 'accepted' | 'rejected'
  reason: string
  number_voided: boolean
  decided_by_email: string
  decided_at: string | null
}

export interface InvoiceEventOut {
  at: string
  actor_email: string
  text: string
}

export interface InvoiceDetailOut extends InvoiceOut {
  lines: InvoiceLineOut[]
  rules: string[]
  submissions: InvoiceSubmissionOut[]
  /** Newest first. */
  events: InvoiceEventOut[]
  default_channel: string
  /** Bank details changed since this client's last confirmed invoice: tick "Confirm" at Submit. */
  bank_confirmation_needed: boolean
  bank_changed_on: string | null
  /** The due date waits for the day the client receives it. */
  terms_from_receipt: boolean
  payments: InvoicePaymentOut[]
  /** Newest first. */
  reminders: PaymentReminderOut[]
  /** Why a payment reminder can't be drafted now ("" = it can). */
  reminder_block: string
}

// ---------------------------------------------------------------- payments and aging (Phase 3 Step 8)
export type InvoicePaymentState = 'counted' | 'awaiting_check' | 'removal_requested' | 'void_requested' | 'removed' | 'void'

export interface InvoicePaymentOut {
  payment_id: number
  allocation_id: number
  received_on: string
  method: ClientPaymentMethod
  reference: string
  amount_cents: number
  state: InvoicePaymentState
}

export interface PaymentReminderOut {
  email_id: number
  status: 'draft' | 'sent'
  to: string[]
  cc: string[]
  created_by_email: string
  sent_by_email: string
  sent_at: string | null
  /** A reply from the client was recorded on it. */
  replied: boolean
  /** The payment date promised in the latest reply, if any. */
  promised_on: string | null
}

export type ClientPaymentMethod = 'ach' | 'wire' | 'check' | 'card' | 'other'

export interface AllocationIn {
  invoice_id: number
  amount_cents: number
}

export interface PaymentIn {
  party_id: number
  received_on: string
  amount_cents: number
  /** null: the client's currency. */
  currency: string | null
  method: ClientPaymentMethod
  reference: string
  note: string
  allocations: AllocationIn[]
  /** A void payment this one records again. */
  replaces_payment_id: number | null
}

export interface AllocationOut {
  id: number
  invoice_id: number
  invoice_number: string | null
  amount_cents: number
  status: 'pending' | 'active' | 'removed'
  /** Waiting for the second person's check. */
  removal_requested: boolean
  removal_reason: string
  created_by_email: string
  created_at: string
  removed_by_email: string
  removed_at: string | null
}

export interface PaymentOut {
  id: number
  party_id: number
  client_name: string
  received_on: string
  amount_cents: number
  currency: string
  method: ClientPaymentMethod
  reference: string
  note: string
  status: 'awaiting_check' | 'confirmed' | 'void'
  void_requested: boolean
  void_reason: string
  void_requested_by_email: string
  replaces_payment_id: number | null
  replaced_by_ids: number[]
  recorded_by_email: string
  recorded_at: string
  confirmed_by_email: string
  confirmed_at: string | null
  voided_by_email: string
  voided_at: string | null
  allocated_cents: number
  /** Left to allocate (0 for a void payment). */
  unapplied_cents: number
  allocations: AllocationOut[]
  /** What waits for the second person's check, in plain words. */
  waiting_for_check: string[]
  /** The viewer may confirm it: someone else asked for all of it. */
  can_check: boolean
}

export interface AgingRowOut {
  /** null: every client. */
  party_id: number | null
  client_name: string
  currency: string
  /** Per bucket, in the order of AgingOut.labels. */
  cents: number[]
  total_cents: number
  /** Unbilled aging: hours not on a sent invoice. */
  minutes: number
  /** Unbilled aging: of the total, above a PO cap. */
  held_cents: number
}

export interface AgingOut {
  as_of: string
  labels: string[]
  rows: AgingRowOut[]
  /** One per currency. */
  totals: AgingRowOut[]
}

export interface InvoiceSubmitIn {
  channel: 'email' | 'portal'
  reference: string
  confirm_bank_details: boolean
  email_draft: boolean
}

export interface CompanyBillingIn {
  legal_name: string
  address: string
  second_person_check: boolean
}

export interface CompanyBillingOut extends CompanyBillingIn {
  has_bank_details: boolean
  /** The only digits of the account number the app shows. */
  bank_last4: string
  bank_changed_at: string | null
  bank_changed_by_email: string
}

export interface BankDetailsIn {
  password: string
  account_name: string
  bank_name: string
  account_number: string
  routing_number: string
  swift: string
  bank_address: string
}

// ---------------------------------------------------------------- agent suggestions (Phase 6 Step 7)
export type ProposalStatusName = 'proposed' | 'accepted' | 'edited' | 'rejected' | 'expired' | 'failed' | 'closed'

export interface ProposalRecipientOut {
  contact_id: number
  name: string
  email: string
}

/** One placeholder: where its value comes from and what it reads as (counted ones: as of today). */
export interface ProposalFactOut {
  name: string
  tool: string
  path: string
  format: string
  value: unknown
  shown_as: string
}

export interface AgentProposalOut {
  id: number
  run_id: string
  agent: string
  action: 'internal_flag' | 'client_email' | 'staff_reminder'
  message_type: string
  target_kind: string
  target_id: number
  party_id: number | null
  recipients: ProposalRecipientOut[]
  subject: string
  body: string
  draft_subject: string
  draft_body: string
  facts: ProposalFactOut[]
  evidence: Record<string, unknown>[]
  status: ProposalStatusName
  proposed_at: string
  expires_at: string | null
  decided_at: string | null
  decided_by_email: string
  decision_reason: string
  edited: boolean
  applied_at: string | null
  error: string
  read_untrusted: boolean
  /** Why the text is the app's fixed sentence ('' = the AI wrote it). */
  standard_wording: string
  /** The client it is about (a PO: the client the PO is for). */
  client_name: string
  sends_at: string | null
}

/** About today's runs of an agent, shown above its suggestions. */
export interface AgentNoteOut {
  kind: 'cap_reached' | 'time_limit_reached' | 'run_failed' | 'fact_changed_outside_app'
  count: number
  at: string
}
