// Billing › Deadlines (UI spec 4.8, Phase 3 Step 9). The title states how much unbilled work needs
// attention. Four tiles: unbilled work (the unbilled aging total), needs attention (periods with
// something missing and blocked drafts), overdue receivables, and expected this week (the balance
// of invoices due in the next 7 days). Then unbilled work by age in lanes from the company's aging
// thresholds: each ended period not yet invoiced, and each invoice not yet sent, with a chip saying
// what is missing. Client deadlines as countdown rings (only invoices whose client sets a
// submission window), receivables aging as one stacked bar, and the overdue invoices.
import { useEffect, useState } from 'react'
import {
  Alert, Box, Card, CardContent, Chip, Grid, LinearProgress, Link, Stack, Table, TableBody, TableCell, TableContainer,
  TableRow, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { AgingOut, InvoiceOut, PeriodToBuildOut } from '../api/types'
import { SummaryTile, UsageRing } from '../components/BoardParts'
import type { Tone } from '../components/BoardParts'
import { InvoiceStatusChip } from '../components/InvoiceParts'
import { AgingBar } from '../components/PaymentParts'
import { PageHeader } from '../components/PageHeader'
import { addDays, daysBetween, formatDay, formatMoney, formatMoneyShort, parseDay } from '../utils/format'
import { invoiceName, message } from '../utils/invoices'
import { font } from '../tokens'

/** One piece of unbilled work in a lane: an ended period not built yet, or an invoice not sent yet. */
interface Item {
  key: string
  client: string
  cents: number
  currency: string
  periodEnd: string
  line: string
  chip: { label: string, tone: Tone }
  attention: boolean
  to: string
}

const monthOrRange = (start: string, end: string) => {
  const s = parseDay(start)
  const e = parseDay(end)
  const wholeMonth = s.getDate() === 1 && new Date(e.getFullYear(), e.getMonth(), e.getDate() + 1).getDate() === 1
    && s.getMonth() === e.getMonth()
  return wholeMonth ? s.toLocaleDateString('en-US', { month: 'long' }) : `${formatDay(start)} – ${formatDay(end)}`
}
const hours = (minutes: number) => `${(minutes / 60).toFixed(1)} h`

function periodItem(p: PeriodToBuildOut): Item {
  const missing = p.missing.length
  return {
    key: `p-${p.party_id}-${p.period_start}`, client: p.client_name, cents: p.amount_cents + p.expense_cents, currency: 'USD',
    periodEnd: p.period_end, line: [monthOrRange(p.period_start, p.period_end), p.people.join(', '), hours(p.minutes)].filter(Boolean).join(' · '),
    chip: p.complete ? { label: 'Ready to invoice', tone: 'success' }
      : { label: missing > 1 ? `${p.missing[0]} (+${missing - 1} more)` : p.missing[0] ?? 'Not every day confirmed', tone: 'warning' },
    attention: !p.complete, to: '/admin/invoices',
  }
}

function invoiceItem(i: InvoiceOut): Item {
  const blocked = i.problems.length > 0
  return {
    key: `i-${i.id}`, client: i.client_name, cents: i.total_cents, currency: i.currency, periodEnd: i.period_end,
    line: [monthOrRange(i.period_start, i.period_end), i.people.join(', '), invoiceName(i)].filter(Boolean).join(' · '),
    chip: blocked ? { label: i.problems[0], tone: 'error' }
      : i.status === 'ready' ? { label: 'Ready to submit', tone: 'success' } : { label: 'Draft: check and mark Ready', tone: 'default' },
    attention: blocked, to: `/admin/invoices/${i.id}`,
  }
}

function chipSx(tone: Tone) {
  if (tone === 'default') return { fontWeight: 600 }
  return { bgcolor: `${tone}.light`, color: `${tone}.main`, fontWeight: 700 }
}

/** The lane thresholds from the unbilled aging labels ("Under 30 days", "30–59 days", …, "90+ days"). */
const thresholds = (labels: string[]) => labels.slice(1).map((l) => parseInt(l, 10)).filter((n) => Number.isFinite(n))
const laneTitle = (t: number[], n: number) => {
  if (t.length === 0) return 'Unbilled'
  if (n === 0) return `0–${t[0]} days`
  return n === t.length ? `Over ${t[n - 1]} days` : `${t[n - 1] + 1}–${t[n]} days`
}

function Lane({ title, items }: { title: string, items: Item[] }) {
  const total = items.reduce((s, i) => s + i.cents, 0)
  return (
    <Card sx={{ height: '100%', bgcolor: 'background.default', boxShadow: 'none', border: 1, borderColor: 'divider' }}>
      <CardContent>
        <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'baseline', mb: 1.5 }}>
          <Typography sx={{ fontWeight: 700 }}>{title}</Typography>
          {items.length > 0 && (
            <Typography variant="caption" color="text.secondary">
              {items.length} item{items.length === 1 ? '' : 's'} · {formatMoneyShort(total)}
            </Typography>
          )}
        </Stack>
        {items.length === 0
          ? (
            <Box sx={{ border: '1px dashed', borderColor: 'divider', borderRadius: 3, py: 2.5, textAlign: 'center' }}>
              <Typography color="text.secondary">Nothing here</Typography>
            </Box>
          )
          : (
            <Stack spacing={1.5}>
              {items.map((i) => (
                <Card key={i.key} sx={{ borderRadius: 3 }}>
                  <CardContent sx={{ '&:last-child': { pb: 2 } }}>
                    <Stack direction="row" spacing={1} sx={{ justifyContent: 'space-between' }}>
                      <Link component={RouterLink} to={i.to} underline="hover" sx={{ fontWeight: 700, color: 'text.primary' }}>{i.client}</Link>
                      <Typography sx={{ fontFamily: font.mono, fontWeight: 600 }}>{formatMoneyShort(i.cents, i.currency)}</Typography>
                    </Stack>
                    <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{i.line}</Typography>
                    <Chip size="small" label={i.chip.label} sx={{ ...chipSx(i.chip.tone), maxWidth: '100%' }} />
                  </CardContent>
                </Card>
              ))}
            </Stack>
          )}
      </CardContent>
    </Card>
  )
}

function DeadlineRing({ invoice, today }: { invoice: InvoiceOut, today: string }) {
  const deadline = invoice.submission_deadline as string
  const left = daysBetween(today, deadline)
  const windowDays = Math.max(1, daysBetween(invoice.period_end, deadline))
  const tone: Tone = left <= 7 ? 'error' : left <= 14 ? 'warning' : 'success'
  return (
    <Stack direction="row" spacing={2.5} sx={{ alignItems: 'center' }}>
      <UsageRing percent={left < 0 ? 100 : (left / windowDays) * 100} tone={tone} size={84} label={(
        <Box>
          <Typography sx={{ fontFamily: font.mono, fontWeight: 700, fontSize: 20, lineHeight: 1 }}>{Math.max(0, left)}</Typography>
          <Typography variant="caption" color="text.secondary">{left < 0 ? 'closed' : left === 1 ? 'day left' : 'days left'}</Typography>
        </Box>
      )} />
      <Box>
        <Typography sx={{ fontWeight: 700 }}>
          {invoice.client_name} · <Link component={RouterLink} to={`/admin/invoices/${invoice.id}`}>{invoiceName(invoice)}</Link>
        </Typography>
        <Typography color="text.secondary">
          {left < 0
            ? `${monthOrRange(invoice.period_start, invoice.period_end)} had to be invoiced by ${formatDay(deadline)}.`
            : `${monthOrRange(invoice.period_start, invoice.period_end)} must be invoiced by ${formatDay(deadline)}.`}
        </Typography>
      </Box>
    </Stack>
  )
}

export function AdminDeadlinesPage() {
  const [periods, setPeriods] = useState<PeriodToBuildOut[] | null>(null)
  const [invoices, setInvoices] = useState<InvoiceOut[] | null>(null)
  const [unbilled, setUnbilled] = useState<AgingOut | null>(null)
  const [receivables, setReceivables] = useState<AgingOut | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([api.periodsToBuild(), api.invoices(), api.unbilledAging(), api.receivablesAging()])
      .then(([p, i, u, r]) => { setPeriods(p); setInvoices(i); setUnbilled(u); setReceivables(r) })
      .catch((e) => setError(message(e, 'Could not load the deadlines')))
  }, [])

  if (error) return <Alert severity="error">{error}</Alert>
  if (!periods || !invoices || !unbilled || !receivables) return <LinearProgress />
  const today = unbilled.as_of  // the company's today, from the server

  const items = [
    ...periods.map(periodItem),
    ...invoices.filter((i) => i.status === 'draft' || i.status === 'ready').map(invoiceItem),
  ].sort((a, b) => a.periodEnd.localeCompare(b.periodEnd))
  const t = thresholds(unbilled.labels)
  const lanes = Array.from({ length: t.length + 1 }, (_, n) => items.filter((i) => {
    const age = Math.max(0, daysBetween(i.periodEnd, today))
    return t.filter((x) => age > x).length === n
  }))

  const unbilledCents = unbilled.totals.reduce((s, r) => s + r.total_cents, 0)
  const attention = items.filter((i) => i.attention)
  const attentionCents = attention.reduce((s, i) => s + i.cents, 0)
  const outstanding = invoices.filter((i) => (i.status === 'submitted' || i.status === 'accepted') && i.balance_cents > 0)
  const outstandingCents = outstanding.reduce((s, i) => s + i.balance_cents, 0)
  const overdue = outstanding.filter((i) => i.display_status === 'overdue')
  const overdueCents = overdue.reduce((s, i) => s + i.balance_cents, 0)
  const weekEnd = addDays(today, 6)
  const expected = outstanding.filter((i) => i.due_date && i.due_date >= today && i.due_date <= weekEnd)
  const expectedCents = expected.reduce((s, i) => s + i.balance_cents, 0)
  const clients = new Set(items.map((i) => i.client)).size
  const windows = invoices
    .filter((i) => i.submission_deadline && ['draft', 'blocked', 'ready', 'expired'].includes(i.display_status))
    .sort((a, b) => (a.submission_deadline as string).localeCompare(b.submission_deadline as string))
  const late = overdue.map((i) => daysBetween(i.due_date as string, today)).sort((a, b) => a - b)

  return (
    <Stack spacing={3}>
      <PageHeader
        title={attentionCents > 0 ? `${formatMoneyShort(attentionCents)} of unbilled work needs attention` : 'Nothing unbilled needs attention'}
        subtitle="Aging is counted from the end of each billing period. Client deadlines appear only where a contract sets one." />
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
          <SummaryTile label="Unbilled work" value={formatMoneyShort(unbilledCents)} mono fraction={unbilledCents ? 1 : 0} tone="success"
            detail={`${items.length} item${items.length === 1 ? '' : 's'} across ${clients} client${clients === 1 ? '' : 's'}`} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
          <SummaryTile label="Needs attention" value={formatMoneyShort(attentionCents)} mono tone={attentionCents ? 'error' : 'default'}
            fraction={unbilledCents ? attentionCents / unbilledCents : 0}
            detail={attention.length ? 'Confirmations, a PO amendment or a failed check' : 'Nothing missing'} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
          <SummaryTile label="Overdue receivables" value={formatMoneyShort(overdueCents)} mono tone={overdueCents ? 'warning' : 'default'}
            fraction={outstandingCents ? overdueCents / outstandingCents : 0}
            detail={overdue.length ? `${overdue.length} invoice${overdue.length === 1 ? '' : 's'} · ${late.join(' and ')} days` : 'Nothing overdue'} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
          <SummaryTile label="Expected this week" value={formatMoneyShort(expectedCents)} mono tone="success"
            fraction={outstandingCents ? expectedCents / outstandingCents : 0}
            detail={expected.length
              ? expected.slice(0, 2).map((i) => `${i.client_name} · due ${formatDay(i.due_date as string)}`).join(', ') + (expected.length > 2 ? ` +${expected.length - 2}` : '')
              : 'Nothing due in the next 7 days'} />
        </Grid>
      </Grid>

      <Box>
        <Typography variant="overline" color="text.secondary">Unbilled work by age</Typography>
        <Grid container spacing={2} sx={{ mt: 0.5 }}>
          {lanes.map((laneItems, n) => (
            <Grid key={n} size={{ xs: 12, sm: 6, md: 12 / lanes.length }}>
              <Lane title={laneTitle(t, n)} items={laneItems} />
            </Grid>
          ))}
        </Grid>
      </Box>

      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="h6" sx={{ mb: 2 }}>Client deadlines</Typography>
              {windows.length === 0
                ? <Typography color="text.secondary">No invoice waiting to go out has a client deadline.</Typography>
                : <Stack spacing={2.5}>{windows.map((i) => <DeadlineRing key={i.id} invoice={i} today={today} />)}</Stack>}
            </CardContent>
          </Card>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="h6" sx={{ mb: 2 }}>Receivables aging</Typography>
              <AgingBar aging={receivables} />
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {overdue.length > 0 && (
        <Card>
          <CardContent>
            <Typography variant="h6" sx={{ mb: 1 }}>Overdue invoices</Typography>
            <TableContainer>
              <Table size="small">
                <TableBody>
                  {overdue.map((i) => (
                    <TableRow key={i.id}>
                      <TableCell sx={{ fontWeight: 600 }}>{i.client_name}</TableCell>
                      <TableCell sx={{ fontFamily: font.mono }}>
                        <Link component={RouterLink} to={`/admin/invoices/${i.id}`}>{invoiceName(i)}</Link>
                      </TableCell>
                      <TableCell>Due {formatDay(i.due_date as string)}</TableCell>
                      <TableCell align="right" sx={{ fontFamily: font.mono }}>{formatMoney(i.balance_cents, i.currency)}</TableCell>
                      <TableCell><InvoiceStatusChip invoice={i} /></TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </CardContent>
        </Card>
      )}
    </Stack>
  )
}
