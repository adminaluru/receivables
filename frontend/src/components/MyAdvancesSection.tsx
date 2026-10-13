// The employee's advances, shown on Overview under the charts: every advance with its repayments,
// a Request advance button, and cancel for a request that hasn't been decided yet. The totals are
// the "Advance paid" card next to Expenses at the top of Overview.
import { useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, InputAdornment, MenuItem, Stack,
  TextField, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client'
import type { AdvanceCategory, AdvanceSummary } from '../api/types'
import { ADVANCE_CATEGORIES, amountError } from '../utils/advances'
import { inputToCents } from '../utils/format'
import { fieldErrors, hasErrors, requiredError } from '../utils/validation'
import { AdvanceTable } from './Advances'

function RequestDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [values, setValues] = useState({ category: '' as AdvanceCategory | '', amount: '', reason: '', needed_by: '' })
  const [showErrors, setShowErrors] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const errors = {
    category: values.category ? '' : 'Choose a category',
    amount: amountError(values.amount),
    reason: requiredError(values.reason, 'Reason'),
  }
  const err = fieldErrors(errors, showErrors)
  const set = (field: keyof typeof values) => (e: { target: { value: string } }) => setValues((v) => ({ ...v, [field]: e.target.value }))

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (hasErrors(errors)) { setShowErrors(true); return }
    setBusy(true)
    setError('')
    try {
      await api.requestAdvance({
        category: values.category as AdvanceCategory, amount_cents: inputToCents(values.amount)!,
        reason: values.reason.trim(), needed_by: values.needed_by || null,
      })
      onSaved()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send the request')
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <form noValidate onSubmit={submit}>
        <DialogTitle>Request an advance</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <TextField select label="Category" required value={values.category} onChange={set('category')} {...err('category')}>
              {ADVANCE_CATEGORIES.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
            </TextField>
            <TextField label="Amount" required value={values.amount} onChange={set('amount')} {...err('amount')}
              slotProps={{ input: { startAdornment: <InputAdornment position="start">$</InputAdornment> } }} />
            <TextField label="Reason" required multiline minRows={2} value={values.reason} onChange={set('reason')} {...err('reason')}
              placeholder="e.g. Hotel and travel for the client visit in Dallas" />
            <TextField label="Needed by" type="date" value={values.needed_by} onChange={set('needed_by')}
              slotProps={{ inputLabel: { shrink: true } }} helperText="Optional" />
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Sending…' : 'Send request'}</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

/** `onChanged` reloads the advances (and with them the Advance paid card). */
export function MyAdvancesSection({ summary, onChanged }: { summary: AdvanceSummary; onChanged: () => void }) {
  const [requesting, setRequesting] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  async function cancel(id: number) {
    setError('')
    try {
      await api.cancelAdvance(id)
      setNotice('Your request was cancelled.')
      onChanged()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not cancel the request')
    }
  }

  return (
    <Card>
      <CardContent sx={{ pb: 0 }}>
        <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
          <div>
            <Typography variant="subtitle1">Advances</Typography>
            <Typography variant="body2" color="text.secondary">Money the company has advanced to you, and what is still outstanding.</Typography>
          </div>
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setRequesting(true)}>Request advance</Button>
        </Stack>
        {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mt: 2 }} onClose={() => setNotice('')}>{notice}</Alert>}
      </CardContent>
      <AdvanceTable advances={summary.advances} empty="No advances yet. Use Request advance to ask for one."
        actions={(a) => a.status === 'requested'
          ? <Button size="small" color="error" onClick={() => cancel(a.id)}>Cancel request</Button>
          : null} />
      {requesting && (
        <RequestDialog onClose={() => setRequesting(false)}
          onSaved={() => { setRequesting(false); setNotice('Request sent. An admin will review it.'); onChanged() }} />
      )}
    </Card>
  )
}
