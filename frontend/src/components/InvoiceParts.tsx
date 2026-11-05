// Small pieces shared by the invoice screens (Phase 3 Step 7): the status chip and the
// "Periods to build" card. Step 9 brings the screens to the board designs (UI spec 4.6–4.8).
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress, Stack,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { InvoiceDisplayStatus, InvoiceOut, PeriodToBuildOut } from '../api/types'
import { formatCents, formatMinutes, formatMoney } from '../utils/format'
import { INVOICE_STATUS, message, period } from '../utils/invoices'
import { useOpened } from './useOpened'

type ChipInvoice = Pick<InvoiceOut, 'display_status' | 'paid_cents' | 'balance_cents' | 'total_cents' | 'currency'>

/** The invoice's status; an overdue one that is partly paid also says how much is left. */
export function InvoiceStatusChip({ invoice }: { invoice: ChipInvoice }) {
  const status: InvoiceDisplayStatus = invoice.display_status
  const s = INVOICE_STATUS[status] ?? { label: status, color: 'default' as const }
  const label = status === 'overdue' && invoice.paid_cents > 0
    ? `${s.label} · partially paid: ${formatMoney(invoice.balance_cents, invoice.currency)} of ${formatMoney(invoice.total_cents, invoice.currency)} remaining`
    : s.label
  return <Chip size="small" label={label} color={s.color} variant={status === 'void' ? 'outlined' : 'filled'} />
}

/** A build that bills a period before every day is confirmed needs a reason (audited). */
export function PartialBuildDialog({ open, missing, onCancel, onConfirm }: {
  open: boolean, missing: string[], onCancel: () => void, onConfirm: (reason: string) => void
}) {
  const [reason, setReason] = useState('')
  if (useOpened(open)) setReason('')
  return (
    <Dialog open={open} onClose={onCancel} fullWidth maxWidth="sm">
      <DialogTitle>Invoice before every day is confirmed?</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 0.5 }}>
          <Typography variant="body2">
            Only what is confirmed now goes on the invoice. The rest can be billed later on a supplementary invoice.
          </Typography>
          {missing.length > 0 && (
            <Alert severity="warning">
              {missing.map((m) => <Box key={m}>{m}</Box>)}
            </Alert>
          )}
          <TextField label="Reason (kept in the audit trail)" value={reason} multiline minRows={2} autoFocus
            slotProps={{ htmlInput: { maxLength: 500 } }} onChange={(e) => setReason(e.target.value)} />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onCancel}>Cancel</Button>
        <Button variant="contained" disabled={reason.trim().length < 3} onClick={() => onConfirm(reason.trim())}>
          Build partial invoice
        </Button>
      </DialogActions>
    </Dialog>
  )
}

/** Ended billing periods with something left to bill: Build makes (or rebuilds) the client's
 * invoices for the period, one per PO and one for hours without a PO. */
export function PeriodsToBuildCard({ onBuilt }: { onBuilt: () => void }) {
  const navigate = useNavigate()
  const [rows, setRows] = useState<PeriodToBuildOut[] | null>(null)
  const [partial, setPartial] = useState<PeriodToBuildOut | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    api.periodsToBuild().then(setRows).catch((e) => setError(message(e, 'Could not load the periods to build')))
  }, [])
  useEffect(() => { load() }, [load])

  async function build(p: PeriodToBuildOut, reason = '') {
    setPartial(null)
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const built: InvoiceOut[] = await api.buildInvoices({
        party_id: p.party_id, period_start: p.period_start, partial: !p.complete, reason })
      if (built.length === 1) {
        navigate(`/admin/invoices/${built[0].id}`)
        return
      }
      setNotice(`${built.length} invoices built for ${p.client_name}.`)
      load()
      onBuilt()
    } catch (e) {
      setError(message(e, 'Could not build the invoices'))
    } finally {
      setBusy(false)
    }
  }

  const ready = rows?.filter((r) => r.complete).length ?? 0
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Periods to build</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Billing periods that have ended with confirmed hours or billable expenses not invoiced yet.
          {rows && ` ${ready} of ${rows.length} ${rows.length === 1 ? 'is' : 'are'} fully confirmed.`}
        </Typography>
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mb: 1.5 }} onClose={() => setNotice('')}>{notice}</Alert>}
        {rows === null && !error && <LinearProgress />}
        {busy && <LinearProgress sx={{ mb: 1 }} />}
        {rows && rows.length === 0 && <Typography color="text.secondary">Nothing left to bill for ended periods.</Typography>}
        {rows && rows.length > 0 && (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Client</TableCell>
                  <TableCell>Period</TableCell>
                  <TableCell align="right">Hours</TableCell>
                  <TableCell align="right">Amount</TableCell>
                  <TableCell>Confirmed</TableCell>
                  <TableCell />
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={`${r.party_id}-${r.period_start}`}>
                    <TableCell>{r.client_name}</TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{period(r.period_start, r.period_end)}</TableCell>
                    <TableCell align="right">{formatMinutes(r.minutes)}</TableCell>
                    <TableCell align="right">
                      {formatCents(r.amount_cents + r.expense_cents)}
                      {r.expense_cents > 0 && (
                        <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                          incl. {formatCents(r.expense_cents)} expenses
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>
                      {r.complete
                        ? <Chip size="small" color="success" label="Every day" />
                        : (
                          <>
                            <Chip size="small" color="warning" label="Not yet" />
                            {r.missing.slice(0, 2).map((m) => (
                              <Typography key={m} variant="caption" color="text.secondary" sx={{ display: 'block' }}>{m}</Typography>
                            ))}
                          </>
                        )}
                    </TableCell>
                    <TableCell align="right">
                      <Button size="small" variant={r.complete ? 'contained' : 'outlined'} disabled={busy}
                        onClick={() => (r.complete ? void build(r) : setPartial(r))}>
                        {r.complete ? 'Build' : 'Build partial…'}
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </CardContent>
      <PartialBuildDialog open={partial !== null} missing={partial?.missing ?? []} onCancel={() => setPartial(null)}
        onConfirm={(reason) => partial && void build(partial, reason)} />
    </Card>
  )
}
