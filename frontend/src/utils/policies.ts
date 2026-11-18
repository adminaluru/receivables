// Policy values as people read and edit them. Values travel as the backend stores them: whole
// numbers, decimals as text ("1.5", never floats), money in cents, dates as YYYY-MM-DD. The server
// validates everything again; these helpers only format and parse.
import type { PolicyField, PolicySource } from '../api/types'
import { centsToInput, formatCents, formatDay, inputToCents } from './format'

export const SOURCE_LABEL: Record<PolicySource, string> = {
  default: 'default', company: 'company', party: 'client', assignment: 'assignment',
}

const CHOICE_LABEL: Record<string, string> = {
  invoice_date: 'Invoice date', receipt_date: 'Receipt date',
  weekly: 'Weekly', biweekly: 'Every 2 weeks', semi_monthly: 'Twice a month', monthly: 'Monthly',
  none: 'Nothing', void: 'Void the invoice',
  email: 'Email', portal: 'Portal', signed_timesheet: 'Signed timesheet', mixed: 'Mixed',
  hours: 'Hours', amount: 'Amount', both: 'Hours and amount',
  hold_for_amendment: 'Hold for a PO amendment', block: 'Block',
  yes: 'Yes', no: 'No', some: 'Some',
  off: 'Off', propose: 'Propose', act: 'Act',
  // Before Phase 6 Step 4: both read as Propose.
  suggest: 'Propose', draft: 'Propose',
}

export const choiceLabel = (value: string): string => CHOICE_LABEL[value] ?? value

// The shorter names the read view uses (the approved Policies board); the editor keeps the full labels.
const SHORT_LABEL: Record<string, string> = {
  payment_terms_days: 'Terms', terms_counted_from: 'Counted from', pay_when_paid: 'Pay-when-paid',
  invoice_frequency: 'Frequency', period_anchor_date: 'Periods start on', submission_window_days: 'Submission window',
  missed_window_effect: 'Window missed', require_timesheet_attachment: 'Timesheets attached',
  submission_channel: 'Submitted by', portal_name: 'Portal', invoice_number_format: 'Number format',
  show_bank_details: 'Bank details shown', resubmission_numbering: 'Resubmit with', dispute_window_days: 'Dispute window',
  overtime_weekly_threshold_hours: 'Overtime after', overtime_billable: 'Overtime', overtime_multiplier: 'Overtime rate',
  holidays_billable: 'Holidays', time_off_billable: 'Time off',
  approval_channel: 'Approval', authorised_approvers: 'Approvers (retired)', approval_due_rule: 'Approval due',
  escalation_after_days: 'Escalate after',
  require_client_approval: 'Client approval', approval_reminder_every_days: 'Remind every',
  po_required: 'PO required', po_cap_type: 'PO cap', overrun_behavior: 'Above the cap',
  expenses_billable: 'Billable', billable_expense_categories: 'Categories', receipt_required_above: 'Receipt above',
  expense_markup_pct: 'Markup', tax_applicable: 'Tax', unbilled_aging_alert_days: 'Unbilled alerts',
  deadline_warning_days: 'Deadline warning', po_end_warning_days: 'PO end warning',
  agent_autonomy: 'Agent autonomy',
}

export const shortLabel = (field: PolicyField): string => SHORT_LABEL[field.name] ?? field.label

const BILLABLE = new Set(['overtime_billable', 'holidays_billable', 'time_off_billable'])

export const longDate = (iso: string): string => formatDay(iso, { month: 'short', day: 'numeric', year: 'numeric' })

/** A stored value in plain words, e.g. "Net 45", "1.5×", "30 / 60 / 90 days", "None". */
export function formatPolicyValue(field: PolicyField, value: unknown): string {
  if (value === null || value === undefined || value === '') return 'None'
  if (BILLABLE.has(field.name)) return value ? 'Billable' : 'Not billable'
  switch (field.name) {
    case 'payment_terms_days': return `Net ${String(value)}`
    case 'overtime_weekly_threshold_hours': return `${String(value)} h`
    case 'overtime_multiplier': return `${String(value)}×`
    case 'expense_markup_pct': return `${String(value)}%`
    case 'unbilled_aging_alert_days': return `${(value as number[]).join(' / ')} days`
  }
  switch (field.kind) {
    case 'bool': return value ? 'Yes' : 'No'
    case 'choice': return choiceLabel(String(value))
    case 'money': return formatCents(value as number)
    case 'date': return longDate(String(value))
    case 'int': return field.name.endsWith('_days') ? `${String(value)} days` : String(value)
    case 'text_list':
    case 'choice_list': return (value as string[]).length ? (value as string[]).join(', ') : 'None'
    case 'autonomy': {
      const entries = Object.entries(value as Record<string, string>)
      return entries.length ? entries.map(([k, v]) => `${k.replace(/_/g, ' ')}: ${choiceLabel(v)}`).join(', ') : 'Propose for all'
    }
    default: return String(value)
  }
}

// ---------------------------------------------------------------- editing
/** What an edit control holds: text for typed fields, booleans and lists for the rest. */
export type Draft = string | boolean | string[]

export function toDraft(field: PolicyField, value: unknown): Draft {
  switch (field.kind) {
    case 'bool': return Boolean(value)
    case 'choice_list': return [...((value as string[] | null) ?? [])]
    case 'choice': return value === null || value === undefined ? '' : String(value)
    case 'money': return centsToInput((value as number | null) ?? 0)
    case 'text_list':
    case 'int_list': return ((value as unknown[] | null) ?? []).join(', ')
    case 'autonomy': return Object.entries((value as Record<string, string> | null) ?? {}).map(([k, v]) => `${k}: ${v}`).join('\n')
    default: return value === null || value === undefined ? '' : String(value)
  }
}

export class DraftError extends Error {}

/** The value to send for a draft. Throws DraftError with a plain message when it can't be read. */
export function fromDraft(field: PolicyField, draft: Draft): unknown {
  const text = typeof draft === 'string' ? draft.trim() : ''
  const blank = text === ''
  switch (field.kind) {
    case 'bool':
    case 'choice_list':
      return draft
    case 'choice':
      return blank ? (field.nullable ? null : field.default) : text
    case 'int':
      if (blank && field.nullable) return null
      if (!/^-?\d+$/.test(text)) throw new DraftError(`${field.label}: enter a whole number`)
      return Number(text)
    case 'money': {
      const cents = inputToCents(text || '0')
      if (cents === null) throw new DraftError(`${field.label}: enter an amount like 25.00`)
      return cents
    }
    case 'date':
      return blank ? null : text
    case 'int_list': {
      const parts = text.split(/[\s,/]+/).filter(Boolean)
      if (parts.some((p) => !/^\d+$/.test(p))) throw new DraftError(`${field.label}: enter whole numbers separated by commas`)
      return parts.map(Number)
    }
    case 'text_list':
      return text.split(',').map((p) => p.trim()).filter(Boolean)
    case 'autonomy': {
      const map: Record<string, string> = {}
      for (const line of text.split('\n').map((l) => l.trim()).filter(Boolean)) {
        const [action, level] = line.split(':').map((p) => p.trim())
        if (!action || !level) throw new DraftError(`${field.label}: one "action: suggest | draft | act" per line`)
        map[action] = level
      }
      return map
    }
    default:
      return text  // decimal, text, currency, number_format: the server checks the format
  }
}

/** Structural equality for policy values (numbers, strings, lists, maps). */
export function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null)
}
