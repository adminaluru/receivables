// Admin: every employee's advances. Approve or reject requests, mark approved ones paid, record
// repayments until settled, and record an advance that was already given outside the app.
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  Alert, Button, Card, Dialog, DialogActions, DialogContent, DialogTitle, InputAdornment, LinearProgress, MenuItem, Stack,
  Tab, Tabs, TextField, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client'
import type { AdvanceCategory, AdvanceOut, PaymentMethod, RepaymentMethod, UserOut } from '../api/types'
import { AdvanceTable } from '../components/Advances'
import { PageHeader } from '../components/PageHeader'
import { ADVANCE_CATEGORIES, PAYMENT_METHODS, REPAYMENT_METHODS, amountError, notFutureError } from '../utils/advances'
import { centsToInput, formatCents, inputToCents, toIsoDay } from '../utils/format'
import { fieldErrors, hasErrors, requiredError } from '../utils/validation'

type View = 'action' | 'outstanding' | 'all'
const today = () => toIsoDay(new Date())
const moneyProps = { slotProps: { input: { startAdornment: <InputAdornment position="start">$</InputAdornment> } } }
const dateProps = { type: 'date', slotProps: { inputLabel: { shrink: true } } } as const

/** A dialog with a form, a submit button and its own error line. */
function FormDialog({ title, submitLabel, onClose, onSubmit, children, intro }: {
  title: string; submitLabel: string; onClose: () => void; intro?: ReactNode
  onSubmit: () => Promise<boolean>; children: ReactNode
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (!(await onSubmit())) setBusy(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save')
      setBusy(false)
    }
  }
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <form noValidate onSubmit={submit}>
        <DialogTitle>{title}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            {intro}
            {error && <Alert severity="error">{error}</Alert>}
            {children}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Saving…' : submitLabel}</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

const who = (a: AdvanceOut) => a.user_name || a.user_email

function RejectDialog({ advance, onClose, onDone }: { advance: AdvanceOut; onClose: () => void; onDone: () => void }) {
  const [comment, setComment] = useState('')
  const [show, setShow] = useState(false)
  const error = requiredError(comment, 'A reason')
  return (
    <FormDialog title={`Reject ${who(advance)}'s advance?`} submitLabel="Reject" onClose={onClose}
      intro={<Typography color="text.secondary">{formatCents(advance.amount_cents)} · {advance.category}. The employee sees your reason.</Typography>}
      onSubmit={async () => {
        if (error) { setShow(true); return false }
        await api.rejectAdvance(advance.id, comment.trim())
        onDone()
        return true
      }}>
      <TextField label="Reason" required multiline minRows={2} autoFocus value={comment}
        onChange={(e) => setComment(e.target.value)} {...fieldErrors({ comment: error }, show)('comment')} />
    </FormDialog>
  )
}

function PaidDialog({ advance, onClose, onDone }: { advance: AdvanceOut; onClose: () => void; onDone: () => void }) {
  const [v, setV] = useState({ paid_on: today(), payment_method: 'Bank transfer' as PaymentMethod, payment_reference: '' })
  const [show, setShow] = useState(false)
  const errors = { paid_on: notFutureError(v.paid_on, 'Paid date') }
  return (
    <FormDialog title={`Mark ${formatCents(advance.amount_cents)} paid to ${who(advance)}`} submitLabel="Mark paid" onClose={onClose}
      onSubmit={async () => {
        if (hasErrors(errors)) { setShow(true); return false }
        await api.markAdvancePaid(advance.id, v)
        onDone()
        return true
      }}>
      <TextField label="Paid on" required {...dateProps} value={v.paid_on}
        onChange={(e) => setV({ ...v, paid_on: e.target.value })} {...fieldErrors(errors, show)('paid_on')} />
      <TextField select label="Payment method" value={v.payment_method}
        onChange={(e) => setV({ ...v, payment_method: e.target.value as PaymentMethod })}>
        {PAYMENT_METHODS.map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}
      </TextField>
      <TextField label="Reference" helperText="Optional, e.g. transfer or check number" value={v.payment_reference}
        onChange={(e) => setV({ ...v, payment_reference: e.target.value })} />
    </FormDialog>
  )
}

function RepaymentDialog({ advance, onClose, onDone }: { advance: AdvanceOut; onClose: () => void; onDone: () => void }) {
  const [v, setV] = useState({ amount: centsToInput(advance.balance_cents), repaid_on: today(), method: 'Deducted from pay' as RepaymentMethod, note: '' })
  const [show, setShow] = useState(false)
  const errors = {
    amount: amountError(v.amount, advance.balance_cents),
    repaid_on: notFutureError(v.repaid_on, 'Date') || (advance.paid_on && v.repaid_on < advance.paid_on ? "Can't be before the advance was paid" : ''),
  }
  const err = fieldErrors(errors, show)
  return (
    <FormDialog title={`Record a repayment from ${who(advance)}`} submitLabel="Record repayment" onClose={onClose}
      intro={<Typography color="text.secondary">Outstanding: <strong>{formatCents(advance.balance_cents)}</strong> of {formatCents(advance.amount_cents)}. When it reaches $0 the advance is settled.</Typography>}
      onSubmit={async () => {
        if (hasErrors(errors)) { setShow(true); return false }
        await api.recordRepayment(advance.id, { amount_cents: inputToCents(v.amount)!, repaid_on: v.repaid_on, method: v.method, note: v.note.trim() })
        onDone()
        return true
      }}>
      <TextField label="Amount" required autoFocus value={v.amount} onChange={(e) => setV({ ...v, amount: e.target.value })} {...moneyProps} {...err('amount')} />
      <TextField label="Date" required {...dateProps} value={v.repaid_on} onChange={(e) => setV({ ...v, repaid_on: e.target.value })} {...err('repaid_on')} />
      <TextField select label="How" value={v.method} onChange={(e) => setV({ ...v, method: e.target.value as RepaymentMethod })}>
        {REPAYMENT_METHODS.map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}
      </TextField>
      <TextField label="Note" helperText="Optional, e.g. which pay period" value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} />
    </FormDialog>
  )
}

function RecordDialog({ users, onClose, onDone }: { users: UserOut[]; onClose: () => void; onDone: () => void }) {
  const [v, setV] = useState({
    user_id: '', category: '' as AdvanceCategory | '', amount: '', reason: '', paid_on: today(),
    payment_method: 'Bank transfer' as PaymentMethod, payment_reference: '',
  })
  const [show, setShow] = useState(false)
  const errors = {
    user_id: v.user_id ? '' : 'Choose an employee',
    category: v.category ? '' : 'Choose a category',
    amount: amountError(v.amount),
    reason: requiredError(v.reason, 'Reason'),
    paid_on: notFutureError(v.paid_on, 'Paid date'),
  }
  const err = fieldErrors(errors, show)
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  return (
    <FormDialog title="Record an advance already given" submitLabel="Record advance" onClose={onClose}
      intro={<Typography color="text.secondary">For an advance agreed and paid outside the app. It is recorded as paid; add repayments as they come in.</Typography>}
      onSubmit={async () => {
        if (hasErrors(errors)) { setShow(true); return false }
        await api.recordAdvance({
          user_id: Number(v.user_id), category: v.category as AdvanceCategory, amount_cents: inputToCents(v.amount)!,
          reason: v.reason.trim(), paid_on: v.paid_on, payment_method: v.payment_method, payment_reference: v.payment_reference.trim(),
        })
        onDone()
        return true
      }}>
      <TextField select label="Employee" required value={v.user_id} onChange={set('user_id')} {...err('user_id')}>
        {users.filter((u) => u.is_active).map((u) => <MenuItem key={u.id} value={String(u.id)}>{u.full_name || u.email}</MenuItem>)}
      </TextField>
      <TextField select label="Category" required value={v.category} onChange={set('category')} {...err('category')}>
        {ADVANCE_CATEGORIES.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
      </TextField>
      <TextField label="Amount" required value={v.amount} onChange={set('amount')} {...moneyProps} {...err('amount')} />
      <TextField label="Reason" required multiline minRows={2} value={v.reason} onChange={set('reason')} {...err('reason')} />
      <TextField label="Paid on" required {...dateProps} value={v.paid_on} onChange={set('paid_on')} {...err('paid_on')} />
      <TextField select label="Payment method" value={v.payment_method} onChange={set('payment_method')}>
        {PAYMENT_METHODS.map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}
      </TextField>
      <TextField label="Reference" helperText="Optional" value={v.payment_reference} onChange={set('payment_reference')} />
    </FormDialog>
  )
}

type Pending = { kind: 'reject' | 'paid' | 'repay'; advance: AdvanceOut } | { kind: 'record' } | null

export function AdminAdvancesPage() {
  const [all, setAll] = useState<AdvanceOut[] | null>(null)
  const [users, setUsers] = useState<UserOut[]>([])
  const [view, setView] = useState<View>('action')
  const [pending, setPending] = useState<Pending>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(() => {
    api.advances('all').then(setAll).catch((e) => setError(e instanceof Error ? e.message : 'Could not load advances'))
  }, [])
  useEffect(() => {
    load()
    api.listUsers().then(setUsers).catch(() => setUsers([]))
  }, [load])

  const done = (message: string) => () => { setPending(null); setNotice(message); load() }

  async function approve(a: AdvanceOut) {
    setError('')
    try {
      await api.approveAdvance(a.id)
      setNotice(`Approved ${formatCents(a.amount_cents)} for ${who(a)}. Mark it paid once the money is sent.`)
      load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not approve')
    }
  }

  const needsAction = (all ?? []).filter((a) => a.status === 'requested' || a.status === 'approved')
  const outstanding = (all ?? []).filter((a) => a.status === 'paid')
  const shown = view === 'action' ? needsAction : view === 'outstanding' ? outstanding : all ?? []
  const owed = outstanding.reduce((sum, a) => sum + a.balance_cents, 0)

  const actions = (a: AdvanceOut) => (
    <>
      {a.status === 'requested' && <Button size="small" variant="contained" onClick={() => approve(a)}>Approve</Button>}
      {a.status === 'approved' && <Button size="small" variant="contained" onClick={() => setPending({ kind: 'paid', advance: a })}>Mark paid</Button>}
      {(a.status === 'requested' || a.status === 'approved') &&
        <Button size="small" color="error" onClick={() => setPending({ kind: 'reject', advance: a })}>Reject</Button>}
      {a.status === 'paid' && <Button size="small" variant="contained" onClick={() => setPending({ kind: 'repay', advance: a })}>Record repayment</Button>}
    </>
  )

  return (
    <Stack spacing={2}>
      <PageHeader title="Advances" subtitle="Approve requests, record payouts and repayments, and see what is still owed."
        actions={<Button variant="contained" startIcon={<AddIcon />} onClick={() => setPending({ kind: 'record' })}>Record advance</Button>} />
      {error && <Alert severity="error">{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
      <Card>
        <Tabs value={view} onChange={(_e, v: View) => setView(v)} sx={{ px: 1.5, borderBottom: 1, borderColor: 'divider' }}>
          <Tab value="action" label={`Needs action${all ? ` (${needsAction.length})` : ''}`} />
          <Tab value="outstanding" label={`Outstanding${all ? ` (${formatCents(owed)})` : ''}`} />
          <Tab value="all" label="All" />
        </Tabs>
        {!all ? (!error && <LinearProgress />) : (
          <AdvanceTable advances={shown} showEmployee actions={actions}
            empty={view === 'action' ? 'No requests waiting.' : view === 'outstanding' ? 'Nothing outstanding.' : 'No advances yet.'} />
        )}
      </Card>
      <Typography variant="caption" color="text.secondary">Click an advance to see its details and actions.</Typography>

      {pending?.kind === 'reject' && <RejectDialog advance={pending.advance} onClose={() => setPending(null)} onDone={done('The advance was rejected.')} />}
      {pending?.kind === 'paid' && <PaidDialog advance={pending.advance} onClose={() => setPending(null)} onDone={done('Marked as paid. It now counts as outstanding until repaid.')} />}
      {pending?.kind === 'repay' && <RepaymentDialog advance={pending.advance} onClose={() => setPending(null)} onDone={done('Repayment recorded.')} />}
      {pending?.kind === 'record' && <RecordDialog users={users} onClose={() => setPending(null)} onDone={done('Advance recorded.')} />}
    </Stack>
  )
}
