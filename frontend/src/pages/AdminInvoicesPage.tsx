// Billing › Invoices (UI spec 4.6, Phase 3 Step 9): the pipeline strip (All · Draft · Ready ·
// Submitted · Accepted · Overdue · Paid, count and total each; clicking filters the table), then
// the table: number, client, period, amount, status and the system's check note (the agent note
// comes in Phase 6). Periods ready to build stay above. Each invoice opens its record.
import { useCallback, useEffect, useState } from 'react'
import { Alert, Card, Chip, LinearProgress, Link, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { InvoiceDisplayStatus, InvoiceOut } from '../api/types'
import { StageStrip } from '../components/BoardParts'
import type { Tone } from '../components/BoardParts'
import { InvoiceStatusChip, PeriodsToBuildCard } from '../components/InvoiceParts'
import { PageHeader } from '../components/PageHeader'
import { daysBetween, formatDay, formatMoney, formatMoneyShort, parseDay, toIsoDay } from '../utils/format'
import { INVOICE_STATUS, invoiceName, message } from '../utils/invoices'
import { font } from '../tokens'

type Stage = 'all' | 'draft' | 'ready' | 'submitted' | 'accepted' | 'overdue' | 'paid'
/** Which stage each status sits in; expired and void sit outside the pipeline (chips under it). */
const STAGE_OF: Partial<Record<InvoiceDisplayStatus, Stage>> = {
  draft: 'draft', blocked: 'draft', ready: 'ready', submitted: 'submitted', partially_paid: 'submitted',
  accepted: 'accepted', overdue: 'overdue', paid: 'paid',
}
const STAGES: { key: Stage, label: string, tone?: Tone }[] = [
  { key: 'all', label: 'All' }, { key: 'draft', label: 'Draft' }, { key: 'ready', label: 'Ready' },
  { key: 'submitted', label: 'Submitted' }, { key: 'accepted', label: 'Accepted' },
  { key: 'overdue', label: 'Overdue', tone: 'warning' }, { key: 'paid', label: 'Paid' },
]
type Filter = Stage | 'expired' | 'void'

const monthName = (iso: string) => parseDay(iso).toLocaleDateString('en-US', { month: 'short', year: 'numeric' })

/** "Nov 2026" for a whole calendar month, otherwise "Nov 1–15" (or "Nov 28 – Dec 4"). */
function shortPeriod(start: string, end: string): string {
  const s = parseDay(start)
  const e = parseDay(end)
  const next = new Date(e.getFullYear(), e.getMonth(), e.getDate() + 1)
  if (s.getDate() === 1 && next.getDate() === 1 && s.getMonth() === e.getMonth() && s.getFullYear() === e.getFullYear()) {
    return monthName(start)
  }
  return s.getMonth() === e.getMonth() ? `${formatDay(start)}–${e.getDate()}` : `${formatDay(start)} – ${formatDay(end)}`
}

/** The note column: the first failing check, else what the invoice waits for. */
function note(i: InvoiceOut, today: string): { text: string, tone: Tone } {
  if (i.problems.length) {
    return { text: i.problems[0] + (i.problems.length > 1 ? ` (+${i.problems.length - 1} more)` : ''), tone: 'warning' }
  }
  const left = i.paid_cents > 0 && i.balance_cents > 0 ? ` · ${formatMoney(i.balance_cents, i.currency)} left` : ''
  switch (i.display_status) {
    case 'draft': return { text: i.submission_deadline ? `Submit by ${formatDay(i.submission_deadline)}` : 'Not checked yet', tone: 'default' }
    case 'ready': return { text: 'All checks passed' + (i.submission_deadline ? ` · submit by ${formatDay(i.submission_deadline)}` : ''), tone: 'default' }
    case 'overdue': {
      const days = i.due_date ? daysBetween(i.due_date, today) : 0
      return { text: `${days} day${days === 1 ? '' : 's'} overdue${left}`, tone: 'error' }
    }
    case 'submitted':
    case 'accepted':
    case 'partially_paid':
      return { text: (i.due_date ? `Due ${formatDay(i.due_date)}` : 'Waiting for the receipt date') + left, tone: 'default' }
    case 'paid': return { text: 'Paid in full', tone: 'default' }
    case 'expired': return { text: 'The client’s submission window closed', tone: 'error' }
    default: return { text: i.supplements_invoice_id ? 'Supplementary invoice' : '', tone: 'default' }
  }
}

/** Totals per currency (an invoice is always in its client's currency), rounded for the strip. */
function totals(rows: InvoiceOut[]): string {
  if (rows.length === 0) return formatMoneyShort(0)
  const by = new Map<string, number>()
  rows.forEach((r) => by.set(r.currency, (by.get(r.currency) ?? 0) + r.total_cents))
  return [...by].map(([currency, cents]) => formatMoneyShort(cents, currency)).join(' + ')
}

export function AdminInvoicesPage() {
  const [invoices, setInvoices] = useState<InvoiceOut[] | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [error, setError] = useState('')
  const [today] = useState(() => toIsoDay(new Date()))

  const load = useCallback(() => {
    api.invoices().then(setInvoices).catch((e) => setError(message(e, 'Could not load the invoices')))
  }, [])
  useEffect(() => { load() }, [load])

  const rows = invoices ?? []
  const inStage = (f: Filter) => rows.filter((i) => (f === 'expired' || f === 'void')
    ? i.display_status === f
    : STAGE_OF[i.display_status] !== undefined && (f === 'all' || STAGE_OF[i.display_status] === f))
  const shown = inStage(filter)
  const outside = (['expired', 'void'] as const).filter((f) => inStage(f).length > 0)

  return (
    <Stack spacing={3}>
      <PageHeader title="Invoices"
        subtitle="Every invoice from draft to paid, checked before it leaves. Numbers are given at submission." />
      <PeriodsToBuildCard onBuilt={load} />
      {error && <Alert severity="error">{error}</Alert>}
      {invoices === null && !error && <LinearProgress />}
      {invoices && (
        <>
          <StageStrip value={(filter === 'expired' || filter === 'void') ? 'all' : filter} onChange={setFilter}
            stages={STAGES.map((s) => ({ ...s, count: inStage(s.key).length, detail: totals(inStage(s.key)) }))} />
          {outside.length > 0 && (
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
              <Typography variant="body2" color="text.secondary">Outside the pipeline:</Typography>
              {outside.map((f) => (
                <Chip key={f} clickable onClick={() => setFilter(f)} color={filter === f ? 'secondary' : 'default'}
                  variant={filter === f ? 'filled' : 'outlined'} label={`${INVOICE_STATUS[f].label} ${inStage(f).length}`} />
              ))}
            </Stack>
          )}
          <Card>
            {shown.length === 0
              ? <Typography color="text.secondary" sx={{ p: 3 }}>No invoices here.</Typography>
              : (
                <TableContainer>
                  <Table sx={{ '& th': { textTransform: 'uppercase', fontSize: 13, letterSpacing: '0.06em', color: 'text.secondary' } }}>
                    <TableHead>
                      <TableRow>
                        <TableCell>Invoice</TableCell>
                        <TableCell>Client</TableCell>
                        <TableCell>Period</TableCell>
                        <TableCell align="right">Amount</TableCell>
                        <TableCell>Status</TableCell>
                        <TableCell>Check</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {shown.map((i) => {
                        const n = note(i, today)
                        return (
                          <TableRow key={i.id} hover>
                            <TableCell sx={{ fontFamily: font.mono, fontWeight: 700, whiteSpace: 'nowrap' }}>
                              <Link component={RouterLink} to={`/admin/invoices/${i.id}`}>{invoiceName(i)}</Link>
                            </TableCell>
                            <TableCell sx={{ fontWeight: 600 }}>
                              {i.client_name}
                              {i.po_number && (
                                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', fontWeight: 400 }}>PO {i.po_number}</Typography>
                              )}
                            </TableCell>
                            <TableCell sx={{ whiteSpace: 'nowrap', color: 'text.secondary' }}>{shortPeriod(i.period_start, i.period_end)}</TableCell>
                            <TableCell align="right" sx={{ fontFamily: font.mono, fontWeight: 600, whiteSpace: 'nowrap' }}>
                              {formatMoney(i.total_cents, i.currency)}
                            </TableCell>
                            <TableCell><InvoiceStatusChip invoice={i} /></TableCell>
                            <TableCell>
                              <Typography variant="body2"
                                color={n.tone === 'warning' ? 'warning.main' : n.tone === 'error' ? 'error.main' : 'text.secondary'}>
                                {n.text}
                              </Typography>
                            </TableCell>
                          </TableRow>
                        )
                      })}
                    </TableBody>
                  </Table>
                </TableContainer>
              )}
          </Card>
        </>
      )}
    </Stack>
  )
}
