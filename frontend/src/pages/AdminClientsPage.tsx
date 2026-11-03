// Billing › Clients and assignments (Phase 2 of UI spec 4.5): the companies the firm bills or works
// through (with the party each works through, for vendor chains), and which employee is placed with
// which client, when, on what engagement (W2 / C2C / 1099) and bill rate, and the hours without a
// client that need one. Each client has contacts, default recipients and client email (Phase 3
// Step 3). Admins and the owner only: employees never see bill rates or the spread.
// Phase 3 turns this into Assignments and POs.
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel,
  LinearProgress, MenuItem, Stack, Switch, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField,
  Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client'
import type {
  Assignment, AssignmentIn, BillRateOut, EngagementType, Party, PartyIn, PartyType, UserOut,
} from '../api/types'
import { ClientContactsDialog } from '../components/ClientContactsDialog'
import { BillableExpensesCard } from '../components/BillableExpensesCard'
import { InternalBccCard } from '../components/InternalBccCard'
import { PageHeader } from '../components/PageHeader'
import { ProfileClientsHelper } from '../components/ProfileClientsHelper'
import { PurchaseOrdersCard } from '../components/PurchaseOrdersCard'
import { UnassignedHoursCard } from '../components/UnassignedHoursCard'
import { formatDay, formatPay, inputToCents, toIsoDay } from '../utils/format'

const PARTY_TYPES: Record<PartyType, string> = {
  client: 'Client',
  prime_vendor: 'Prime vendor',
  sub_vendor: 'Sub-vendor',
  end_client_reference: 'End client (reference)',
}

const ENGAGEMENT: Record<EngagementType, string> = { w2: 'W2', c2c: 'C2C', 1099: '1099' }
const ENGAGEMENT_HELP: Record<EngagementType, string> = {
  w2: 'W2 employee', c2c: 'C2C: paid through a sub-vendor', 1099: '1099 independent contractor',
}

/** The spread (bill rate minus the approved pay rate, before employer costs), or why there is none. */
function spreadText(a: Assignment): string {
  switch (a.spread_status) {
    case 'ok': {
      const pct = a.bill_rate_cents ? Math.round(((a.spread_cents ?? 0) / a.bill_rate_cents) * 100) : 0
      return `${formatPay(a.spread_cents)}/h (${pct}%)`
    }
    case 'c2c': return 'Not available: sub-vendor rate not recorded'
    case 'no_bill_rate': return 'No bill rate yet'
    case 'no_pay_rate': return 'No approved pay rate'
  }
}

const fullDate = (iso: string) => formatDay(iso, { month: 'short', day: 'numeric', year: 'numeric' })
const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

function assignmentStatus(a: Assignment, today: string): { label: string, color: 'success' | 'info' | 'default' } {
  if (a.start_date > today) return { label: `Starts ${fullDate(a.start_date)}`, color: 'info' }
  if (a.end_date !== null && a.end_date < today) return { label: 'Ended', color: 'default' }
  return { label: 'Active', color: 'success' }
}

export function AdminClientsPage() {
  const [parties, setParties] = useState<Party[] | null>(null)
  const [assignments, setAssignments] = useState<Assignment[] | null>(null)
  const [people, setPeople] = useState<UserOut[]>([])
  const [error, setError] = useState('')
  const [editingParty, setEditingParty] = useState<Party | 'new' | null>(null)
  const [editingAssignment, setEditingAssignment] = useState<Assignment | 'new' | null>(null)
  const [rates, setRates] = useState<Assignment | null>(null)
  const [contactsOf, setContactsOf] = useState<Party | null>(null)
  const [onlyNotSet, setOnlyNotSet] = useState(false)
  const [today] = useState(() => toIsoDay(new Date()))
  const [loads, setLoads] = useState(0) // a new or changed assignment can change the hours without a client

  async function load() {
    setLoads((n) => n + 1)
    try {
      const [p, a, u] = await Promise.all([api.parties(), api.assignments(), api.listUsers()])
      setParties(p)
      setAssignments(a)
      setPeople(u.filter((x) => x.role === 'user'))
    } catch (e) {
      setError(message(e, 'Could not load clients'))
    }
  }

  useEffect(() => { void load() }, [])

  const names = new Map((parties ?? []).map((p) => [p.id, p.name]))

  return (
    <Stack spacing={3}>
      <PageHeader title="Clients and assignments"
        subtitle="The companies you bill or work through, and who is placed with which client." />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {(parties === null || assignments === null) && !error && <LinearProgress />}
      <UnassignedHoursCard refreshKey={loads} />
      <ProfileClientsHelper onConverted={() => void load()} />

      {parties && (
        <Card>
          <CardContent>
            <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1.5 }}>
              <Typography variant="h6">Clients</Typography>
              <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditingParty('new')}>Add client</Button>
            </Stack>
            {parties.length === 0
              ? <Typography color="text.secondary">No clients yet. Add the companies you bill or work through.</Typography>
              : (
                <TableContainer>
                  <Table size="small">
                    <TableHead>
                      <TableRow>
                        <TableCell>Name</TableCell>
                        <TableCell>Type</TableCell>
                        <TableCell>Works through</TableCell>
                        <TableCell>Address</TableCell>
                        <TableCell />
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {parties.map((p) => (
                        <TableRow key={p.id}>
                          <TableCell>
                            <Typography sx={{ fontWeight: 700 }}>{p.name}</Typography>
                            {p.legal_name && <Typography variant="caption" color="text.secondary">{p.legal_name}</Typography>}
                          </TableCell>
                          <TableCell><Chip size="small" label={PARTY_TYPES[p.type]} /></TableCell>
                          <TableCell>{p.parent_party_id !== null ? names.get(p.parent_party_id) : '—'}</TableCell>
                          <TableCell sx={{ whiteSpace: 'pre-line', color: 'text.secondary', maxWidth: 280 }}>
                            {p.address || '—'}
                          </TableCell>
                          <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                            <Button size="small" onClick={() => setContactsOf(p)}>Contacts</Button>
                            <Button size="small" onClick={() => setEditingParty(p)}>Edit</Button>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
              )}
          </CardContent>
        </Card>
      )}

      {parties && assignments && (
        <Card>
          <CardContent>
            <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1.5 }}>
              <Typography variant="h6">Assignments</Typography>
              <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
                <FormControlLabel label={`Engagement type not set (${assignments.filter((a) => !a.engagement_type).length})`}
                  control={<Switch size="small" checked={onlyNotSet} onChange={(e) => setOnlyNotSet(e.target.checked)} />} />
                <Button variant="contained" startIcon={<AddIcon />} disabled={parties.length === 0 || people.length === 0}
                  onClick={() => setEditingAssignment('new')}>
                  Add assignment
                </Button>
              </Stack>
            </Stack>
            {assignments.length === 0
              ? (
                <Typography color="text.secondary">
                  {parties.length === 0 ? 'Add a client first, then place people with it.' : 'No one is placed with a client yet.'}
                </Typography>
              )
              : (
                <TableContainer>
                  <Table size="small">
                    <TableHead>
                      <TableRow>
                        <TableCell>Person</TableCell>
                        <TableCell>Client</TableCell>
                        <TableCell>Start</TableCell>
                        <TableCell>End</TableCell>
                        <TableCell>Engagement</TableCell>
                        <TableCell align="right">Bill rate</TableCell>
                        <TableCell>Spread (before employer costs)</TableCell>
                        <TableCell>Status</TableCell>
                        <TableCell />
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {assignments.filter((a) => !onlyNotSet || !a.engagement_type).map((a) => {
                        const status = assignmentStatus(a, today)
                        return (
                          <TableRow key={a.id}>
                            <TableCell>
                              <Typography sx={{ fontWeight: 700 }}>{a.user_name}</Typography>
                              <Typography variant="caption" color="text.secondary">{a.user_email}</Typography>
                            </TableCell>
                            <TableCell>
                              {a.party_name}
                              {a.project_name && (
                                <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>{a.project_name}</Typography>
                              )}
                            </TableCell>
                            <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{fullDate(a.start_date)}</TableCell>
                            <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                              {a.end_date ? fullDate(a.end_date) : 'Ongoing'}
                            </TableCell>
                            <TableCell>
                              {a.engagement_type
                                ? <>{ENGAGEMENT[a.engagement_type]}{a.pay_to_party_name && (
                                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                                    via {a.pay_to_party_name}
                                  </Typography>)}</>
                                : <Chip size="small" color="warning" variant="outlined" label="Not set" />}
                            </TableCell>
                            <TableCell align="right" sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                              {a.bill_rate_cents === null ? '—' : `${formatPay(a.bill_rate_cents)}/h`}
                            </TableCell>
                            <TableCell sx={{ color: a.spread_status === 'ok' ? undefined : 'text.secondary' }}>
                              {spreadText(a)}
                            </TableCell>
                            <TableCell><Chip size="small" color={status.color} label={status.label} /></TableCell>
                            <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                              <Button size="small" onClick={() => setRates(a)}>Rates</Button>
                              <Button size="small" onClick={() => setEditingAssignment(a)}>Edit</Button>
                            </TableCell>
                          </TableRow>
                        )
                      })}
                    </TableBody>
                  </Table>
                </TableContainer>
              )}
          </CardContent>
        </Card>
      )}

      {parties && assignments && <PurchaseOrdersCard parties={parties} assignments={assignments} />}
      {parties && <BillableExpensesCard />}

      {editingParty !== null && parties && (
        <PartyDialog party={editingParty === 'new' ? null : editingParty} parties={parties}
          onClose={() => setEditingParty(null)} onSaved={() => { setEditingParty(null); void load() }} />
      )}
      {editingAssignment !== null && parties && (
        <AssignmentDialog assignment={editingAssignment === 'new' ? null : editingAssignment} parties={parties} people={people}
          onClose={() => setEditingAssignment(null)} onSaved={() => { setEditingAssignment(null); void load() }} />
      )}
      {rates !== null && (
        <BillRatesDialog assignment={rates} onClose={() => setRates(null)} onChanged={() => void load()} />
      )}
      {contactsOf !== null && <ClientContactsDialog party={contactsOf} onClose={() => setContactsOf(null)} />}
      {parties && <InternalBccCard />}
    </Stack>
  )
}

interface PartyDialogProps {
  party: Party | null
  parties: Party[]
  onClose: () => void
  onSaved: () => void
}

function PartyDialog({ party, parties, onClose, onSaved }: PartyDialogProps) {
  const [form, setForm] = useState<PartyIn>({
    name: party?.name ?? '', type: party?.type ?? 'client', legal_name: party?.legal_name ?? '',
    address: party?.address ?? '', parent_party_id: party?.parent_party_id ?? null,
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
  onClose: () => void
  onSaved: () => void
}

function AssignmentDialog({ assignment, parties, people, onClose, onSaved }: AssignmentDialogProps) {
  // engagement_type '' = not picked yet: required before saving (older assignments start as not set).
  const [form, setForm] = useState<Omit<AssignmentIn, 'engagement_type'> & { engagement_type: EngagementType | '' }>(() => ({
    user_id: assignment?.user_id ?? 0, party_id: assignment?.party_id ?? 0,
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
function BillRatesDialog({ assignment, onClose, onChanged }: { assignment: Assignment, onClose: () => void, onChanged: () => void }) {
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
