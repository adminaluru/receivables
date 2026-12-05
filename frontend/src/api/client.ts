// Single HTTP client: attaches the bearer token, applies a timeout, and turns
// FastAPI error bodies into readable messages. All API calls go through here.
import type {
  AccountCreate,
  AgentNoteOut,
  AgentProposalOut,
  AccountListItem,
  AccountWithPassword,
  AdvanceOut,
  AdvancePaidIn,
  AdvanceRecordIn,
  AdvanceRequestIn,
  AdvanceSummary,
  ActivitySummary,
  Assignment,
  AssignmentIn,
  AuditEntry,
  ApprovalStatus,
  ApprovalToRequestOut,
  BillRateIn,
  BankDetailsIn,
  BillableExpenseOut,
  BillRateOut,
  ClientApprovalOut,
  ClientApprovalReceivedIn,
  ClientApprovalRequestIn,
  ClientEmailCreate,
  ClientEmailEdit,
  ClientEmailOut,
  WaitingEmailOut,
  ContactIn,
  ContactOut,
  InternalBccIn,
  CompanyBillingIn,
  CompanyBillingOut,
  CompanyBrief,
  CompanySettingsIn,
  InvoiceBuildIn,
  InvoiceDetailOut,
  InvoiceOut,
  InvoiceSubmitIn,
  PeriodToBuildOut,
  AgingOut,
  AllocationIn,
  PaymentIn,
  PaymentOut,
  EmployeeProfileOut,
  ExpenseBillingOption,
  ExpenseTagIn,
  FeedItem,
  PendingCounts,
  InquiryIn,
  LeadIn,
  MetaOut,
  InquiryOut,
  MeOut,
  MonthlyOverview,
  MyAssignmentOut,
  NewAdminAlert,
  NotificationSettingOut,
  NotificationSettings,
  Party,
  PartyIn,
  PayRates,
  PolicyChangeIn,
  PolicyDetail,
  PolicyField,
  PolicyPreview,
  PolicyScope,
  PolicyScopes,
  PolicyVersionIn,
  ProfileAssignmentIn,
  PoAmendIn,
  PublicApprovalOut,
  PoDetailOut,
  PoIn,
  PoOut,
  ProfileClientsPreview,
  ProfileClientsResult,
  ImportPreview,
  ImportResult,
  RecipientDefaultsIn,
  RecipientDefaultsOut,
  ProfilePersonalIn,
  RateRequestReview,
  RateStatus,
  ReceiptBillingOut,
  ReceiptConfirm,
  ReceiptOut,
  ReminderTimesIn,
  ReminderTimesOut,
  RepaymentIn,
  SubmitWeekResult,
  TimeEntryAdminOut,
  TimeEntryEdit,
  TimesheetHistoryRow,
  TimesheetReview,
  TimesheetStatus,
  TimesheetSubmission,
  TimesheetWeek,
  TimesheetWeekIn,
  TokenResponse,
  UnassignedEntryOut,
  UploadAccepted,
  UserOut,
  WeeklyReport,
} from './types'

const TOKEN_KEY = 'receipt_app_token'
const DEFAULT_TIMEOUT_MS = 30_000

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? ''
).trim().replace(/\/+$/, '')

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// sessionStorage: the login ends when the browser tab closes.
export const tokenStore = {
  get: (): string | null => {
    try {
      return sessionStorage.getItem(TOKEN_KEY)
    } catch {
      return null
    }
  },
  set: (token: string) => {
    try {
      sessionStorage.setItem(TOKEN_KEY, token)
    } catch {
      /* storage blocked: token lives only in memory for this page */
    }
  },
  clear: () => {
    try {
      sessionStorage.removeItem(TOKEN_KEY)
    } catch {
      /* nothing to clear */
    }
  },
}

let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        // Pydantic prefixes custom rule messages with "Value error, "; people only need the rule.
        .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : String(d)))
        .map((m) => m.replace(/^Value error, /, ''))
        .join('; ')
    }
  }
  return fallback
}

async function request<T>(path: string, init: RequestInit = {}, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const headers = new Headers(init.headers)
  const token = tokenStore.get()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData)) headers.set('Content-Type', 'application/json')

 let res: Response
try {
  res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    signal: controller.signal,
  })
} catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new ApiError(0, 'The server took too long to respond.')
    }
    throw new ApiError(0, 'Cannot reach the server. Is the backend running?')
  } finally {
    clearTimeout(timer)
  }

  if (res.status === 401 && token) onUnauthorized()
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw new ApiError(res.status, errorMessage(body, `Request failed (${res.status})`))
  }
  if (res.status === 204) return undefined as T
  const type = res.headers.get('content-type') ?? ''
  return (type.includes('application/json') ? res.json() : res.blob()) as Promise<T>
}

const json = (body: unknown) => JSON.stringify(body)
const weekParam = (day?: string) => (day ? `?day=${encodeURIComponent(day)}` : '')
const statusParam = (status?: string) => (status ? `?status_filter=${status}` : '')

/** "company", "parties/3" or "assignments/7". */
export const api = {
  // auth
  login: (email: string, password: string) =>
    request<TokenResponse>('/api/auth/login', { method: 'POST', body: json({ email, password }) }),
  me: () => request<MeOut>('/api/auth/me'),
  /** Changing the password signs out every other device; the server returns a new token that
   *  keeps this one signed in, so it replaces the old (now invalid) token here. */
  changePassword: async (current_password: string, new_password: string) => {
    const tok = await request<TokenResponse>('/api/auth/change-password',
      { method: 'POST', body: json({ current_password, new_password }) })
    tokenStore.set(tok.access_token)
  },

  // receipts (role=user)
  uploadReceipt: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<UploadAccepted>('/api/receipts', { method: 'POST', body: form }, 120_000)
  },
  listReceipts: () => request<ReceiptOut[]>('/api/receipts'),
  getReceipt: (id: number) => request<ReceiptOut>(`/api/receipts/${id}`),
  receiptImage: (id: number) => request<Blob>(`/api/receipts/${id}/image`),
  confirmReceipt: (id: number, data: ReceiptConfirm) =>
    request<ReceiptOut>(`/api/receipts/${id}/confirm`, { method: 'POST', body: json(data) }),
  /** The user's assignments active on the date, with what each client pays for (pre-fills the tag). */
  expenseBillingOptions: (receiptDate: string) =>
    request<ExpenseBillingOption[]>(`/api/receipts/billing-options?receipt_date=${encodeURIComponent(receiptDate)}`),
  retryReceipt: (id: number) => request<UploadAccepted>(`/api/receipts/${id}/retry`, { method: 'POST' }),
  deleteReceipt: (id: number) => request<void>(`/api/receipts/${id}`, { method: 'DELETE' }),
  submitReceiptWeek: (week_start: string) =>
    request<SubmitWeekResult>('/api/receipts/submit', { method: 'POST', body: json({ week_start }) }),

  // own reports
  myWeeklyReport: (day?: string) => request<WeeklyReport>(`/api/reports/weekly${weekParam(day)}`),
  myMonthlyOverview: (day?: string) => request<MonthlyOverview>(`/api/overview/monthly${weekParam(day)}`),

  // own timesheets
  myTimesheet: (day?: string) => request<TimesheetWeek>(`/api/timesheets/weekly${weekParam(day)}`),
  saveTimesheet: (week: TimesheetWeekIn) =>
    request<TimesheetWeek>('/api/timesheets/weekly', { method: 'PUT', body: json(week) }),
  myTimesheetHistory: () => request<TimesheetHistoryRow[]>('/api/timesheets/history'),
  /** The user's own assignments (client and dates), for picking the client on a timesheet line. */
  myAssignments: () => request<MyAssignmentOut[]>('/api/me/assignments'),
  /** Everything the user sent or started, with its status and whose move it is. Newest first. */
  myFeed: () => request<FeedItem[]>('/api/feed'),
  /** Sent-back submissions the user hasn't acknowledged yet (shown as a pop-up). */
  myUnacknowledgedReturns: () => request<TimesheetSubmission[]>('/api/timesheets/returned'),
  acknowledgeReturn: (submissionId: number) =>
    request<TimesheetSubmission>(`/api/timesheets/submissions/${submissionId}/acknowledge`, { method: 'POST' }),
  myRates: () => request<RateStatus>('/api/timesheets/rates'),
  /** Ask for new rates; they are used for pay only after the admin approves them. */
  requestRates: (rates: PayRates) => request<RateStatus>('/api/timesheets/rates', { method: 'PUT', body: json(rates) }),
  cancelRateRequest: () => request<RateStatus>('/api/timesheets/rates/request', { method: 'DELETE' }),
  addTimesheetScreenshot: (weekStart: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<TimesheetWeek>(`/api/timesheets/${weekStart}/attachments`, { method: 'POST', body: form }, 120_000)
  },
  removeTimesheetScreenshot: (weekStart: string, id: number) =>
    request<TimesheetWeek>(`/api/timesheets/${weekStart}/attachments/${id}`, { method: 'DELETE' }),
  timesheetScreenshot: (weekStart: string, id: number) =>
    request<Blob>(`/api/timesheets/${weekStart}/attachments/${id}`),
  submitTimesheet: (weekStart: string) =>
    request<TimesheetWeek>(`/api/timesheets/${weekStart}/submit`, { method: 'POST' }),

  // admin
  listUsers: () => request<UserOut[]>('/api/admin/users'),
  /** Owner first. Only the owner sees the owner's account status. */
  listAdmins: () => request<AccountListItem[]>('/api/admin/admins'),
  /** What waits for an admin: for the Approvals and Advances tab counts. */
  adminPending: () => request<PendingCounts>('/api/admin/pending'),
  /** Temporary passwords are system-generated and come back ONCE, in this response. */
  createUser: (body: AccountCreate) =>
    request<AccountWithPassword>('/api/admin/users', { method: 'POST', body: json(body) }),
  createAdmin: (body: AccountCreate) =>
    request<AccountWithPassword>('/api/admin/admins', { method: 'POST', body: json(body) }),
  /** Edit name and/or email (works for users and admins; never the owner). */
  updateAccount: (id: number, changes: { email?: string; full_name?: string }) =>
    request<UserOut>(`/api/admin/users/${id}`, { method: 'PATCH', body: json(changes) }),
  setUserActive: (id: number, is_active: boolean) =>
    request<UserOut>(`/api/admin/users/${id}/active`, { method: 'PATCH', body: json({ is_active }) }),
  resetUserPassword: (id: number) =>
    request<AccountWithPassword>(`/api/admin/users/${id}/reset-password`, { method: 'POST' }),
  /** Owner only; the account must be deactivated and its email typed to confirm. */
  deleteAccount: (id: number, confirm_email: string) =>
    request<void>(`/api/admin/users/${id}`, { method: 'DELETE', body: json({ confirm_email }) }),
  auditTrail: (limit = 200) => request<AuditEntry[]>(`/api/admin/audit?limit=${limit}`),
  newAdminAlerts: () => request<NewAdminAlert[]>('/api/admin/audit/new-admins'),
  userWeeklyReport: (id: number, day?: string) =>
    request<WeeklyReport>(`/api/admin/users/${id}/reports/weekly${weekParam(day)}`),
  userMonthlyOverview: (id: number, day?: string) =>
    request<MonthlyOverview>(`/api/admin/users/${id}/overview/monthly${weekParam(day)}`),
  // admin: submitted receipts (read-only)
  userSubmittedReceipts: (id: number, weekStart: string) =>
    request<ReceiptOut[]>(`/api/admin/users/${id}/receipts?week_start=${encodeURIComponent(weekStart)}`),
  userSubmittedReceipt: (id: number, receiptId: number) =>
    request<ReceiptOut>(`/api/admin/users/${id}/receipts/${receiptId}`),
  userReceiptImage: (id: number, receiptId: number) =>
    request<Blob>(`/api/admin/users/${id}/receipts/${receiptId}/image`),
  userReceiptBilling: (id: number, receiptId: number) =>
    request<ReceiptBillingOut>(`/api/admin/users/${id}/receipts/${receiptId}/billing`),
  setUserReceiptBilling: (id: number, receiptId: number, body: ExpenseTagIn) =>
    request<ReceiptBillingOut>(`/api/admin/users/${id}/receipts/${receiptId}/billing`, { method: 'PUT', body: json(body) }),
  billableExpenses: () => request<BillableExpenseOut[]>('/api/admin/billable-expenses'),
  // admin: invoices (Phase 3 Step 7)
  periodsToBuild: () => request<PeriodToBuildOut[]>('/api/admin/invoices/to-build'),
  buildInvoices: (body: InvoiceBuildIn) =>
    request<InvoiceOut[]>('/api/admin/invoices/build', { method: 'POST', body: json(body) }, 60_000),
  invoices: () => request<InvoiceOut[]>('/api/admin/invoices'),
  invoice: (id: number) => request<InvoiceDetailOut>(`/api/admin/invoices/${id}`),
  markInvoiceReady: (id: number) => request<InvoiceDetailOut>(`/api/admin/invoices/${id}/ready`, { method: 'POST' }),
  submitInvoice: (id: number, body: InvoiceSubmitIn) =>
    request<InvoiceDetailOut>(`/api/admin/invoices/${id}/submit`, { method: 'POST', body: json(body) }, 60_000),
  acceptInvoice: (id: number) => request<InvoiceDetailOut>(`/api/admin/invoices/${id}/accept`, { method: 'POST' }),
  rejectInvoice: (id: number, reason: string) =>
    request<InvoiceDetailOut>(`/api/admin/invoices/${id}/reject`, { method: 'POST', body: json({ reason }) }),
  voidInvoice: (id: number, reason: string) =>
    request<InvoiceDetailOut>(`/api/admin/invoices/${id}/void`, { method: 'POST', body: json({ reason }) }),
  /** The PDF exactly as submitted (attempt 1, 2, …). */
  invoicePdf: (id: number, attempt: number) => request<Blob>(`/api/admin/invoices/${id}/submissions/${attempt}/pdf`),
  invoiceLineReceipt: (id: number, lineId: number) => request<Blob>(`/api/admin/invoices/${id}/lines/${lineId}/receipt`),
  recordReceiptDate: (id: number, received_on: string, reason = '') =>
    request<InvoiceDetailOut>(`/api/admin/invoices/${id}/receipt-date`, { method: 'POST', body: json({ received_on, reason }) }),
  /** A payment reminder draft for an overdue invoice (an unsent one is reused). */
  paymentReminder: (id: number) => request<ClientEmailOut>(`/api/admin/invoices/${id}/payment-reminder`, { method: 'POST' }),
  reminderReply: (id: number, emailId: number, note: string, promisedOn: string | null = null) =>
    request<InvoiceDetailOut>(`/api/admin/invoices/${id}/payment-reminders/${emailId}/reply`, {
      method: 'POST', body: json({ note, promised_on: promisedOn }),
    }),
  // admin: payments and aging (Phase 3 Step 8)
  payments: () => request<PaymentOut[]>('/api/admin/payments'),
  payment: (id: number) => request<PaymentOut>(`/api/admin/payments/${id}`),
  recordPayment: (body: PaymentIn) => request<PaymentOut>('/api/admin/payments', { method: 'POST', body: json(body) }),
  allocatePayment: (id: number, allocations: AllocationIn[]) =>
    request<PaymentOut>(`/api/admin/payments/${id}/allocations`, { method: 'POST', body: json({ allocations }) }),
  removeAllocation: (id: number, allocationId: number, reason: string) =>
    request<PaymentOut>(`/api/admin/payments/${id}/allocations/${allocationId}/remove`, { method: 'POST', body: json({ reason }) }),
  voidPayment: (id: number, reason: string) =>
    request<PaymentOut>(`/api/admin/payments/${id}/void`, { method: 'POST', body: json({ reason }) }),
  confirmPayment: (id: number) => request<PaymentOut>(`/api/admin/payments/${id}/confirm`, { method: 'POST' }),
  declinePayment: (id: number, reason: string) =>
    request<PaymentOut>(`/api/admin/payments/${id}/decline`, { method: 'POST', body: json({ reason }) }),
  receivablesAging: () => request<AgingOut>('/api/admin/aging/receivables'),
  unbilledAging: () => request<AgingOut>('/api/admin/aging/unbilled'),
  // admin: pay-rate requests
  rateRequests: () => request<RateRequestReview[]>('/api/admin/rate-requests'),
  /** Send the rates the admin was shown; the server refuses (409) if the user changed them since. */
  approveRates: (userId: number, seen: PayRates) =>
    request<RateStatus>(`/api/admin/users/${userId}/rates/approve`, { method: 'POST', body: json(seen) }),
  rejectRates: (userId: number, comment: string) =>
    request<RateStatus>(`/api/admin/users/${userId}/rates/reject`, { method: 'POST', body: json({ comment }) }),
  // the employee's own advances
  myAdvances: () => request<AdvanceSummary>('/api/advances'),
  requestAdvance: (body: AdvanceRequestIn) => request<AdvanceOut>('/api/advances', { method: 'POST', body: json(body) }),
  cancelAdvance: (id: number) => request<void>(`/api/advances/${id}`, { method: 'DELETE' }),
  // admin: advances
  advances: (status: string = 'all', userId?: number) =>
    request<AdvanceOut[]>(`/api/admin/advances?status_filter=${status}${userId ? `&user_id=${userId}` : ''}`),
  userAdvances: (userId: number) => request<AdvanceSummary>(`/api/admin/users/${userId}/advances`),
  recordAdvance: (body: AdvanceRecordIn) => request<AdvanceOut>('/api/admin/advances', { method: 'POST', body: json(body) }),
  approveAdvance: (id: number) => request<AdvanceOut>(`/api/admin/advances/${id}/approve`, { method: 'POST' }),
  rejectAdvance: (id: number, comment: string) =>
    request<AdvanceOut>(`/api/admin/advances/${id}/reject`, { method: 'POST', body: json({ comment }) }),
  markAdvancePaid: (id: number, body: AdvancePaidIn) =>
    request<AdvanceOut>(`/api/admin/advances/${id}/paid`, { method: 'POST', body: json(body) }),
  recordRepayment: (id: number, body: RepaymentIn) =>
    request<AdvanceOut>(`/api/admin/advances/${id}/repayments`, { method: 'POST', body: json(body) }),
  // the employee's own profile (landing page)
  myProfile: () => request<EmployeeProfileOut>('/api/profile'),
  updateMyContact: (body: ProfilePersonalIn) =>
    request<EmployeeProfileOut>('/api/profile/contact', { method: 'PUT', body: json(body) }),
  // admin: an employee's profile (role, responsibilities, client)
  userProfile: (id: number) => request<EmployeeProfileOut>(`/api/admin/users/${id}/profile`),
  updateUserProfile: (id: number, body: ProfileAssignmentIn) =>
    request<EmployeeProfileOut>(`/api/admin/users/${id}/profile`, { method: 'PUT', body: json(body) }),
  /** Is this the public demo (banner, hidden forms)? No sign-in. */
  meta: () => request<MetaOut>('/api/meta'),
  // public website forms (no sign-in)
  submitInquiry: (body: InquiryIn) => request<{ ok: boolean }>('/api/inquiries', { method: 'POST', body: json(body) }),
  /** Book a demo / Ask us anything on the product landing page (platform leads, no sign-in). */
  submitLead: (body: LeadIn) => request<{ ok: boolean }>('/api/leads', { method: 'POST', body: json(body) }),
  // owner: who is emailed when employees submit timesheets or expenses
  notificationSettings: () => request<NotificationSettings>('/api/admin/notifications'),
  setNotifications: (adminId: number, flags: Pick<NotificationSettingOut, 'notify_timesheets' | 'notify_expenses' | 'notify_advances'>) =>
    request<NotificationSettingOut>(`/api/admin/notifications/${adminId}`, { method: 'PUT', body: json(flags) }),
  // admins and owner: when the company's reminder emails go out (in its time zone)
  reminderTimes: () => request<ReminderTimesOut>('/api/admin/reminder-times'),
  setReminderTimes: (body: ReminderTimesIn) =>
    request<ReminderTimesOut>('/api/admin/reminder-times', { method: 'PUT', body: json(body) }),
  // the signed-in user's company: branding (owner sets it; everyone sees the logo)
  companySettings: () => request<CompanyBrief>('/api/company/settings'),
  companyBilling: () => request<CompanyBillingOut>('/api/company/billing'),
  updateCompanyBilling: (body: CompanyBillingIn) =>
    request<CompanyBillingOut>('/api/company/billing', { method: 'PUT', body: json(body) }),
  setBankDetails: (body: BankDetailsIn) =>
    request<CompanyBillingOut>('/api/company/billing/bank', { method: 'PUT', body: json(body) }),
  removeBankDetails: (password: string) =>
    request<CompanyBillingOut>('/api/company/billing/bank/remove', { method: 'POST', body: json({ password }) }),
  updateCompanySettings: (body: CompanySettingsIn) =>
    request<CompanyBrief>('/api/company/settings', { method: 'PUT', body: json(body) }),
  uploadCompanyLogo: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<CompanyBrief>('/api/company/logo', { method: 'POST', body: form }, 60_000)
  },
  removeCompanyLogo: () => request<CompanyBrief>('/api/company/logo', { method: 'DELETE' }),
  companyLogo: () => request<Blob>('/api/company/logo'),
  // admin: clients (parties) and assignments
  parties: () => request<Party[]>('/api/admin/parties'),
  createParty: (body: PartyIn) => request<Party>('/api/admin/parties', { method: 'POST', body: json(body) }),
  updateParty: (id: number, body: PartyIn) =>
    request<Party>(`/api/admin/parties/${id}`, { method: 'PUT', body: json(body) }),
  assignments: () => request<Assignment[]>('/api/admin/assignments'),
  createAssignment: (body: AssignmentIn) =>
    request<Assignment>('/api/admin/assignments', { method: 'POST', body: json(body) }),
  updateAssignment: (id: number, body: AssignmentIn) =>
    request<Assignment>(`/api/admin/assignments/${id}`, { method: 'PUT', body: json(body) }),
  /** An assignment's bill-rate history, newest first. */
  billRates: (assignmentId: number) => request<BillRateOut[]>(`/api/admin/assignments/${assignmentId}/bill-rates`),
  addBillRate: (assignmentId: number, body: BillRateIn) =>
    request<BillRateOut[]>(`/api/admin/assignments/${assignmentId}/bill-rates`, { method: 'POST', body: json(body) }),
  contacts: (partyId: number) => request<ContactOut[]>(`/api/admin/parties/${partyId}/contacts`),
  addContact: (partyId: number, body: ContactIn) =>
    request<ContactOut>(`/api/admin/parties/${partyId}/contacts`, { method: 'POST', body: json(body) }),
  updateContact: (id: number, body: ContactIn) =>
    request<ContactOut>(`/api/admin/contacts/${id}`, { method: 'PUT', body: json(body) }),
  recipientDefaults: (partyId: number) => request<RecipientDefaultsOut>(`/api/admin/parties/${partyId}/recipients`),
  setRecipientDefaults: (partyId: number, body: RecipientDefaultsIn) =>
    request<RecipientDefaultsOut>(`/api/admin/parties/${partyId}/recipients`, { method: 'PUT', body: json(body) }),
  internalBcc: () => request<InternalBccIn>('/api/admin/internal-bcc'),
  setInternalBcc: (body: InternalBccIn) =>
    request<InternalBccIn>('/api/admin/internal-bcc', { method: 'PUT', body: json(body) }),
  clientEmails: (partyId: number) => request<ClientEmailOut[]>(`/api/admin/parties/${partyId}/emails`),
  waitingEmails: (partyId: number) => request<WaitingEmailOut[]>(`/api/admin/parties/${partyId}/waiting-emails`),
  cancelWaitingEmail: (id: number) =>
    request<WaitingEmailOut>(`/api/admin/waiting-emails/${id}/cancel`, { method: 'POST' }),
  createClientEmail: (partyId: number, body: ClientEmailCreate) =>
    request<ClientEmailOut>(`/api/admin/parties/${partyId}/emails`, { method: 'POST', body: json(body) }),
  editClientEmail: (id: number, body: ClientEmailEdit) =>
    request<ClientEmailOut>(`/api/admin/client-emails/${id}`, { method: 'PUT', body: json(body) }),
  sendClientEmail: (id: number) => request<ClientEmailOut>(`/api/admin/client-emails/${id}/send`, { method: 'POST' }),
  purchaseOrders: () => request<PoOut[]>('/api/admin/purchase-orders'),
  purchaseOrder: (id: number) => request<PoDetailOut>(`/api/admin/purchase-orders/${id}`),
  createPurchaseOrder: (body: PoIn) =>
    request<PoDetailOut>('/api/admin/purchase-orders', { method: 'POST', body: json(body) }),
  amendPurchaseOrder: (id: number, body: PoAmendIn) =>
    request<PoDetailOut>(`/api/admin/purchase-orders/${id}/amendments`, { method: 'POST', body: json(body) }),
  setPurchaseOrderAssignments: (id: number, assignmentIds: number[]) =>
    request<PoDetailOut>(`/api/admin/purchase-orders/${id}/assignments`,
      { method: 'PUT', body: json({ assignment_ids: assignmentIds }) }),
  setPurchaseOrderStatus: (id: number, status: 'open' | 'closed') =>
    request<PoDetailOut>(`/api/admin/purchase-orders/${id}/status`, { method: 'POST', body: json({ status }) }),
  resolvePurchaseOrderFlag: (id: number, kind: 'terms' | 'rate', assignmentId: number | null, note: string) =>
    request<PoDetailOut>(`/api/admin/purchase-orders/${id}/flags/resolve`,
      { method: 'POST', body: json({ kind, assignment_id: assignmentId, note }) }),
  uploadPurchaseOrderDocument: (id: number, version: number, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<PoDetailOut>(`/api/admin/purchase-orders/${id}/versions/${version}/document`,
      { method: 'POST', body: form }, 60_000)
  },
  purchaseOrderDocument: (id: number, version: number) =>
    request<Blob>(`/api/admin/purchase-orders/${id}/versions/${version}/document`),
  clientApprovals: (status?: ApprovalStatus) =>
    request<ClientApprovalOut[]>(`/api/admin/client-approvals${statusParam(status)}`),
  approvalWeeksToRequest: () => request<ApprovalToRequestOut[]>('/api/admin/client-approvals/to-request'),
  requestClientApproval: (body: ClientApprovalRequestIn) =>
    request<ClientApprovalOut>('/api/admin/client-approvals', { method: 'POST', body: json(body) }),
  recordApprovalReceived: (id: number, body: ClientApprovalReceivedIn) =>
    request<ClientApprovalOut>(`/api/admin/client-approvals/${id}/received`, { method: 'POST', body: json(body) }),
  uploadApprovalEvidence: (id: number, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<ClientApprovalOut>(`/api/admin/client-approvals/${id}/evidence`, { method: 'POST', body: form }, 60_000)
  },
  approvalEvidence: (id: number, evidenceId: number) =>
    request<Blob>(`/api/admin/client-approvals/${id}/evidence/${evidenceId}`),
  confirmClientApproval: (id: number) =>
    request<ClientApprovalOut>(`/api/admin/client-approvals/${id}/confirm`, { method: 'POST' }),
  disputeClientApproval: (id: number, note: string) =>
    request<ClientApprovalOut>(`/api/admin/client-approvals/${id}/dispute`, { method: 'POST', body: json({ note }) }),
  withdrawClientApproval: (id: number, note: string) =>
    request<ClientApprovalOut>(`/api/admin/client-approvals/${id}/withdraw`, { method: 'POST', body: json({ note }) }),
  publicApproval: (token: string) => request<PublicApprovalOut>(`/api/public/approvals/${token}`),
  publicApprove: (token: string, name: string, email: string) =>
    request<PublicApprovalOut>(`/api/public/approvals/${token}/approve`, { method: 'POST', body: json({ name, email }) }),
  publicRequestChanges: (token: string, name: string, email: string, note: string) =>
    request<PublicApprovalOut>(`/api/public/approvals/${token}/request-changes`,
      { method: 'POST', body: json({ name, email, note }) }),
  previewProfileClients: () => request<ProfileClientsPreview>('/api/admin/profile-clients/preview', { method: 'POST' }),
  confirmProfileClients: (previewToken: string) =>
    request<ProfileClientsResult>('/api/admin/profile-clients/confirm',
      { method: 'POST', body: json({ preview_token: previewToken }) }),
  importTemplate: () => request<Blob>('/api/admin/import/template'),
  previewImport: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<ImportPreview>('/api/admin/import/preview', { method: 'POST', body: form }, 120_000)
  },
  confirmImport: (file: File, previewToken: string) => {
    const form = new FormData()
    form.append('file', file)
    form.append('preview_token', previewToken)
    return request<ImportResult>('/api/admin/import/confirm', { method: 'POST', body: form }, 120_000)
  },
  /** Work entries since the cutoff date with no client. */
  unassignedTimeEntries: () => request<UnassignedEntryOut[]>('/api/admin/time-entries/unassigned'),
  editTimeEntry: (id: number, body: TimeEntryEdit) =>
    request<TimeEntryAdminOut>(`/api/admin/time-entries/${id}`, { method: 'PATCH', body: json(body) }),
  // admin: policies (owner edits the company level; admins edit clients and assignments)
  policyFields: () => request<PolicyField[]>('/api/admin/policies/fields'),
  policyScopes: () => request<PolicyScopes>('/api/admin/policies/scopes'),
  // Each level's address is written out in full so test_frontend_sync can match it to a real route.
  policy: (scope: PolicyScope, id: number | null) =>
    scope === 'company'
      ? request<PolicyDetail>('/api/admin/policies/company')
      : scope === 'party'
        ? request<PolicyDetail>(`/api/admin/policies/parties/${id}`)
        : request<PolicyDetail>(`/api/admin/policies/assignments/${id}`),
  previewPolicy: (scope: PolicyScope, id: number | null, body: PolicyChangeIn) =>
    scope === 'company'
      ? request<PolicyPreview>('/api/admin/policies/company/preview', { method: 'POST', body: json(body) })
      : scope === 'party'
        ? request<PolicyPreview>(`/api/admin/policies/parties/${id}/preview`, { method: 'POST', body: json(body) })
        : request<PolicyPreview>(`/api/admin/policies/assignments/${id}/preview`, { method: 'POST', body: json(body) }),
  savePolicy: (scope: PolicyScope, id: number | null, body: PolicyVersionIn) =>
    scope === 'company'
      ? request<PolicyDetail>('/api/admin/policies/company/versions', { method: 'POST', body: json(body) })
      : scope === 'party'
        ? request<PolicyDetail>(`/api/admin/policies/parties/${id}/versions`, { method: 'POST', body: json(body) })
        : request<PolicyDetail>(`/api/admin/policies/assignments/${id}/versions`, { method: 'POST', body: json(body) }),
  // admin: website inquiries
  inquiries: () => request<InquiryOut[]>('/api/admin/inquiries'),
  setInquiryHandled: (id: number, handled: boolean) =>
    request<InquiryOut>(`/api/admin/inquiries/${id}`, { method: 'PATCH', body: json({ handled }) }),
  // admin: agent suggestions (Phase 6 Step 7): read, accept (as written or edited), reject with a reason
  agentProposals: (agent: string) =>
    request<AgentProposalOut[]>(`/api/admin/agent-proposals?agent=${encodeURIComponent(agent)}`),
  agentNotes: (agent: string) =>
    request<AgentNoteOut[]>(`/api/admin/agent-proposals/notes?agent=${encodeURIComponent(agent)}`),
  acceptProposal: (id: number, edit: { subject?: string, body?: string } = {}) =>
    request<AgentProposalOut>(`/api/admin/agent-proposals/${id}/accept`, { method: 'POST', body: json(edit) }),
  rejectProposal: (id: number, reason: string) =>
    request<AgentProposalOut>(`/api/admin/agent-proposals/${id}/reject`, { method: 'POST', body: json({ reason }) }),
  // admin: activity log
  activity: (days = 14) => request<ActivitySummary>(`/api/admin/activity?days=${days}`),
  // admin: timesheet approvals (one row per submission)
  timesheetQueue: (status: TimesheetStatus = 'submitted') =>
    request<TimesheetReview[]>(`/api/admin/timesheets?status_filter=${status}`),
  userTimesheetSubmissions: (id: number) => request<TimesheetReview[]>(`/api/admin/users/${id}/timesheets`),
  /** ZIP of daily hours and notes, submission totals and pay, and screenshots for start..end (YYYY-MM-DD). */
  downloadUserTimesheets: (id: number, start: string, end: string) =>
    request<Blob>(`/api/admin/users/${id}/timesheets/export?start=${start}&end=${end}`, {}, 120_000),
  timesheetReview: (submissionId: number) => request<TimesheetReview>(`/api/admin/timesheets/${submissionId}`),
  timesheetReviewScreenshot: (submissionId: number, attachmentId: number) =>
    request<Blob>(`/api/admin/timesheets/${submissionId}/attachments/${attachmentId}`),
  approveTimesheet: (submissionId: number) =>
    request<TimesheetReview>(`/api/admin/timesheets/${submissionId}/approve`, { method: 'POST' }),
  returnTimesheet: (submissionId: number, comment: string) =>
    request<TimesheetReview>(`/api/admin/timesheets/${submissionId}/return`, { method: 'POST', body: json({ comment }) }),
}
