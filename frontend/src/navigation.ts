// The app's navigation in one place (UI spec 2.1–2.3): the top links, the section tabs under the
// header, and the breadcrumb above each page title all read from these groups. Pages that aren't
// built yet are simply not listed (the boards show them greyed only to explain the plan).
import type { CompanyBrief, PendingCounts, Role } from './api/types'

/** Which side of the app a layout serves. The admin portal is open to admins and the owner. */
export type Portal = 'user' | 'admin'

/** Counts behind the badges: the employee's own action items, or what waits for an admin. */
export interface Counts {
  actions: number
  pending: PendingCounts | null
}

export interface NavPage {
  to: string
  label: string
  /** One line under the label in the group's menu. */
  description?: string
  /** Other paths that belong to this page (detail pages, for the active highlight and breadcrumb). */
  match?: string[]
  /** Shown to the owner only. */
  ownerOnly?: boolean
  /** Shown only when the company receives the website's forms (website_inquiries_enabled). */
  needsInquiries?: boolean
  /** A count shown beside the page (0 = none). */
  badge?: (c: Counts) => number
}

export interface NavGroup {
  key: string
  label: string
  /** Where the top link goes when the group has no menu (Home, the consultant's links). */
  to?: string
  /** The small heading at the top of the group's menu. */
  heading?: string
  pages: NavPage[]
  /** true: the top link opens a menu of the pages (admin groups); false: it goes to the first page. */
  menu?: boolean
}

const pendingApprovals = (c: Counts) => (c.pending ? c.pending.timesheets + c.pending.rate_requests : 0)
const pendingAdvances = (c: Counts) => (c.pending ? c.pending.advances_to_approve + c.pending.advances_to_pay : 0)

export const NAV: Record<Portal, NavGroup[]> = {
  user: [
    { key: 'home', label: 'Home', to: '/home', pages: [] },
    { key: 'timesheets', label: 'My timesheets', pages: [{ to: '/timesheets', label: 'My timesheets' }] },
    {
      key: 'expenses', label: 'My expenses', pages: [
        { to: '/receipts', label: 'Expenses', match: ['/receipts/', '/upload'] },
        { to: '/report', label: 'Weekly report' },
      ],
    },
    { key: 'advances', label: 'Advances', pages: [{ to: '/advances', label: 'Advances' }] },
  ],
  admin: [
    { key: 'home', label: 'Home', to: '/home', pages: [] },
    {
      key: 'work', label: 'Work', heading: 'Waiting on your team', menu: true, pages: [
        { to: '/admin/approvals', label: 'Approvals', description: 'Timesheets and pay rate requests to approve',
          match: ['/admin/timesheets/'], badge: pendingApprovals },
        { to: '/admin/advances', label: 'Advances', description: 'Requests, payouts and repayments', badge: pendingAdvances },
        { to: '/admin/agent-suggestions', label: 'Agent suggestions', description: 'Deadline guard flags to accept or reject' },
      ],
    },
    {
      key: 'billing', label: 'Billing', heading: 'From hours to payment', menu: true, pages: [
        { to: '/admin/clients', label: 'Assignments and POs', description: 'Who works for which client, at what rate, under which PO',
          match: ['/admin/clients/'] },
        { to: '/admin/invoices', label: 'Invoices', description: 'Build, check and submit invoices', match: ['/admin/invoices/'] },
        { to: '/admin/deadlines', label: 'Deadlines', description: 'Periods ready to bill, client windows closing, unbilled work' },
        { to: '/admin/payments', label: 'Payments', description: 'Record client payments and see what is owed' },
      ],
    },
    {
      key: 'admin', label: 'Admin', heading: 'Rules, people and settings', menu: true, pages: [
        { to: '/admin/policies', label: 'Policies', description: 'Each client’s billing rules, versioned and previewed' },
        { to: '/admin', label: 'Users', description: 'People, roles and pay rates', match: ['/admin/users/'] },
        { to: '/admin/company', label: 'Company', description: 'Name, branding, time zone and invoice details', ownerOnly: true },
        { to: '/admin/reminders', label: 'Reminders', description: 'When timesheet reminders and admin summaries go out' },
        { to: '/admin/activity', label: 'Activity', description: 'Who used the app and what they did' },
        { to: '/admin/inquiries', label: 'Inquiries', description: 'Messages from the website’s forms', needsInquiries: true },
      ],
    },
  ],
}

/** Pages reached from the account menu, not the top links. Their breadcrumb still names a group. */
export const MENU_PAGES: Record<Portal, (NavPage & { group: string })[]> = {
  user: [
    { to: '/notifications', label: 'Notifications', group: '', badge: (c) => c.actions },
  ],
  admin: [
    { to: '/admin/audit', label: 'Audit', group: 'Admin' },
    { to: '/admin/notifications', label: 'Notifications', group: 'Admin', ownerOnly: true },
  ],
}

export const isActive = (page: NavPage, path: string) =>
  path === page.to || (page.match ?? []).some((prefix) => path.startsWith(prefix))

/** The groups and pages this person may see. */
export function visibleNav(portal: Portal, role: Role, company: CompanyBrief): NavGroup[] {
  const visible = (p: NavPage) => (!p.ownerOnly || role === 'owner') && (!p.needsInquiries || company.website_inquiries_enabled)
  return NAV[portal]
    .map((g) => ({ ...g, pages: g.pages.filter(visible) }))
    .filter((g) => g.to || g.pages.length > 0)
}

export const groupLink = (g: NavGroup) => g.to ?? g.pages[0].to

export const portalFor = (path: string): Portal => (path.startsWith('/admin') ? 'admin' : 'user')

/** The group and page a path belongs to, for the active top link, the section tabs and the breadcrumb. */
export function locate(path: string): { group: NavGroup, page: NavPage | null } | null {
  for (const group of NAV[portalFor(path)]) {
    if (group.to === path) return { group, page: null }
    const page = group.pages.find((p) => isActive(p, path))
    if (page) return { group, page }
  }
  return null
}

/** "Admin › Policies": the group, then the page. Empty for Home and for groups of one page. */
export function breadcrumb(path: string): [string, string] | null {
  const found = locate(path)
  if (found?.page && (found.group.menu || found.group.pages.length > 1)) return [found.group.label, found.page.label]
  const extra = MENU_PAGES[portalFor(path)].find((p) => isActive(p, path))
  return extra?.group ? [extra.group, extra.label] : null
}
