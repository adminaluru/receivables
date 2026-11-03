// Invoice helpers shared by the invoice screens (Phase 3 Step 7).
import type { InvoiceDisplayStatus } from '../api/types'
import { formatDay } from './format'

export const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)
export const period = (start: string, end: string) =>
  `${formatDay(start)} – ${formatDay(end, { month: 'short', day: 'numeric', year: 'numeric' })}`
/** "INV-2026-12", or "Draft #7" before the number is allocated at submission. */
export const invoiceName = (i: { id: number, number: string | null }) => i.number ?? `Draft #${i.id}`

export const INVOICE_STATUS: Record<InvoiceDisplayStatus, { label: string, color: 'default' | 'info' | 'warning' | 'success' | 'error' }> = {
  draft: { label: 'Draft', color: 'default' },
  blocked: { label: 'Blocked by check', color: 'warning' },
  ready: { label: 'Ready', color: 'info' },
  submitted: { label: 'Submitted', color: 'info' },
  accepted: { label: 'Accepted', color: 'success' },
  overdue: { label: 'Overdue', color: 'error' },
  paid: { label: 'Paid', color: 'success' },
  expired: { label: 'Expired', color: 'error' },
  void: { label: 'Void', color: 'default' },
}
