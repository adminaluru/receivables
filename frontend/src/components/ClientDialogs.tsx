// The dialogs for clients and assignments (Billing › Assignments and POs and the client page):
// add or edit a client (party), add or edit an assignment, and an assignment's bill-rate history.
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Autocomplete, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress, MenuItem, Stack,
  Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { Assignment, AssignmentIn, BillRateOut, EngagementType, Party, PartyIn, PartyType, UserOut } from '../api/types'
import { PARTY_TYPES } from '../utils/clients'

const TIME_ZONES: string[] = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : []
import { formatDay, formatPay, inputToCents, toIsoDay } from '../utils/format'


const ENGAGEMENT: Record<EngagementType, string> = { w2: 'W2', c2c: 'C2C', 1099: '1099' }
const ENGAGEMENT_HELP: Record<EngagementType, string> = {
  w2: 'W2 employee', c2c: 'C2C: paid through a sub-vendor', 1099: '1099 independent contractor',
}

const fullDate = (iso: string) => formatDay(iso, { month: 'short', day: 'numeric', year: 'numeric' })
const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

interface PartyDialogProps {
  party: Party | null
  parties: Party[]
  onClose: () => void
  onSaved: () => void
}

export function PartyDialog({ party, parties, onClose, onSaved }: PartyDialogProps) {
  const [form, setForm] = useState<PartyIn>({
    name: party?.name ?? '', type: party?.type ?? 'client', legal_name: party?.legal_name ?? '',
    address: party?.address ?? '', parent_party_id: party?.parent_party_id ?? null, time_zone: party?.time_zone ?? '',
  })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<PartyIn>) => setForm((f) => ({ ...f, ...patch }))

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await (party ? api.updateParty(party.id, form) : api.createParty(form))
      onSaved()
    } catch (err) {
      setError(message(err, 'Could not save the client'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" slotProps={{ paper: { component: 'form', onSubmit: save } }}>
      <DialogTitle>{party ? `Edit ${party.name}` : 'Add a client'}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField label="Name" value={form.name} required autoFocus onChange={(e) => set({ name: e.target.value })}
            slotProps={{ htmlInput: { maxLength: 200 } }} />
          <TextField select label="Type" value={form.type} onChange={(e) => set({ type: e.target.value as PartyType })}>
            {(Object.keys(PARTY_TYPES) as PartyType[]).map((t) => <MenuItem key={t} value={t}>{PARTY_TYPES[t]}</MenuItem>)}
          </TextField>
          <TextField select label="Works through" value={form.parent_party_id ?? ''}
            helperText="For vendor chains: the prime vendor or sub-vendor this client is reached through."
            onChange={(e) => set({ parent_party_id: e.target.value === '' ? null : Number(e.target.value) })}>
            <MenuItem value="">No one (direct)</MenuItem>
            {parties.filter((p) => p.id !== party?.id).map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
          </TextField>
          <TextField label="Legal name" value={form.legal_name} helperText="As it appears on invoices."
            onChange={(e) => set({ legal_name: e.target.value })} slotProps={{ htmlInput: { maxLength: 200 } }} />
          <TextField label="Address" value={form.address} multiline minRows={2}
            onChange={(e) => set({ address: e.target.value })} slotProps={{ htmlInput: { maxLength: 2000 } }} />
          <Autocomplete
            options={!form.time_zone || TIME_ZONES.includes(form.time_zone) ? TIME_ZONES : [form.time_zone, ...TIME_ZONES]}
            value={form.time_zone || null} onChange={(_e, value) => set({ time_zone: value ?? '' })}
            renderInput={(params) => (
              <TextField {...params} label="Client's time zone"
                helperText="Reminders and accepted agent emails go out once a day at the send time in this zone. Empty = the company's time zone." />
            )} />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="contained" disabled={busy || !form.name.trim()}>Save</Button>
      </DialogActions>
    </Dialog>
  )
}

interface AssignmentDialogProps {
  assignment: Assignment | null
  parties: Party[]
  people: UserOut[]
  /** A new assignment's client, pre-selected (from the client page). */
  defaultPartyId?: number
  onClose: () => void
  onSaved: () => void
}

export function AssignmentDialog({ assignment, parties, people, defaultPartyId, onClose, onSaved }: AssignmentDialogProps) {
  // engagement_type '' = not picked yet: required before saving (older assignments start as not set).
  const [form, setForm] = useState<Omit<AssignmentIn, 'engagement_type'> & { engagement_type: EngagementType | '' }>(() => ({
    user_id: assignment?.user_id ?? 0, party_id: assignment?.party_id ?? defaultPartyId ?? 0,
    start_date: assignment?.start_date ?? toIsoDay(new Date()), end_date: assignment?.end_date ?? null,
    engagement_type: assignment?.engagement_type ?? '', pay_to_party_id: assignment?.pay_to_party_id ?? null,
    project_name: assignment?.project_name ?? '',
  }))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }))
  const datesWrong = form.end_date !== null && form.end_date < form.start_date
  const c2c = form.engagement_type === 'c2c'
  const subVendors = parties.filter((p) => p.type === 'sub_vendor')
  // Deactivated people stay listed only when they are already on this assignment.
  const choices = people.filter((u) => u.is_active || u.id === assignment?.user_id)

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (form.engagement_type === '') return
      const body: AssignmentIn = { ...form, engagement_type: form.engagement_type, pay_to_party_id: c2c ? form.pay_to_party_id : null }
      await (assignment ? api.updateAssignment(assignment.id, body) : api.createAssignment(body))
      onSaved()
    } catch (err) {
      setError(message(err, 'Could not save the assignment'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" slotProps={{ paper: { component: 'form', onSubmit: save } }}>
      <DialogTitle>{assignment ? 'Edit assignment' : 'Add an assignment'}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField select label="Person" value={form.user_id || ''} required
            onChange={(e) => set({ user_id: Number(e.target.value) })}>
            {choices.map((u) => <MenuItem key={u.id} value={u.id}>{u.full_name || u.email}</MenuItem>)}
          </TextField>
          <TextField select label="Client" value={form.party_id || ''} required
            onChange={(e) => set({ party_id: Number(e.target.value) })}>
            {parties.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
          </TextField>
          <TextField select label="Engagement type" value={form.engagement_type} required
            helperText={assignment && !assignment.engagement_type ? 'Not set yet: pick one to save this assignment.' : 'Recorded only for now.'}
            onChange={(e) => set({ engagement_type: e.target.value as EngagementType })}>
            {(Object.keys(ENGAGEMENT) as EngagementType[]).map((t) => <MenuItem key={t} value={t}>{ENGAGEMENT_HELP[t]}</MenuItem>)}
          </TextField>
          {c2c && (
            <TextField select label="Pay-to sub-vendor" value={form.pay_to_party_id ?? ''} required
              helperText={subVendors.length ? 'The sub-vendor paid for the work.' : 'Add the sub-vendor as a client of type Sub-vendor first.'}
              onChange={(e) => set({ pay_to_party_id: Number(e.target.value) })}>
              {subVendors.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
            </TextField>
          )}
          <TextField label="Project" value={form.project_name} helperText="Optional. Shown on the employee’s profile."
            slotProps={{ htmlInput: { maxLength: 200 } }} onChange={(e) => set({ project_name: e.target.value })} />
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            <TextField type="date" label="Start date" value={form.start_date} required fullWidth
              onChange={(e) => set({ start_date: e.target.value })} slotProps={{ inputLabel: { shrink: true } }} />
            <TextField type="date" label="End date" value={form.end_date ?? ''} fullWidth
              error={datesWrong} helperText={datesWrong ? 'The end date can’t be before the start date.' : 'Leave empty if ongoing.'}
              onChange={(e) => set({ end_date: e.target.value || null })} slotProps={{ inputLabel: { shrink: true } }} />
          </Stack>
          <Box>
            <Typography variant="caption" color="text.secondary">
              A person can be on more than one client at the same time.
            </Typography>
          </Box>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="contained"
          disabled={busy || !form.user_id || !form.party_id || !form.start_date || datesWrong || !form.engagement_type
            || (c2c && !form.pay_to_party_id)}>
          Save
        </Button>
      </DialogActions>
    </Dialog>
  )
}

/** An assignment's bill-rate history (newest first) and "Add a rate". Rates are never edited: a
 *  rate on a date that already has one replaces it, and both stay listed. */
export function BillRatesDialog({ assignment, onClose, onChanged }: { assignment: Assignment, onClose: () => void, onChanged: () => void }) {
  const [rows, setRows] = useState<BillRateOut[] | null>(null)
  const [amount, setAmount] = useState('')
  const [from, setFrom] = useState(() => toIsoDay(new Date()))
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.billRates(assignment.id).then(setRows).catch((e) => setError(message(e, 'Could not load the rates')))
  }, [assignment.id])

  const cents = inputToCents(amount)
  const replacing = rows?.some((r) => r.effective_from === from) ?? false

  async function add(e: FormEvent) {
    e.preventDefault()
    if (!cents) return
    setBusy(true)
    setError('')
    try {
      setRows(await api.addBillRate(assignment.id, { rate_cents: cents, effective_from: from, reason: reason.trim() }))
      setAmount('')
      setReason('')
      onChanged()
    } catch (err) {
      setError(message(err, 'Could not add the rate'))
    } finally {
      setBusy(false)
    }
  }

  const byId = new Map((rows ?? []).map((r) => [r.id, r]))
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>Bill rates · {assignment.user_name || assignment.user_email} at {assignment.party_name}</DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
          {rows === null && !error && <LinearProgress />}
          {rows && rows.length === 0 && <Typography color="text.secondary">No bill rate yet.</Typography>}
          {rows && rows.length > 0 && (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>From</TableCell>
                  <TableCell align="right">Rate</TableCell>
                  <TableCell>Reason</TableCell>
                  <TableCell>Added</TableCell>
                  <TableCell />
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{fullDate(r.effective_from)}</TableCell>
                    <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{formatPay(r.rate_cents)}/h</TableCell>
                    <TableCell>
                      {r.reason}
                      {r.replaces !== null && (
                        <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                          Replaces {formatPay(byId.get(r.replaces)?.rate_cents ?? null)}/h on the same date
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell sx={{ color: 'text.secondary' }}>
                      {r.created_by_email}
                      <Typography variant="caption" sx={{ display: 'block' }}>{fullDate(r.created_at.slice(0, 10))}</Typography>
                    </TableCell>
                    <TableCell>{r.in_force && <Chip size="small" color="success" label="In force" />}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          <Box component="form" onSubmit={add}>
            <Typography variant="subtitle2" gutterBottom>Add a rate</Typography>
            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'flex-start' } }}>
              <TextField label="Rate $ per hour" value={amount} placeholder="e.g. 75.00" required
                error={amount !== '' && !cents} slotProps={{ htmlInput: { inputMode: 'decimal' } }}
                onChange={(e) => setAmount(e.target.value)} />
              <TextField type="date" label="From" value={from} required slotProps={{ inputLabel: { shrink: true } }}
                onChange={(e) => setFrom(e.target.value)} />
              <TextField label="Reason" value={reason} required fullWidth placeholder="e.g. Contract signed"
                slotProps={{ htmlInput: { maxLength: 1000 } }} onChange={(e) => setReason(e.target.value)} />
            </Stack>
            {replacing && (
              <Alert severity="info" sx={{ mt: 1.5 }}>
                There is already a rate from {fullDate(from)}. This one replaces it; both stay in the history.
              </Alert>
            )}
            <Button type="submit" variant="contained" sx={{ mt: 1.5 }} disabled={busy || !cents || !reason.trim() || !from}>
              Add rate
            </Button>
          </Box>
          <Typography variant="caption" color="text.secondary">
            Rates are never edited. Employees never see bill rates or the spread. Pay uses the employee’s approved pay rate.
          </Typography>
        </Stack>
      </DialogContent>
      <DialogActions><Button onClick={onClose}>Close</Button></DialogActions>
    </Dialog>
  )
}
