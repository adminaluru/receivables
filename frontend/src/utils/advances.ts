// Advance choices and checks shared by the employee and admin screens. The lists match the
// server's (backend/app/schemas.py), which also re-checks every amount and date.
import type { AdvanceCategory, PaymentMethod, RepaymentMethod } from '../api/types'
import { formatDay, inputToCents } from './format'

export const ADVANCE_CATEGORIES: AdvanceCategory[] = ['Salary', 'Travel', 'Accommodation', 'Expenses', 'Other']
export const PAYMENT_METHODS: PaymentMethod[] = ['Bank transfer', 'Cash', 'Check', 'Other']
export const REPAYMENT_METHODS: RepaymentMethod[] = [
  'Deducted from pay', 'Bank transfer', 'Cash', 'Check', 'Settled with expenses', 'Other',
]

const MAX_CENTS = 100_000_000

/** '' when the amount is a positive number with at most 2 decimals, up to `maxCents`. */
export function amountError(value: string, maxCents = MAX_CENTS): string {
  if (!value.trim()) return 'Amount is required'
  const cents = inputToCents(value)
  if (cents === null) return 'Enter an amount like 250 or 250.50'
  if (cents <= 0) return 'Amount must be more than $0'
  return cents > maxCents ? `Amount can't be more than $${(maxCents / 100).toLocaleString('en-US', { minimumFractionDigits: 2 })}` : ''
}

/** '' unless the YYYY-MM-DD date is after today. */
export function notFutureError(iso: string, label: string): string {
  if (!iso) return `${label} is required`
  const today = new Date()
  const todayIso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
  return iso > todayIso ? `${label} can't be in the future` : ''
}

const LONG: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric', year: 'numeric' }
/** 'YYYY-MM-DD' or an ISO timestamp → 'Oct 13, 2026'. */
export const longDate = (iso: string | null) => (iso ? formatDay(iso.slice(0, 10), LONG) : '—')
