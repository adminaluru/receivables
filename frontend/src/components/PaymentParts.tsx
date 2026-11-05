// Pieces shared by the payment screens (Phase 3 Step 8): the status chip, the Record payment dialog
// (allocates to the client's open invoices, oldest due first, partial amounts allowed; what is left
// stays unapplied) and the aging table. Step 9 brings the screens to the board designs.
import { useMemo, useState } from 'react'
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Grid, LinearProgress, MenuItem, Stack,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import { api } from '../api/client'
import { useLoad } from '../api/useLoad'
import type { AgingOut, ClientPaymentMethod, InvoiceOut, PaymentOut } from '../api/types'
import { centsToInput, formatMinutes, formatMoney, formatMoneyShort, inputToCents, toIsoDay } from '../utils/format'
import { agingRamp, font } from '../tokens'
import { PAYMENT_METHOD, invoiceName, message, payable } from '../utils/invoices'
import { useOpened } from './useOpened'

export function PaymentStatusChip({ payment }: { payment: PaymentOut }) {
  if (payment.status === 'void') return <Chip size="small" variant="outlined" label="Void" />
  if (payment.status === 'awaiting_check') return <Chip size="small" color="warning" label="Awaiting check" />
  if (payment.void_requested) return <Chip size="small" color="warning" label="Void awaiting check" />
  if (payment.waiting_for_check.length) return <Chip size="small" color="warning" label="Change awaiting check" />
  return <Chip size="small" color="success" label="Confirmed" />
}

/** Spread `cents` over the invoices in order, each up to its balance. */
function oldestFirst(invoices: InvoiceOut[], cents: number): Record<number, string> {
  const out: Record<number, string> = {}
  let left = cents
  for (const i of invoices) {
    const take = Math.max(0, Math.min(left, i.balance_cents))
    out[i.id] = take ? centsToInput(take) : ''
    left -= take
  }
  return out
}

/** Record a payment for one client. `partyId`/`invoiceId` pre-select (from an invoice record);
 * `replaces` records again a payment that was voided, linked to it. */
export function RecordPaymentDialog({ open, partyId, invoiceId, replaces, onClose, onSaved }: {
  open: boolean, partyId?: number, invoiceId?: number, replaces?: PaymentOut | null,
  onClose: () => void, onSaved: (p: PaymentOut) => void
}) {
  // Loaded each time it opens: the clients (not sub-vendors) and the invoices.
  const loaded = useLoad(async () => {
    if (!open) return null
    const [parties, invoices] = await Promise.all([api.parties(), api.invoices()])
    return { parties: parties.filter((x) => x.type !== 'sub_vendor'), invoices }
  }, [open], 'Could not load the clients and invoices')
  const parties = loaded.data?.parties ?? []
  const invoices = loaded.data?.invoices ?? null
  const [party, setParty] = useState<number | ''>('')
  const [today] = useState(() => toIsoDay(new Date()))
  const [receivedOn, setReceivedOn] = useState(today)
  const [amount, setAmount] = useState('')
  const [method, setMethod] = useState<ClientPaymentMethod>('ach')
  const [reference, setReference] = useState('')
  const [note, setNote] = useState('')
  const [split, setSplit] = useState<Record<number, string>>({})
  const [failed, setError] = useState('')
  const error = failed || loaded.error
  const [busy, setBusy] = useState(false)

  if (useOpened(open)) {
    setError('')
    setParty(replaces?.party_id ?? partyId ?? '')
    setReceivedOn(replaces?.received_on ?? today)
    setAmount(replaces ? centsToInput(replaces.amount_cents) : '')
    setMethod(replaces?.method ?? 'ach')
    setReference(replaces?.reference ?? '')
    setNote('')
    setSplit({})
  }

  const open_ = useMemo(() => payable((invoices ?? []).filter((i) => i.party_id === party)), [invoices, party])
  const cents = inputToCents(amount) ?? 0
  const currency = open_[0]?.currency ?? 'USD'
  const allocated = open_.reduce((s, i) => s + (inputToCents(split[i.id] ?? '') ?? 0), 0)
  const money = (c: number) => formatMoney(c, currency)

  function changeAmount(value: string) {
    setAmount(value)
    const c = inputToCents(value) ?? 0
    // From an invoice record, the payment goes to that invoice first; otherwise oldest due first.
    const order = invoiceId ? [...open_.filter((i) => i.id === invoiceId), ...open_.filter((i) => i.id !== invoiceId)] : open_
    setSplit(oldestFirst(order, c))
  }

  async function save() {
    setBusy(true)
    setError('')
    try {
      onSaved(await api.recordPayment({
        party_id: party as number, received_on: receivedOn, amount_cents: cents, currency: null, method,
        reference: reference.trim(), note: note.trim(), replaces_payment_id: replaces?.id ?? null,
        allocations: open_.map((i) => ({ invoice_id: i.id, amount_cents: inputToCents(split[i.id] ?? '') ?? 0 }))
          .filter((a) => a.amount_cents > 0),
      }))
    } catch (e) {
      setError(message(e, 'Could not record the payment'))
    } finally {
      setBusy(false)
    }
  }

  const bad = party === '' || cents <= 0 || allocated > cents
    || open_.some((i) => (inputToCents(split[i.id] ?? '') ?? 0) > i.balance_cents)
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>{replaces ? `Record payment #${replaces.id} again` : 'Record a payment'}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 0.5 }}>
          {replaces && (
            <Alert severity="info">This payment replaces void payment #{replaces.id}; both stay in the history.</Alert>
          )}
          {error && <Alert severity="error">{error}</Alert>}
          <Grid container spacing={2}>
            <Grid size={{ xs: 12, sm: 6 }}>
              <TextField select fullWidth label="Client" value={party} disabled={Boolean(replaces) || Boolean(partyId)}
                onChange={(e) => { setParty(Number(e.target.value)); setSplit({}); setAmount('') }}>
                {parties.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
              </TextField>
            </Grid>
            <Grid size={{ xs: 6, sm: 3 }}>
              <TextField type="date" fullWidth label="Received on" value={receivedOn}
                slotProps={{ inputLabel: { shrink: true } }} onChange={(e) => setReceivedOn(e.target.value)} />
            </Grid>
            <Grid size={{ xs: 6, sm: 3 }}>
              <TextField fullWidth label={`Amount (${currency})`} value={amount} inputMode="decimal"
                onChange={(e) => changeAmount(e.target.value)} />
            </Grid>
            <Grid size={{ xs: 6, sm: 3 }}>
              <TextField select fullWidth label="Method" value={method} onChange={(e) => setMethod(e.target.value as ClientPaymentMethod)}>
                {Object.entries(PAYMENT_METHOD).map(([k, v]) => <MenuItem key={k} value={k}>{v}</MenuItem>)}
              </TextField>
            </Grid>
            <Grid size={{ xs: 6, sm: 4 }}>
              <TextField fullWidth label="Reference" value={reference} slotProps={{ htmlInput: { maxLength: 200 } }}
                onChange={(e) => setReference(e.target.value)} />
            </Grid>
            <Grid size={{ xs: 12, sm: 5 }}>
              <TextField fullWidth label="Note (optional)" value={note} slotProps={{ htmlInput: { maxLength: 1000 } }}
                onChange={(e) => setNote(e.target.value)} />
            </Grid>
          </Grid>

          <Box>
            <Typography variant="subtitle2">Apply to invoices</Typography>
            <Typography variant="body2" color="text.secondary">
              Filled in oldest due first; change any amount. What isn’t applied stays unapplied, to allocate later.
            </Typography>
          </Box>
          {party !== '' && invoices === null && <LinearProgress />}
          {party !== '' && invoices && open_.length === 0 && (
            <Typography color="text.secondary">This client has no submitted invoices left to pay.</Typography>
          )}
          {open_.length > 0 && (
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Invoice</TableCell>
                    <TableCell>Due</TableCell>
                    <TableCell align="right">Balance</TableCell>
                    <TableCell align="right" sx={{ width: 160 }}>Apply</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {open_.map((i) => (
                    <TableRow key={i.id}>
                      <TableCell sx={{ fontFamily: 'monospace' }}>{invoiceName(i)}</TableCell>
                      <TableCell>{i.due_date ?? 'No due date yet'}</TableCell>
                      <TableCell align="right">{formatMoney(i.balance_cents, i.currency)}</TableCell>
                      <TableCell align="right">
                        <TextField size="small" value={split[i.id] ?? ''} inputMode="decimal" sx={{ width: 140 }}
                          error={(inputToCents(split[i.id] ?? '') ?? 0) > i.balance_cents}
                          onChange={(e) => setSplit((s) => ({ ...s, [i.id]: e.target.value }))} />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
          {cents > 0 && (
            <Alert severity={allocated > cents ? 'error' : 'info'}>
              Applied {money(allocated)} of {money(cents)}
              {allocated > cents ? ': more than the payment.' : ` · unapplied ${money(cents - allocated)}`}
            </Alert>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={busy || bad} onClick={() => void save()}>Record payment</Button>
      </DialogActions>
    </Dialog>
  )
}

/** Aging buckets per client, with a total row per currency. `unbilled` adds hours and held amounts. */
export function AgingTable({ aging, unbilled = false }: { aging: AgingOut, unbilled?: boolean }) {
  if (aging.rows.length === 0) {
    return <Typography color="text.secondary">{unbilled ? 'Nothing unbilled.' : 'Nothing outstanding.'}</Typography>
  }
  const row = (r: AgingOut['rows'][number], total: boolean) => (
    <TableRow key={`${r.party_id ?? 'all'}-${r.currency}`} sx={total ? { '& td': { fontWeight: 600 } } : undefined}>
      <TableCell>{r.client_name}{aging.totals.length > 1 && total ? ` (${r.currency})` : ''}</TableCell>
      {unbilled && <TableCell align="right">{formatMinutes(r.minutes)}</TableCell>}
      {r.cents.map((c, n) => (
        <TableCell key={n} align="right" sx={{ whiteSpace: 'nowrap', color: c ? undefined : 'text.disabled' }}>
          {c ? formatMoney(c, r.currency) : '—'}
        </TableCell>
      ))}
      <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{formatMoney(r.total_cents, r.currency)}</TableCell>
      {unbilled && (
        <TableCell align="right" sx={{ whiteSpace: 'nowrap', color: r.held_cents ? 'warning.main' : 'text.disabled' }}>
          {r.held_cents ? formatMoney(r.held_cents, r.currency) : '—'}
        </TableCell>
      )}
    </TableRow>
  )
  return (
    <TableContainer>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Client</TableCell>
            {unbilled && <TableCell align="right">Hours</TableCell>}
            {aging.labels.map((l) => <TableCell key={l} align="right">{l}</TableCell>)}
            <TableCell align="right">Total</TableCell>
            {unbilled && <TableCell align="right">Held (above PO cap)</TableCell>}
          </TableRow>
        </TableHead>
        <TableBody>
          {aging.rows.map((r) => row(r, false))}
          {aging.totals.map((r) => row(r, true))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

/** Receivables aging as one stacked bar (UI spec 4.8) with a legend of every bucket and its amount.
 *  One currency per bar: the first total's (a second currency gets its own bar). */
export function AgingBar({ aging }: { aging: AgingOut }) {
  if (aging.totals.length === 0) return <Typography color="text.secondary">Nothing outstanding.</Typography>
  return (
    <Stack spacing={2.5}>
      {aging.totals.map((t) => {
        const parts = t.cents.map((c, n) => ({ c, n, label: aging.labels[n] })).filter((p) => p.c > 0)
        return (
          <Box key={t.currency}>
            <Box sx={{ display: 'flex', gap: '2px', height: 16, borderRadius: 2, overflow: 'hidden' }} role="img"
              aria-label={parts.map((p) => `${p.label}: ${formatMoney(p.c, t.currency)}`).join(', ')}>
              {parts.map((p) => (
                <Box key={p.n} title={`${p.label}: ${formatMoney(p.c, t.currency)}`}
                  sx={{ flex: `${p.c} 0 0`, minWidth: 4, bgcolor: agingRamp[p.n] ?? agingRamp[agingRamp.length - 1] }} />
              ))}
            </Box>
            <Stack spacing={0.75} sx={{ mt: 1.5 }}>
              {parts.map((p) => (
                <Stack key={p.n} direction="row" spacing={1.25} sx={{ alignItems: 'center' }}>
                  <Box sx={{ width: 12, height: 12, borderRadius: 0.75, flexShrink: 0, bgcolor: agingRamp[p.n] ?? agingRamp[agingRamp.length - 1] }} />
                  <Typography variant="body2" sx={{ flex: 1 }}>{p.n >= 2 ? `${p.label} overdue` : p.label}</Typography>
                  <Typography variant="body2" sx={{ fontFamily: font.mono, fontWeight: 600 }}>{formatMoneyShort(p.c, t.currency)}</Typography>
                </Stack>
              ))}
            </Stack>
          </Box>
        )
      })}
    </Stack>
  )
}
