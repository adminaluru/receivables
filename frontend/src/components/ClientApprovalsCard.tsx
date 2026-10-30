// Client approvals (Phase 3 Step 5): a simple working screen; Step 9 brings it to the board design.
// Weeks with internally approved hours wait to be requested; a request goes to the client's
// default approval recipients with a one-click link (portal clients get no email). Reminders are
// automatic. An admin records what came back (with evidence), then confirms: refused while the
// hours differ, the approver can't approve, or a blocked PO would go over its cap.
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress,
  MenuItem, Stack, Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, TextField, Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { ApprovalChannel, ApprovalToRequestOut, ClientApprovalOut, ContactOut } from '../api/types'
import { formatDay, formatWhen } from '../utils/format'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)
const hours = (minutes: number) => `${Number((minutes / 60).toFixed(2))} h`
const both = (regular: number, overtime: number) => (overtime ? `${hours(regular)} + ${hours(overtime)} OT` : hours(regular))
const range = (a: { start_date: string, end_date: string }) => `${formatDay(a.start_date)} – ${formatDay(a.end_date)}`
const CHANNELS: Record<ApprovalChannel, string> = { email: 'Email', signed_timesheet: 'Signed timesheet', portal: 'Portal' }
const STATUS_COLOR = {
  requested: 'info', reminded: 'info', received: 'warning', confirmed: 'success', disputed: 'error', withdrawn: 'default',
} as const

type View = 'to_request' | 'open' | 'confirmed' | 'all'

export function ClientApprovalsCard() {
  const [view, setView] = useState<View>('to_request')
  const [weeks, setWeeks] = useState<ApprovalToRequestOut[] | null>(null)
  const [approvals, setApprovals] = useState<ClientApprovalOut[] | null>(null)
  const [open, setOpen] = useState<ClientApprovalOut | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    Promise.all([api.approvalWeeksToRequest(), api.clientApprovals()])
      .then(([w, a]) => { setWeeks(w); setApprovals(a) })
      .catch((e) => setError(message(e, 'Could not load client approvals')))
  }, [])
  useEffect(() => { load() }, [load])

  async function requestWeek(w: ApprovalToRequestOut) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const a = await api.requestClientApproval({ assignment_id: w.assignment_id, start_date: w.start_date, end_date: w.end_date, channel: null })
      setNotice(a.channel === 'portal'
        ? `Recorded: ${w.user_name} at ${w.party_name} waits for the portal. Record what it shows when it comes back.`
        : `Sent to ${w.party_name}. Reminders go out automatically.`)
      load()
    } catch (e) {
      setError(message(e, 'Could not send the request'))
    } finally {
      setBusy(false)
    }
  }

  const shown = (approvals ?? []).filter((a) => view === 'all'
    || (view === 'confirmed' ? a.status === 'confirmed' : !['confirmed', 'withdrawn'].includes(a.status)))
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Client approvals</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
          Clients confirm the hours you approved. Confirmed hours are what POs and invoices count.
        </Typography>
        <Tabs value={view} onChange={(_, v: View) => setView(v)} sx={{ mb: 1.5 }}>
          <Tab value="to_request" label={`To request${weeks ? ` (${weeks.length})` : ''}`} />
          <Tab value="open" label="Waiting" />
          <Tab value="confirmed" label="Confirmed" />
          <Tab value="all" label="All" />
        </Tabs>
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mb: 1.5 }} onClose={() => setNotice('')}>{notice}</Alert>}
        {(weeks === null || approvals === null) && !error && <LinearProgress />}
        {view === 'to_request' && weeks && (weeks.length === 0
          ? <Typography color="text.secondary">Nothing to request: every approved week has a client approval.</Typography>
          : (
            <Table size="small">
              <TableHead>
                <TableRow><TableCell>Person</TableCell><TableCell>Client</TableCell><TableCell>Week</TableCell>
                  <TableCell align="right">Hours</TableCell><TableCell>Channel</TableCell><TableCell /></TableRow>
              </TableHead>
              <TableBody>
                {weeks.map((w) => (
                  <TableRow key={`${w.assignment_id}-${w.start_date}`}>
                    <TableCell>{w.user_name}</TableCell>
                    <TableCell>{w.party_name}</TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{range(w)}</TableCell>
                    <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{both(w.regular_minutes, w.overtime_minutes)}</TableCell>
                    <TableCell>{CHANNELS[w.channel]}</TableCell>
                    <TableCell align="right">
                      <Button size="small" variant="outlined" disabled={busy} onClick={() => void requestWeek(w)}>
                        {w.channel === 'portal' ? 'Track' : 'Send request'}
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ))}
        {view !== 'to_request' && approvals && (shown.length === 0
          ? <Typography color="text.secondary">None.</Typography>
          : (
            <Table size="small">
              <TableHead>
                <TableRow><TableCell>Person</TableCell><TableCell>Client</TableCell><TableCell>Week</TableCell>
                  <TableCell align="right">Hours</TableCell><TableCell>Status</TableCell></TableRow>
              </TableHead>
              <TableBody>
                {shown.map((a) => (
                  <TableRow key={a.id} hover sx={{ cursor: 'pointer' }} onClick={() => setOpen(a)}>
                    <TableCell>{a.user_name}</TableCell>
                    <TableCell>{a.party_name}<Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>{CHANNELS[a.channel]}</Typography></TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{range(a)}</TableCell>
                    <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{both(a.internal_regular_minutes, a.internal_overtime_minutes)}</TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', rowGap: 0.5 }}>
                        <Chip size="small" color={STATUS_COLOR[a.status]} label={a.status} />
                        {a.reminders_sent > 0 && <Chip size="small" variant="outlined" label={`${a.reminders_sent} reminder${a.reminders_sent > 1 ? 's' : ''}`} />}
                        {a.problems.length > 0 && a.client_regular_minutes !== null && <Chip size="small" color="warning" label="Check" />}
                      </Stack>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ))}
      </CardContent>
      {open && <ApprovalDialog approval={open} onClose={() => setOpen(null)} onChanged={(a) => { setOpen(a); load() }} />}
    </Card>
  )
}

function ApprovalDialog({ approval, onClose, onChanged }: {
  approval: ClientApprovalOut, onClose: () => void, onChanged: (a: ClientApprovalOut) => void
}) {
  const a = approval
  const [contacts, setContacts] = useState<ContactOut[]>([])
  const [regular, setRegular] = useState(String((a.client_regular_minutes ?? a.current_regular_minutes) / 60))
  const [overtime, setOvertime] = useState(String((a.client_overtime_minutes ?? a.current_overtime_minutes) / 60))
  const [approver, setApprover] = useState<number | ''>('')
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const editable = !['confirmed', 'withdrawn'].includes(a.status)

  useEffect(() => {
    api.contacts(a.party_id).then((c) => setContacts(c.filter((x) => x.active && x.can_approve))).catch(() => setContacts([]))
  }, [a.party_id])

  async function run(action: () => Promise<ClientApprovalOut>, fallback: string) {
    setBusy(true)
    setError('')
    try {
      onChanged(await action())
    } catch (e) {
      setError(message(e, fallback))
    } finally {
      setBusy(false)
    }
  }

  async function openEvidence(id: number) {
    try {
      const url = URL.createObjectURL(await api.approvalEvidence(a.id, id))
      window.open(url, '_blank', 'noopener')
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) {
      setError(message(e, 'Could not open the file'))
    }
  }

  const toMinutes = (v: string) => Math.round(Number(v) * 60)
  const numbersOk = [regular, overtime].every((v) => v.trim() !== '' && Number.isFinite(Number(v)) && Number(v) >= 0)
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>{a.user_name} at {a.party_name} · {range(a)}</DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
          <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', rowGap: 1 }}>
            <Chip color={STATUS_COLOR[a.status]} label={a.status} />
            <Typography variant="body2" color="text.secondary">
              {CHANNELS[a.channel]} · requested {formatWhen(a.requested_at)} by {a.requested_by_email}
              {a.reminders_sent > 0 && ` · ${a.reminders_sent} reminder${a.reminders_sent > 1 ? 's' : ''} sent`}
            </Typography>
          </Stack>
          <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', sm: 'repeat(3, 1fr)' } }}>
            <Fact label="Shown to the client">{both(a.internal_regular_minutes, a.internal_overtime_minutes)}</Fact>
            <Fact label="Approved internally now">{both(a.current_regular_minutes, a.current_overtime_minutes)}</Fact>
            <Fact label="Client approved">
              {a.client_regular_minutes === null ? '—' : both(a.client_regular_minutes, a.client_overtime_minutes ?? 0)}
            </Fact>
          </Box>
          <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
            {a.days.map((d) => (
              <Chip key={d.work_date} variant="outlined"
                label={`${formatDay(d.work_date, { weekday: 'short', day: 'numeric' })}: ${hours(d.regular_minutes + d.overtime_minutes)}`} />
            ))}
          </Stack>
          {a.approver_name && <Typography variant="body2">Approver: {a.approver_name} {a.approver_email && `<${a.approver_email}>`}</Typography>}
          {a.note && <Alert severity={a.status === 'disputed' ? 'error' : 'info'}>{a.note}</Alert>}
          {a.status === 'confirmed' && a.confirmed_at && (
            <Alert severity="success">Confirmed {formatWhen(a.confirmed_at)} by {a.confirmed_by_email}.</Alert>
          )}
          {a.problems.filter((p) => !p.startsWith('The client hasn')).map((p) => (
            <Alert key={p} severity="warning">{p}</Alert>
          ))}

          {editable && (
            <Box>
              <Typography variant="subtitle1" gutterBottom>Record the client’s answer</Typography>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
                <TextField size="small" label="Regular hours" value={regular} onChange={(e) => setRegular(e.target.value)} />
                <TextField size="small" label="Overtime hours" value={overtime} onChange={(e) => setOvertime(e.target.value)} />
                <TextField size="small" select label="Approved by" value={approver} sx={{ minWidth: 200 }}
                  helperText={contacts.length ? '' : 'No contact of this client is marked “can approve”.'}
                  onChange={(e) => setApprover(Number(e.target.value))}>
                  {contacts.map((c) => <MenuItem key={c.id} value={c.id}>{c.name}</MenuItem>)}
                </TextField>
              </Stack>
              <TextField size="small" fullWidth label="Note" value={note} sx={{ mt: 1.5 }}
                placeholder="e.g. Approved by email on Monday" onChange={(e) => setNote(e.target.value)} />
              <Stack direction="row" spacing={1.5} sx={{ mt: 1.5, flexWrap: 'wrap', rowGap: 1 }}>
                <Button variant="outlined" disabled={busy || !numbersOk || approver === ''}
                  onClick={() => void run(() => api.recordApprovalReceived(a.id, {
                    regular_minutes: toMinutes(regular), overtime_minutes: toMinutes(overtime),
                    approver_contact_id: Number(approver), note,
                  }), 'Could not record it')}>
                  Record received
                </Button>
                <Button component="label" disabled={busy}>
                  Attach evidence
                  <input hidden type="file" accept="image/*,application/pdf,.doc,.docx,.eml,message/rfc822"
                    onChange={(e) => { const f = e.target.files?.[0]; if (f) void run(() => api.uploadApprovalEvidence(a.id, f), 'Could not upload it') }} />
                </Button>
              </Stack>
            </Box>
          )}
          {a.evidence.length > 0 && (
            <Box>
              <Typography variant="subtitle1" gutterBottom>Evidence</Typography>
              <Table size="small">
                <TableBody>
                  {a.evidence.map((e) => (
                    <TableRow key={e.id}>
                      <TableCell>{e.filename}</TableCell>
                      <TableCell sx={{ color: 'text.secondary' }}>{e.uploaded_by_email}, {formatWhen(e.created_at)}</TableCell>
                      <TableCell align="right"><Button size="small" onClick={() => void openEvidence(e.id)}>Download</Button></TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Box>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        {a.status !== 'withdrawn' && (
          <Button color="inherit" disabled={busy}
            onClick={() => { const n = window.prompt('Why withdraw it? (e.g. the timesheet is being fixed)'); if (n) void run(() => api.withdrawClientApproval(a.id, n), 'Could not withdraw it') }}>
            Withdraw
          </Button>
        )}
        {editable && a.status !== 'disputed' && (
          <Button color="error" disabled={busy}
            onClick={() => { const n = window.prompt('What does the client dispute?'); if (n) void run(() => api.disputeClientApproval(a.id, n), 'Could not mark it disputed') }}>
            Mark disputed
          </Button>
        )}
        {a.status === 'received' && (
          <Button variant="contained" disabled={busy || a.problems.length > 0}
            onClick={() => void run(() => api.confirmClientApproval(a.id), 'Could not confirm it')}>
            Confirm
          </Button>
        )}
        <Button onClick={onClose}>Close</Button>
      </DialogActions>
    </Dialog>
  )
}

function Fact({ label, children }: { label: string, children: ReactNode }) {
  return (
    <Box>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography sx={{ fontWeight: 700, fontFamily: 'monospace' }}>{children}</Typography>
    </Box>
  )
}
