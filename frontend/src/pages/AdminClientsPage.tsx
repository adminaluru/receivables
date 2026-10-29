// Billing › Clients and assignments (Phase 2 of UI spec 4.5): the companies the firm bills or works
// through (with the party each works through, for vendor chains), and which employee is placed with
// which client, when, and the hours without a client that need one. Admins and the owner only.
// Phase 3 turns this into Assignments and POs.
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress,
  MenuItem, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client'
import type { Assignment, AssignmentIn, Party, PartyIn, PartyType, UserOut } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { UnassignedHoursCard } from '../components/UnassignedHoursCard'
import { formatDay, toIsoDay } from '../utils/format'

const PARTY_TYPES: Record<PartyType, string> = {
  client: 'Client',
  prime_vendor: 'Prime vendor',
  sub_vendor: 'Sub-vendor',
  end_client_reference: 'End client (reference)',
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
                          <TableCell align="right">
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
              <Button variant="contained" startIcon={<AddIcon />} disabled={parties.length === 0 || people.length === 0}
                onClick={() => setEditingAssignment('new')}>
                Add assignment
              </Button>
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
                        <TableCell>Status</TableCell>
                        <TableCell />
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {assignments.map((a) => {
                        const status = assignmentStatus(a, today)
                        return (
                          <TableRow key={a.id}>
                            <TableCell>
                              <Typography sx={{ fontWeight: 700 }}>{a.user_name}</Typography>
                              <Typography variant="caption" color="text.secondary">{a.user_email}</Typography>
                            </TableCell>
                            <TableCell>{a.party_name}</TableCell>
                            <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{fullDate(a.start_date)}</TableCell>
                            <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                              {a.end_date ? fullDate(a.end_date) : 'Ongoing'}
                            </TableCell>
                            <TableCell><Chip size="small" color={status.color} label={status.label} /></TableCell>
                            <TableCell align="right">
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

      {editingParty !== null && parties && (
        <PartyDialog party={editingParty === 'new' ? null : editingParty} parties={parties}
          onClose={() => setEditingParty(null)} onSaved={() => { setEditingParty(null); void load() }} />
      )}
      {editingAssignment !== null && parties && (
        <AssignmentDialog assignment={editingAssignment === 'new' ? null : editingAssignment} parties={parties} people={people}
          onClose={() => setEditingAssignment(null)} onSaved={() => { setEditingAssignment(null); void load() }} />
      )}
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
  const [form, setForm] = useState<AssignmentIn>(() => ({
    user_id: assignment?.user_id ?? 0, party_id: assignment?.party_id ?? 0,
    start_date: assignment?.start_date ?? toIsoDay(new Date()), end_date: assignment?.end_date ?? null,
  }))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<AssignmentIn>) => setForm((f) => ({ ...f, ...patch }))
  const datesWrong = form.end_date !== null && form.end_date < form.start_date
  // Deactivated people stay listed only when they are already on this assignment.
  const choices = people.filter((u) => u.is_active || u.id === assignment?.user_id)

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await (assignment ? api.updateAssignment(assignment.id, form) : api.createAssignment(form))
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
          disabled={busy || !form.user_id || !form.party_id || !form.start_date || datesWrong}>
          Save
        </Button>
      </DialogActions>
    </Dialog>
  )
}
