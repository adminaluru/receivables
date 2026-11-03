// Billing › Deadlines (Phase 3 Step 7, simple screen; Step 9 brings it to board 4.8 with aging lanes
// and countdown rings): how many ended periods are ready to build, open invoices against their
// client's submission window, submitted invoices past their due date, and (Step 8) unbilled work
// by age in the company's alert buckets.
import { useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Chip, Grid, LinearProgress, Link, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { AgingOut, InvoiceOut, PeriodToBuildOut } from '../api/types'
import { InvoiceStatusChip } from '../components/InvoiceParts'
import { AgingTable } from '../components/PaymentParts'
import { invoiceName, message } from '../utils/invoices'
import { PageHeader } from '../components/PageHeader'
import { formatCents, formatDay, formatMoney, parseDay, toIsoDay } from '../utils/format'

const daysUntil = (iso: string) => Math.round((parseDay(iso).getTime() - parseDay(toIsoDay(new Date())).getTime()) / 86_400_000)

function Tile({ label, value, detail, tone }: { label: string, value: number, detail: string, tone?: 'warning' | 'error' }) {
  return (
    <Card sx={{ height: '100%' }}>
      <CardContent>
        <Typography variant="body2" color="text.secondary">{label}</Typography>
        <Typography variant="h4" color={value > 0 && tone ? `${tone}.main` : 'text.primary'}>{value}</Typography>
        <Typography variant="caption" color="text.secondary">{detail}</Typography>
      </CardContent>
    </Card>
  )
}

function Countdown({ days }: { days: number }) {
  if (days < 0) return <Chip size="small" color="error" label={`Closed ${-days} day${days === -1 ? '' : 's'} ago`} />
  return <Chip size="small" color={days <= 3 ? 'warning' : 'default'} label={days === 0 ? 'Closes today' : `${days} day${days === 1 ? '' : 's'} left`} />
}

export function AdminDeadlinesPage() {
  const [periods, setPeriods] = useState<PeriodToBuildOut[] | null>(null)
  const [invoices, setInvoices] = useState<InvoiceOut[] | null>(null)
  const [unbilled, setUnbilled] = useState<AgingOut | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([api.periodsToBuild(), api.invoices(), api.unbilledAging()])
      .then(([p, i, u]) => { setPeriods(p); setInvoices(i); setUnbilled(u) })
      .catch((e) => setError(message(e, 'Could not load the deadlines')))
  }, [])

  if (error) return <Alert severity="error">{error}</Alert>
  if (!periods || !invoices || !unbilled) return <LinearProgress />
  const ready = periods.filter((p) => p.complete)
  const waiting = periods.filter((p) => !p.complete)
  const windows = invoices
    .filter((i) => i.submission_deadline && ['draft', 'blocked', 'ready', 'expired'].includes(i.display_status))
    .sort((a, b) => (a.submission_deadline as string).localeCompare(b.submission_deadline as string))
  const overdue = invoices.filter((i) => i.display_status === 'overdue')
  const closingSoon = windows.filter((i) => daysUntil(i.submission_deadline as string) <= 7).length

  return (
    <Stack spacing={3}>
      <PageHeader title="Deadlines" subtitle="What is ready to bill, which client windows are closing, and what is overdue." />
      <Grid container spacing={2}>
        <Grid size={{ xs: 6, md: 3 }}>
          <Tile label="Periods ready to build" value={ready.length}
            detail={`${formatCents(ready.reduce((s, p) => s + p.amount_cents + p.expense_cents, 0))} to invoice`} />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <Tile label="Waiting for confirmation" value={waiting.length} tone="warning" detail="Ended, not every day confirmed" />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <Tile label="Client windows closing" value={closingSoon} tone="warning" detail="Open invoices due to submit within 7 days" />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <Tile label="Overdue invoices" value={overdue.length} tone="error" detail="Submitted, past the due date" />
        </Grid>
      </Grid>

      <Card>
        <CardContent>
          <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1 }}>
            <Typography variant="h6">Ready to build</Typography>
            <Button component={RouterLink} to="/admin/invoices" size="small">Go to Invoices</Button>
          </Stack>
          {periods.length === 0
            ? <Typography color="text.secondary">Nothing left to bill for ended periods.</Typography>
            : (
              <Typography variant="body2">
                {ready.length} period{ready.length === 1 ? ' is' : 's are'} fully confirmed and ready to build
                {waiting.length > 0 && `; ${waiting.length} more ${waiting.length === 1 ? 'has' : 'have'} days still waiting for confirmation`}.
              </Typography>
            )}
        </CardContent>
      </Card>

      <Card>
        <CardContent>
          <Typography variant="h6" sx={{ mb: 1 }}>Client submission windows</Typography>
          {windows.length === 0
            ? <Typography color="text.secondary">No open invoice has a client deadline.</Typography>
            : (
              <TableContainer>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Client</TableCell>
                      <TableCell>Invoice</TableCell>
                      <TableCell>Submit by</TableCell>
                      <TableCell />
                      <TableCell>Status</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {windows.map((i) => (
                      <TableRow key={i.id}>
                        <TableCell>{i.client_name}</TableCell>
                        <TableCell sx={{ fontFamily: 'monospace' }}>
                          <Link component={RouterLink} to={`/admin/invoices/${i.id}`}>{invoiceName(i)}</Link>
                        </TableCell>
                        <TableCell>{formatDay(i.submission_deadline as string)}</TableCell>
                        <TableCell><Countdown days={daysUntil(i.submission_deadline as string)} /></TableCell>
                        <TableCell><InvoiceStatusChip invoice={i} /></TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            )}
        </CardContent>
      </Card>

      <Card>
        <CardContent>
          <Typography variant="h6" sx={{ mb: 1 }}>Unbilled work</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            Approved hours and billable expenses not yet on an invoice sent to the client, by days since their billing
            period ended. Drafts still count as unbilled.
          </Typography>
          <AgingTable aging={unbilled} unbilled />
        </CardContent>
      </Card>

      {overdue.length > 0 && (
        <Card>
          <CardContent>
            <Typography variant="h6" sx={{ mb: 1 }}>Overdue</Typography>
            <TableContainer>
              <Table size="small">
                <TableBody>
                  {overdue.map((i) => (
                    <TableRow key={i.id}>
                      <TableCell>{i.client_name}</TableCell>
                      <TableCell sx={{ fontFamily: 'monospace' }}>
                        <Link component={RouterLink} to={`/admin/invoices/${i.id}`}>{invoiceName(i)}</Link>
                      </TableCell>
                      <TableCell>Due {formatDay(i.due_date as string)}</TableCell>
                      <TableCell align="right">{formatMoney(i.balance_cents, i.currency)}</TableCell>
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
