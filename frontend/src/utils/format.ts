import type { EntryType } from '../api/types'

// Money and date helpers. Dates from the API are plain 'YYYY-MM-DD' strings with no time
// zone; parse them as local calendar dates so they never shift a day in any country.

const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })

export const formatCents = (cents: number): string => usd.format(cents / 100)

/** An amount in a given currency (an invoice's), e.g. formatMoney(611000, 'EUR') → '€6,110.00'. */
export const formatMoney = (cents: number, currency: string): string =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency }).format(cents / 100)

/** A rounded amount for summaries (UI spec 3), e.g. '$14,400'. */
export const formatMoneyShort = (cents: number, currency = 'USD'): string =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency, minimumFractionDigits: 0, maximumFractionDigits: 0 }).format(Math.round(cents / 100))

export const centsToInput = (cents: number): string => (cents / 100).toFixed(2)

/** Pay that may be unknown (a pay rate is not set): null → '—'. */
export const formatPay = (cents: number | null): string => (cents === null ? '—' : formatCents(cents))

/** A `?week=YYYY-MM-DD` link parameter (from Notifications), or null when absent or malformed. */
export const weekFromLink = (value: string | null): string | null =>
  value !== null && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null

/** A moment as date and time, e.g. 'Oct 22, 2026, 9:05 AM'. */
export const formatWhen = (iso: string): string =>
  new Date(iso).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })

/** First–last day of a timesheet submission, e.g. 'Mon, Sep 28 – Wed, Sep 30'. */
export function formatDayRange(first: string | null, last: string | null, fallbackStart: string, fallbackEnd: string): string {
  const opts: Intl.DateTimeFormatOptions = { weekday: 'short', month: 'short', day: 'numeric' }
  const a = first ?? fallbackStart
  const b = last ?? fallbackEnd
  return a === b ? formatDay(a, opts) : `${formatDay(a, opts)} – ${formatDay(b, opts)}`
}

/** '12.5' -> 1250. Returns null for anything that is not a valid non-negative amount. */
export function inputToCents(value: string): number | null {
  const cleaned = value.replace(/[$,\s]/g, '')
  if (!/^\d+(\.\d{0,2})?$/.test(cleaned)) return null
  const [whole, frac = ''] = cleaned.split('.')
  return Number(whole) * 100 + Number(frac.padEnd(2, '0'))
}

const MAX_DAY_MINUTES = 24 * 60

/** 510 -> '8.5h', 0 -> '0h'. */
/** A day's type as people read it (work / holiday / time off). */
export const ENTRY_TYPE_LABEL: Record<EntryType, string> = { work: 'Work', holiday: 'Holiday', time_off: 'Time off' }

/** "+ 8h holiday · 4h time off" for a submission's non-work hours, or '' when it is all work. */
export function nonWorkSummary(s: { holiday_minutes: number, time_off_minutes: number }): string {
  const parts = [
    s.holiday_minutes ? `${formatMinutes(s.holiday_minutes)} holiday` : '',
    s.time_off_minutes ? `${formatMinutes(s.time_off_minutes)} time off` : '',
  ].filter(Boolean)
  return parts.length ? `+ ${parts.join(' · ')}` : ''
}

export const formatMinutes = (minutes: number): string => `${Number((minutes / 60).toFixed(2))}h`

/** 510 -> '8.5', 0 -> '' (an empty box reads better than 0 in the weekly grid). */
export const minutesToInput = (minutes: number): string => (minutes ? String(Number((minutes / 60).toFixed(2))) : '')

/** Hours typed by a person -> minutes. Accepts '8', '8.5', '8:30' and '' (= 0).
 *  Returns null for anything invalid or over 24 hours. */
export function hoursInputToMinutes(value: string): number | null {
  const v = value.trim()
  if (v === '') return 0
  let minutes: number
  const clock = /^(\d{1,2}):([0-5]\d)$/.exec(v)
  if (clock) {
    minutes = Number(clock[1]) * 60 + Number(clock[2])
  } else if (/^\d{1,2}(\.\d{0,2})?$/.test(v) || /^\.\d{1,2}$/.test(v)) {
    minutes = Math.round(Number(v) * 60)
  } else {
    return null
  }
  return minutes <= MAX_DAY_MINUTES ? minutes : null
}

export function parseDay(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}

export function toIsoDay(d: Date): string {
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${mm}-${dd}`
}

/** Calendar days from `from` to `to` (negative when `to` is earlier). */
export const daysBetween = (from: string, to: string): number =>
  Math.round((parseDay(to).getTime() - parseDay(from).getTime()) / 86_400_000)

export const addDays = (iso: string, days: number): string => {
  const d = parseDay(iso)
  d.setDate(d.getDate() + days)
  return toIsoDay(d)
}

export const formatDay = (iso: string, opts: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' }) =>
  parseDay(iso).toLocaleDateString('en-US', opts)

export const weekdayShort = (iso: string) => parseDay(iso).toLocaleDateString('en-US', { weekday: 'short' })

export function percentChange(current: number, previous: number): number | null {
  if (previous === 0) return null
  return Math.round(((current - previous) / previous) * 100)
}
