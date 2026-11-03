// Invoice and payment helpers shared by the billing screens (Phase 3 Steps 7–8).
import type { InvoiceDisplayStatus, ClientPaymentMethod, InvoicePaymentState } from '../api/types'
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
  partially_paid: { label: 'Partially paid', color: 'warning' },
  overdue: { label: 'Overdue', color: 'error' },
  paid: { label: 'Paid', color: 'success' },
  expired: { label: 'Expired', color: 'error' },
  void: { label: 'Void', color: 'default' },
}

export const PAYMENT_METHOD: Record<ClientPaymentMethod, string> = {
  ach: 'ACH', wire: 'Wire transfer', check: 'Check', card: 'Card', other: 'Other',
}

/** An allocation as the invoice record shows it. */
export const PAYMENT_STATE: Record<InvoicePaymentState, { label: string, color: 'default' | 'warning' | 'success' }> = {
  counted: { label: 'Applied', color: 'success' },
  awaiting_check: { label: 'Awaiting check', color: 'warning' },
  removal_requested: { label: 'Removal awaiting check', color: 'warning' },
  void_requested: { label: 'Void awaiting check', color: 'warning' },
  removed: { label: 'Removed', color: 'default' },
  void: { label: 'Payment void', color: 'default' },
}

/** Invoices a payment can still go to: submitted or accepted, with something left to pay. Oldest due first. */
export const payable = <T extends { status: string, balance_cents: number, due_date: string | null, invoice_date: string | null, id: number }>(rows: T[]) =>
  rows.filter((i) => (i.status === 'submitted' || i.status === 'accepted') && i.balance_cents > 0)
    .sort((a, b) => (a.due_date ?? a.invoice_date ?? '9999').localeCompare(b.due_date ?? b.invoice_date ?? '9999') || a.id - b.id)
