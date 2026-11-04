// Admin: is a submitted receipt reimbursable only, or also billed to a client? Shows the part the
// client pays for (its policy's categories), the markup and the billed amount, and lets an admin
// change the tag with a reason (audited).
import { useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, TextField,
  Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { ReceiptBillingOut } from '../api/types'
import { formatCents } from '../utils/format'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

export function ReceiptBillingCard({ userId, receiptId }: { userId: number, receiptId: number }) {
  const [billing, setBilling] = useState<ReceiptBillingOut | null>(null)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)

  useEffect(() => {
    api.userReceiptBilling(userId, receiptId)
      .then(setBilling)
      .catch((e) => setError(message(e, 'Could not load billing')))
  }, [userId, receiptId])

  if (error) return <Alert severity="error">{error}</Alert>
  if (!billing) return null
  const billable = billing.expense_kind === 'billable'

  return (
    <Card variant="outlined">
      <CardContent>
        <Stack spacing={1}>
          <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center' }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
              {billable ? `Billable to ${billing.client_name}` : 'Reimbursable only'}
            </Typography>
            <Button size="small" onClick={() => setEditing(true)}>Change</Button>
          </Stack>
          <Typography variant="body2" color="text.secondary">
            {billable ? 'Reimbursed to the employee and billed to the client.' : 'Reimbursed to the employee; not billed.'}
          </Typography>
          {billable && (
            <Typography variant="body2">
              Client's part {formatCents(billing.cost_cents)} + markup {billing.markup_pct}% {formatCents(billing.markup_cents)}
              {' '}= <strong>{formatCents(billing.billed_cents)}</strong> {billing.currency}
            </Typography>
          )}
        </Stack>
      </CardContent>
      {editing && (
        <ChangeDialog billing={billing} onClose={() => setEditing(false)}
          onSave={async (billTo, reason) => {
            setBilling(await api.setUserReceiptBilling(userId, receiptId, { bill_assignment_id: billTo, reason }))
            setEditing(false)
          }} />
      )}
    </Card>
  )
}

interface ChangeDialogProps {
  billing: ReceiptBillingOut
  onClose: () => void
  onSave: (billTo: number | null, reason: string) => Promise<void>
}

function ChangeDialog({ billing, onClose, onSave }: ChangeDialogProps) {
  const [billTo, setBillTo] = useState(billing.bill_assignment_id === null ? '' : String(billing.bill_assignment_id))
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function save() {
    if (reason.trim().length < 3) return setError('Give a reason')
    setBusy(true)
    setError('')
    try {
      await onSave(billTo ? Number(billTo) : null, reason.trim())
    } catch (e) {
      setError(message(e, 'Could not save'))
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>Change expense</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField select label="Expense" value={billTo} onChange={(e) => setBillTo(e.target.value)}
            slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}>
            <MenuItem value="">Reimbursable only</MenuItem>
            {billing.options.map((o) => (
              <MenuItem key={o.assignment_id} value={String(o.assignment_id)} disabled={o.expenses_billable === 'no'}>
                Bill to {o.client_name}{o.project_name ? ` · ${o.project_name}` : ''}
                {o.expenses_billable === 'no' ? ' (doesn\'t pay for expenses)' : ''}
              </MenuItem>
            ))}
          </TextField>
          <TextField label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} required multiline minRows={2}
            slotProps={{ htmlInput: { maxLength: 500 } }} />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={save} disabled={busy}>Save</Button>
      </DialogActions>
    </Dialog>
  )
}
