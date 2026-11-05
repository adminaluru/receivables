// Billing › Payments (UI spec 4.9, Phase 3 Steps 8–9): the Invoices pattern, a summary strip that
// filters the table (all, received this month, awaiting check, unapplied, void), receivables aging,
// and every payment with its allocations. A payment is recorded and
// allocated here (or from an invoice); it is never edited: allocations can be removed, the payment
// voided and recorded again. With the second-person check on, what someone else asked for is
// confirmed or declined here.
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Collapse, Dialog, DialogActions, DialogContent, DialogTitle, IconButton,
  LinearProgress, Link, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import { useLoad } from '../api/useLoad'
import { useOpened } from '../components/useOpened'
import type { AgingOut, AllocationOut, PaymentOut } from '../api/types'
import { AgingTable, PaymentStatusChip, RecordPaymentDialog } from '../components/PaymentParts'
import { PageHeader } from '../components/PageHeader'
import { StageStrip } from '../components/BoardParts'
import { centsToInput, formatDay, formatMoney, formatMoneyShort, formatWhen, inputToCents } from '../utils/format'
import { PAYMENT_METHOD, invoiceName, message, payable } from '../utils/invoices'
import { font } from '../tokens'

type Filter = 'all' | 'month' | 'waiting' | 'unapplied' | 'void'

/** Totals per currency, e.g. "$1,200.00 + €50.00" (`short`: rounded, for the strip). */
function sum(rows: { cents: number, currency: string }[], short = false): string {
  const by = new Map<string, number>()
  rows.forEach((r) => by.set(r.currency, (by.get(r.currency) ?? 0) + r.cents))
  const fmt = short ? formatMoneyShort : formatMoney
  const parts = [...by].filter(([, c]) => c).map(([currency, c]) => fmt(c, currency))
  return parts.length ? parts.join(' + ') : fmt(0, 'USD')
}
const sumShort = (rows: { cents: number, currency: string }[]) => sum(rows, true)

function ReasonDialog({ title, action, open, onClose, onConfirm }: {
  title: string, action: string, open: boolean, onClose: () => void, onConfirm: (reason: string) => void
}) {
  const [reason, setReason] = useState('')
  if (useOpened(open)) setReason('')
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{title}</DialogTitle>
      <DialogContent>
        <TextField label="Reason (kept in the audit trail)" value={reason} multiline minRows={2} fullWidth autoFocus sx={{ mt: 1 }}
          slotProps={{ htmlInput: { maxLength: 1000 } }} onChange={(e) => setReason(e.target.value)} />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" color="error" disabled={reason.trim().length < 3} onClick={() => onConfirm(reason.trim())}>
          {action}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

/** Allocate what is unapplied to more of the client's invoices. */
function AllocateDialog({ payment, onClose, onSaved }: {
  payment: PaymentOut | null, onClose: () => void, onSaved: (p: PaymentOut) => void
}) {
  const [split, setSplit] = useState<Record<number, string>>({})
  // The client's payable invoices in the payment's currency, with what is unapplied spread oldest first.
  const { data: invoices, error, setError } = useLoad(async () => {
    if (!payment) return null
    const all = await api.invoices()
    const rows = payable(all.filter((i) => i.party_id === payment.party_id && i.currency === payment.currency))
    let left = payment.unapplied_cents
    const filled: Record<number, string> = {}
    rows.forEach((i) => { const take = Math.min(left, i.balance_cents); filled[i.id] = take > 0 ? centsToInput(take) : ''; left -= take })
    setSplit(filled)
    return rows
  }, [payment?.id, payment?.unapplied_cents], 'Could not load the invoices')
  if (!payment) return null
  const allocations = (invoices ?? []).map((i) => ({ invoice_id: i.id, amount_cents: inputToCents(split[i.id] ?? '') ?? 0 }))
    .filter((a) => a.amount_cents > 0)
  const total = allocations.reduce((s, a) => s + a.amount_cents, 0)
  async function save() {
    try {
      onSaved(await api.allocatePayment((payment as PaymentOut).id, allocations))
    } catch (e) {
      setError(message(e, 'Could not allocate the payment'))
    }
  }
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Allocate payment #{payment.id}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 0.5 }}>
          <Typography variant="body2">Unapplied: <b>{formatMoney(payment.unapplied_cents, payment.currency)}</b></Typography>
          {error && <Alert severity="error">{error}</Alert>}
          {invoices === null && !error && <LinearProgress />}
          {invoices?.length === 0 && <Typography color="text.secondary">No invoices of this client are left to pay.</Typography>}
          {invoices?.map((i) => (
            <Stack key={i.id} direction="row" spacing={2} sx={{ alignItems: 'center' }}>
              <Typography sx={{ fontFamily: 'monospace', flex: 1 }}>{invoiceName(i)}</Typography>
              <Typography variant="body2" color="text.secondary">balance {formatMoney(i.balance_cents, i.currency)}</Typography>
              <TextField size="small" value={split[i.id] ?? ''} sx={{ width: 130 }} inputMode="decimal"
                onChange={(e) => setSplit((s) => ({ ...s, [i.id]: e.target.value }))} />
            </Stack>
          ))}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!allocations.length || total > payment.unapplied_cents} onClick={() => void save()}>
          Allocate {formatMoney(total, payment.currency)}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

function AllocationRow({ a, currency, onRemove }: { a: AllocationOut, currency: string, onRemove?: () => void }) {
  const state = a.status === 'removed' ? `Removed by ${a.removed_by_email}: ${a.removal_reason}`
    : a.status === 'pending' ? 'Awaiting check' : a.removal_requested ? `Removal awaiting check: ${a.removal_reason}` : 'Applied'
  return (
    <TableRow sx={a.status === 'removed' ? { '& td': { color: 'text.disabled' } } : undefined}>
      <TableCell sx={{ fontFamily: 'monospace' }}>
        <Link component={RouterLink} to={`/admin/invoices/${a.invoice_id}`}>{a.invoice_number ?? `#${a.invoice_id}`}</Link>
      </TableCell>
      <TableCell align="right">{formatMoney(a.amount_cents, currency)}</TableCell>
      <TableCell>{state}</TableCell>
      <TableCell align="right">{onRemove && <Button size="small" color="error" onClick={onRemove}>Remove…</Button>}</TableCell>
    </TableRow>
  )
}

function PaymentRow({ p, onChanged, onRecordAgain }: { p: PaymentOut, onChanged: (p: PaymentOut, note: string) => void,
  onRecordAgain: (p: PaymentOut) => void }) {
  const [openRow, setOpenRow] = useState(p.waiting_for_check.length > 0)
  const [dialog, setDialog] = useState<'void' | 'decline' | 'allocate' | { remove: AllocationOut } | null>(null)
  const [error, setError] = useState('')
  async function run(action: () => Promise<PaymentOut>, note: string) {
    setDialog(null)
    setError('')
    try {
      onChanged(await action(), note)
    } catch (e) {
      setError(message(e, 'That didn’t work'))
    }
  }
  const live = p.status !== 'void'
  return (
    <>
      <TableRow hover>
        <TableCell padding="checkbox">
          <IconButton size="small" aria-label="Show allocations" onClick={() => setOpenRow((v) => !v)}>
            {openRow ? <ExpandLessIcon fontSize="small" /> : <ExpandMoreIcon fontSize="small" />}
          </IconButton>
        </TableCell>
        <TableCell sx={{ whiteSpace: 'nowrap' }}>{formatDay(p.received_on, { month: 'short', day: 'numeric', year: 'numeric' })}</TableCell>
        <TableCell sx={{ fontWeight: 600 }}>{p.client_name}</TableCell>
        <TableCell align="right" sx={{ fontFamily: font.mono, fontWeight: 600, whiteSpace: 'nowrap' }}>{formatMoney(p.amount_cents, p.currency)}</TableCell>
        <TableCell>
          {p.allocations.filter((a) => a.status !== 'removed').map((a) => a.invoice_number ?? `#${a.invoice_id}`).join(', ') || '—'}
          {live && p.unapplied_cents > 0 && (
            <Typography variant="caption" color="warning.main" sx={{ display: 'block' }}>
              {formatMoney(p.unapplied_cents, p.currency)} unapplied
            </Typography>
          )}
        </TableCell>
        <TableCell>{PAYMENT_METHOD[p.method]}{p.reference ? ` · ${p.reference}` : ''}</TableCell>
        <TableCell><PaymentStatusChip payment={p} /></TableCell>
      </TableRow>
      <TableRow>
        <TableCell colSpan={7} sx={{ py: 0, borderBottom: openRow ? undefined : 'none' }}>
          <Collapse in={openRow} unmountOnExit>
            <Stack spacing={1.5} sx={{ py: 2 }}>
              {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
              <Typography variant="body2" color="text.secondary">
                Payment #{p.id} · recorded by {p.recorded_by_email} {formatWhen(p.recorded_at)}
                {p.confirmed_by_email && ` · checked by ${p.confirmed_by_email}`}
                {p.replaces_payment_id && ` · replaces void payment #${p.replaces_payment_id}`}
                {p.replaced_by_ids.length > 0 && ` · recorded again as #${p.replaced_by_ids.join(', #')}`}
                {p.note && ` · ${p.note}`}
              </Typography>
              {p.status === 'void' && (
                <Alert severity="info">Voided by {p.voided_by_email}{p.voided_at ? ` ${formatWhen(p.voided_at)}` : ''}: {p.void_reason}</Alert>
              )}
              {p.waiting_for_check.length > 0 && (
                <Alert severity="warning" action={p.can_check && (
                  <Stack direction="row" spacing={1}>
                    <Button size="small" variant="contained" onClick={() => void run(() => api.confirmPayment(p.id), 'Checked and confirmed.')}>
                      Confirm
                    </Button>
                    <Button size="small" color="error" onClick={() => setDialog('decline')}>Decline…</Button>
                  </Stack>
                )}>
                  <b>Waiting for a second admin’s check{p.can_check ? '' : ' (someone other than you)'}:</b>
                  <Box component="ul" sx={{ m: 0, pl: 2.5 }}>{p.waiting_for_check.map((w) => <li key={w}>{w}</li>)}</Box>
                </Alert>
              )}
              {p.allocations.length > 0 && (
                <Table size="small">
                  <TableBody>
                    {p.allocations.map((a) => (
                      <AllocationRow key={a.id} a={a} currency={p.currency}
                        onRemove={live && a.status !== 'removed' && !a.removal_requested ? () => setDialog({ remove: a }) : undefined} />
                    ))}
                  </TableBody>
                </Table>
              )}
              <Stack direction="row" spacing={1}>
                {live && p.unapplied_cents > 0 && !p.void_requested && (
                  <Button size="small" variant="outlined" onClick={() => setDialog('allocate')}>Allocate the rest…</Button>
                )}
                {live && !p.void_requested && <Button size="small" color="error" onClick={() => setDialog('void')}>Void…</Button>}
                {p.status === 'void' && p.replaced_by_ids.length === 0 && (
                  <Button size="small" variant="outlined" onClick={() => onRecordAgain(p)}>Record again…</Button>
                )}
              </Stack>
            </Stack>
          </Collapse>
        </TableCell>
      </TableRow>
      <ReasonDialog open={dialog === 'void'} title={`Void payment #${p.id}?`} action="Void" onClose={() => setDialog(null)}
        onConfirm={(reason) => void run(() => api.voidPayment(p.id, reason), 'Void recorded.')} />
      <ReasonDialog open={dialog === 'decline'} title="Decline what is waiting?" action="Decline" onClose={() => setDialog(null)}
        onConfirm={(reason) => void run(() => api.declinePayment(p.id, reason), 'Declined.')} />
      <ReasonDialog open={typeof dialog === 'object' && dialog !== null} title="Remove this allocation?" action="Remove"
        onClose={() => setDialog(null)}
        onConfirm={(reason) => typeof dialog === 'object' && dialog !== null
          && void run(() => api.removeAllocation(p.id, dialog.remove.id, reason), 'Allocation removal recorded.')} />
      <AllocateDialog payment={dialog === 'allocate' ? p : null} onClose={() => setDialog(null)}
        onSaved={(x) => { setDialog(null); onChanged(x, 'Allocated.') }} />
    </>
  )
}

export function AdminPaymentsPage() {
  const [payments, setPayments] = useState<PaymentOut[] | null>(null)
  const [aging, setAging] = useState<AgingOut | null>(null)
  const [recording, setRecording] = useState<{ replaces: PaymentOut | null } | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(() => {
    Promise.all([api.payments(), api.receivablesAging()])
      .then(([p, a]) => { setPayments(p); setAging(a) })
      .catch((e) => setError(message(e, 'Could not load the payments')))
  }, [])
  useEffect(() => { load() }, [load])

  if (error && !payments) return <Alert severity="error">{error}</Alert>
  if (!payments || !aging) return <LinearProgress />
  const month = aging.as_of.slice(0, 7)  // the company's today, from the server
  const live = payments.filter((p) => p.status !== 'void')
  const thisMonth = live.filter((p) => p.received_on.startsWith(month))
  const overdueIdx = aging.labels.findIndex((l) => l.startsWith('1–'))
  const overdue = sum(aging.totals.map((t) => ({ cents: t.cents.slice(overdueIdx).reduce((s, c) => s + c, 0), currency: t.currency })))
  const rows: Record<Filter, PaymentOut[]> = {
    all: payments,
    month: thisMonth,
    waiting: live.filter((p) => p.waiting_for_check.length > 0),
    unapplied: live.filter((p) => p.unapplied_cents > 0),
    void: payments.filter((p) => p.status === 'void'),
  }
  const total = (list: PaymentOut[], cents: (p: PaymentOut) => number) =>
    list.length ? sumShort(list.map((p) => ({ cents: cents(p), currency: p.currency }))) : formatMoneyShort(0)
  const shown = rows[filter]
  return (
    <Stack spacing={3}>
      <PageHeader title="Payments" subtitle="Money received from clients, applied to their invoices. Payments are never edited: void and record again."
        actions={<Button variant="contained" onClick={() => setRecording({ replaces: null })}>Record payment</Button>} />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
      <StageStrip value={filter} onChange={setFilter} stages={[
        { key: 'all', label: 'All', count: rows.all.length, detail: total(rows.all.filter((p) => p.status !== 'void'), (p) => p.amount_cents) },
        { key: 'month', label: 'Received this month', count: rows.month.length, detail: total(rows.month, (p) => p.amount_cents) },
        { key: 'waiting', label: 'Awaiting check', count: rows.waiting.length, tone: 'warning',
          detail: total(rows.waiting, (p) => p.amount_cents) },
        { key: 'unapplied', label: 'Unapplied', count: rows.unapplied.length, tone: 'warning',
          detail: `${total(rows.unapplied, (p) => p.unapplied_cents)} to allocate` },
        { key: 'void', label: 'Void', count: rows.void.length, detail: total(rows.void, (p) => p.amount_cents) },
      ]} />

      <Card>
        <CardContent>
          <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'baseline', mb: 1, flexWrap: 'wrap' }}>
            <Typography variant="h6">Receivables aging</Typography>
            <Typography variant="body2" color={overdue === formatMoney(0, 'USD') ? 'text.secondary' : 'warning.main'}>
              Overdue: <Box component="span" sx={{ fontFamily: font.mono, fontWeight: 600 }}>{overdue}</Box>
            </Typography>
          </Stack>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            What is left to pay on submitted invoices, by days past the due date (as of {formatDay(aging.as_of)}).
          </Typography>
          <AgingTable aging={aging} />
        </CardContent>
      </Card>

      <Card>
        <CardContent>
          {payments.length === 0 ? <Typography color="text.secondary">No payments recorded yet.</Typography>
            : shown.length === 0 ? <Typography color="text.secondary">Nothing here.</Typography> : (
            <TableContainer>
              <Table size="small" sx={{ '& thead th': { textTransform: 'uppercase', fontSize: 13, letterSpacing: '0.06em', color: 'text.secondary' } }}>
                <TableHead>
                  <TableRow>
                    <TableCell padding="checkbox" />
                    <TableCell>Date</TableCell>
                    <TableCell>Client</TableCell>
                    <TableCell align="right">Amount</TableCell>
                    <TableCell>Invoices settled</TableCell>
                    <TableCell>Method · reference</TableCell>
                    <TableCell>Status</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {shown.map((p) => (
                    <PaymentRow key={p.id} p={p} onRecordAgain={(x) => setRecording({ replaces: x })}
                      onChanged={(x, note) => { setNotice(note); setPayments((all) => all && all.map((y) => (y.id === x.id ? x : y))); load() }} />
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </CardContent>
      </Card>
      <RecordPaymentDialog open={recording !== null} replaces={recording?.replaces ?? null} onClose={() => setRecording(null)}
        onSaved={(p) => {
          setRecording(null)
          setNotice(p.status === 'awaiting_check' ? `Payment #${p.id} recorded: waiting for a second admin’s check.` : `Payment #${p.id} recorded.`)
          load()
        }} />
    </Stack>
  )
}
