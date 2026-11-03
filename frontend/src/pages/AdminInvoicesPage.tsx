// Billing › Invoices (Phase 3 Step 7, simple screen; Step 9 brings it to board 4.6): periods ready
// to build, then every invoice with a status filter (count and total per status). Each invoice
// opens its record, where it is checked, marked Ready and submitted.
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Card, CardContent, LinearProgress, Link, Stack, Tab, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, Tabs, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { InvoiceDisplayStatus, InvoiceOut } from '../api/types'
import { InvoiceStatusChip, PeriodsToBuildCard } from '../components/InvoiceParts'
import { INVOICE_STATUS, invoiceName, message, period } from '../utils/invoices'
import { PageHeader } from '../components/PageHeader'
import { formatDay, formatMoney } from '../utils/format'

type Filter = 'all' | InvoiceDisplayStatus
const FILTERS: Filter[] = ['all', 'draft', 'blocked', 'ready', 'submitted', 'accepted', 'partially_paid', 'overdue', 'paid', 'expired', 'void']

/** What the last column says: the first failing check, the balance and due date, or the client's deadline. */
function note(i: InvoiceOut): string {
  if (i.problems.length) return i.problems[0] + (i.problems.length > 1 ? ` (+${i.problems.length - 1} more)` : '')
  const left = i.paid_cents > 0 && i.balance_cents > 0 ? `${formatMoney(i.balance_cents, i.currency)} left · ` : ''
  if (['submitted', 'accepted', 'partially_paid', 'overdue'].includes(i.display_status)) {
    return left + (i.due_date ? `Due ${formatDay(i.due_date)}` : 'Waiting for the receipt date')
  }
  if (i.submission_deadline && ['draft', 'ready'].includes(i.display_status)) return `Submit by ${formatDay(i.submission_deadline)}`
  return i.supplements_invoice_id ? 'Supplementary invoice' : ''
}

/** Totals per currency: an invoice is always in one currency, the client's. */
function totals(rows: InvoiceOut[]): string {
  const by = new Map<string, number>()
  rows.forEach((r) => by.set(r.currency, (by.get(r.currency) ?? 0) + r.total_cents))
  return [...by].map(([currency, cents]) => formatMoney(cents, currency)).join(' + ')
}

export function AdminInvoicesPage() {
  const [invoices, setInvoices] = useState<InvoiceOut[] | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [error, setError] = useState('')

  const load = useCallback(() => {
    api.invoices().then(setInvoices).catch((e) => setError(message(e, 'Could not load the invoices')))
  }, [])
  useEffect(() => { load() }, [load])

  const counted = (f: Filter) => (invoices ?? []).filter((i) => f === 'all' ? i.display_status !== 'void' : i.display_status === f)
  const shown = counted(filter)
  return (
    <Stack spacing={3}>
      <PageHeader title="Invoices"
        subtitle="Build invoices from confirmed hours and billable expenses, check them, then submit. Numbers are given at submission." />
      <PeriodsToBuildCard onBuilt={load} />
      <Card>
        <CardContent>
          <Typography variant="h6">All invoices</Typography>
          <Tabs value={filter} onChange={(_, v: Filter) => setFilter(v)} variant="scrollable" allowScrollButtonsMobile sx={{ mb: 1.5 }}>
            {FILTERS.filter((f) => f === 'all' || f === filter || counted(f).length > 0).map((f) => {
              const rows = counted(f)
              return (
                <Tab key={f} value={f} label={(
                  <span>
                    {f === 'all' ? 'All' : INVOICE_STATUS[f].label} ({rows.length})
                    {rows.length > 0 && <Typography component="span" variant="caption" sx={{ display: 'block' }}>{totals(rows)}</Typography>}
                  </span>
                )} />
              )
            })}
          </Tabs>
          {error && <Alert severity="error" sx={{ mb: 1.5 }}>{error}</Alert>}
          {invoices === null && !error && <LinearProgress />}
          {invoices && shown.length === 0 && <Typography color="text.secondary">No invoices here.</Typography>}
          {shown.length > 0 && (
            <TableContainer>
              <Table size="small">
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
                  {shown.map((i) => (
                    <TableRow key={i.id} hover>
                      <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                        <Link component={RouterLink} to={`/admin/invoices/${i.id}`}>{invoiceName(i)}</Link>
                      </TableCell>
                      <TableCell>
                        {i.client_name}
                        {i.po_number && <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>PO {i.po_number}</Typography>}
                      </TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>{period(i.period_start, i.period_end)}</TableCell>
                      <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{formatMoney(i.total_cents, i.currency)}</TableCell>
                      <TableCell><InvoiceStatusChip status={i.display_status} /></TableCell>
                      <TableCell>
                        <Typography variant="body2" color={i.problems.length ? 'warning.main' : 'text.secondary'}>{note(i)}</Typography>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </CardContent>
      </Card>
    </Stack>
  )
}
