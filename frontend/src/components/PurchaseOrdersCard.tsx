// Purchase orders (Phase 3 Step 4), under the assignment cards and on each client page (Step 9).
// A PO has one cap shared by its assignments, used up in date order by approved hours; what lies
// beyond it is held (or blocked, by the client's policy) until the PO is amended. Amendments are
// new versions with visible history. The net terms and rate printed on the PO are compared with the
// client's policy and the bill rates; a mismatch is flagged until someone resolves it.
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Divider,
  LinearProgress, ListItemText, MenuItem, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client'
import type { Assignment, CapType, Party, PoDetailOut, PoIn, PoOut } from '../api/types'
import { centsToInput, formatDay, formatPay, inputToCents, toIsoDay } from '../utils/format'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)
const fullDate = (iso: string) => formatDay(iso, { month: 'short', day: 'numeric', year: 'numeric' })
const hours = (minutes: number) => `${Number((minutes / 60).toFixed(2))} h`
const CAP_TYPES: Record<CapType, string> = { hours: 'Hours', amount: 'Amount', both: 'Hours and amount' }

/** "Used 128 / 160 h · $9,600.00 / $12,000.00" */
function usageText(po: PoOut): string {
  const parts = []
  if (po.cap_minutes !== null) parts.push(`${hours(po.used_minutes)} / ${hours(po.cap_minutes)}`)
  if (po.cap_cents !== null) parts.push(`${formatPay(po.used_cents)} / ${formatPay(po.cap_cents)}`)
  return `Used ${parts.join(' · ')}`
}

function usedShare(po: PoOut): number {
  const shares = [
    po.cap_minutes ? (po.used_minutes + po.over_minutes) / po.cap_minutes : null,
    po.cap_cents ? (po.used_cents + po.over_cents) / po.cap_cents : null,
  ].filter((x): x is number => x !== null)
  return shares.length ? Math.max(...shares) : 0
}

const hoursToMinutes = (value: string): number | null => {
  const n = Number(value)
  return value.trim() !== '' && Number.isFinite(n) && n >= 0 ? Math.round(n * 60) : null
}

/** Every PO, or one client's (`partyId`). `onLoaded` gets every PO each time they load (the cards use them). */
export function PurchaseOrdersCard({ parties, assignments, partyId, onLoaded }: {
  parties: Party[], assignments: Assignment[], partyId?: number, onLoaded?: (pos: PoOut[]) => void
}) {
  const [all, setPos] = useState<PoOut[] | null>(null)
  const pos = all && partyId !== undefined ? all.filter((p) => p.party_id === partyId) : all
  const [error, setError] = useState('')
  const [adding, setAdding] = useState(false)
  const [open, setOpen] = useState<number | null>(null)

  const load = useCallback(() => {
    api.purchaseOrders().then((p) => { setPos(p); onLoaded?.(p) })
      .catch((e) => setError(message(e, 'Could not load the purchase orders')))
  }, [onLoaded])
  useEffect(() => { load() }, [load])

  return (
    <Card>
      <CardContent>
        <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1.5 }}>
          <Typography variant="h6">Purchase orders</Typography>
          <Button variant="contained" startIcon={<AddIcon />} disabled={parties.length === 0} onClick={() => setAdding(true)}>
            Add PO
          </Button>
        </Stack>
        {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
        {pos === null && !error && <LinearProgress />}
        {pos && pos.length === 0 && <Typography color="text.secondary">No purchase orders yet.</Typography>}
        {pos && pos.length > 0 && (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>PO</TableCell>
                  <TableCell>Client</TableCell>
                  <TableCell>Usage</TableCell>
                  <TableCell>Dates</TableCell>
                  <TableCell>Status</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {pos.map((po) => {
                  const share = usedShare(po)
                  return (
                    <TableRow key={po.id} hover sx={{ cursor: 'pointer' }} onClick={() => setOpen(po.id)}>
                      <TableCell sx={{ fontFamily: 'monospace', fontWeight: 700 }}>
                        {po.number}
                        {po.version > 1 && <Typography variant="caption" color="text.secondary"> v{po.version}</Typography>}
                      </TableCell>
                      <TableCell>{po.party_name}</TableCell>
                      <TableCell sx={{ minWidth: 220 }}>
                        <Typography variant="body2">{usageText(po)}</Typography>
                        <LinearProgress variant="determinate" value={Math.min(share * 100, 100)}
                          color={share > 1 ? 'error' : share >= 0.8 ? 'warning' : 'success'} sx={{ my: 0.5 }} />
                        {po.over_minutes > 0 && (
                          <Typography variant="caption" color="error">
                            {hours(po.over_minutes)} {po.over_label}: above the cap, awaiting an amendment
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap', fontFamily: 'monospace' }}>
                        {fullDate(po.start_date)} – {fullDate(po.end_date)}
                      </TableCell>
                      <TableCell>
                        <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', rowGap: 0.5 }}>
                          <Chip size="small" label={po.status === 'open' ? 'Open' : 'Closed'}
                            color={po.status === 'open' ? 'success' : 'default'} />
                          {po.open_flags > 0 && <Chip size="small" color="warning" label={`${po.open_flags} to resolve`} />}
                        </Stack>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </CardContent>
      {adding && (
        <NewPoDialog parties={parties} assignments={assignments} partyId={partyId} onClose={() => setAdding(false)}
          onSaved={(po) => { setAdding(false); load(); setOpen(po.id) }} />
      )}
      {open !== null && (
        <PoDetailDialog poId={open} assignments={assignments} onClose={() => { setOpen(null); load() }} />
      )}
    </Card>
  )
}

function AssignmentPicker({ value, options, onChange }: {
  value: number[], options: Assignment[], onChange: (ids: number[]) => void
}) {
  const names = new Map(options.map((a) => [a.id, a.user_name || a.user_email]))
  return (
    <TextField select label="Assignments" value={value} fullWidth
      helperText={options.length ? 'They share the PO’s cap.' : 'This client has no assignments yet.'}
      slotProps={{ select: { multiple: true, renderValue: (ids) => (ids as number[]).map((id) => names.get(id)).join(', ') } }}
      onChange={(e) => onChange(e.target.value as unknown as number[])}>
      {options.map((a) => (
        <MenuItem key={a.id} value={a.id}>
          <Checkbox size="small" checked={value.includes(a.id)} />
          <ListItemText primary={a.user_name || a.user_email}
            secondary={`${fullDate(a.start_date)} – ${a.end_date ? fullDate(a.end_date) : 'ongoing'}`} />
        </MenuItem>
      ))}
    </TextField>
  )
}

function NewPoDialog({ parties, assignments, partyId: preset, onClose, onSaved }: {
  parties: Party[], assignments: Assignment[], partyId?: number, onClose: () => void, onSaved: (po: PoDetailOut) => void
}) {
  const [partyId, setPartyId] = useState(preset ?? 0)
  const [number, setNumber] = useState('')
  const [capType, setCapType] = useState<CapType>('hours')
  const [capHours, setCapHours] = useState('')
  const [capAmount, setCapAmount] = useState('')
  const [start, setStart] = useState(() => toIsoDay(new Date()))
  const [end, setEnd] = useState('')
  const [terms, setTerms] = useState('')
  const [rate, setRate] = useState('')
  const [linked, setLinked] = useState<number[]>([])
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const options = assignments.filter((a) => a.party_id === partyId)
  const rateCents = rate.trim() ? inputToCents(rate) : null
  const mismatched = rateCents
    ? options.filter((a) => linked.includes(a.id) && a.bill_rate_cents !== null && a.bill_rate_cents !== rateCents) : []
  const needHours = capType !== 'amount'
  const needAmount = capType !== 'hours'
  const capMinutes = needHours ? hoursToMinutes(capHours) : null
  const capCents = needAmount ? inputToCents(capAmount) : null
  const ready = partyId && number.trim() && end && end >= start && (!needHours || capMinutes !== null)
    && (!needAmount || capCents !== null) && (!rate.trim() || rateCents)

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const body: PoIn = {
        party_id: partyId, number: number.trim(), cap_type: capType, cap_minutes: capMinutes, cap_cents: capCents,
        start_date: start, end_date: end, net_terms_days: terms.trim() ? Number(terms) : null, rate_cents: rateCents,
        assignment_ids: linked, reason: 'Issued',
      }
      let po = await api.createPurchaseOrder(body)
      if (file) po = await api.uploadPurchaseOrderDocument(po.id, 1, file)
      onSaved(po)
    } catch (err) {
      setError(message(err, 'Could not save the PO'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" slotProps={{ paper: { component: 'form', onSubmit: save } }}>
      <DialogTitle>Add a purchase order</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField select label="Bill-to client" value={partyId || ''} required
            onChange={(e) => { setPartyId(Number(e.target.value)); setLinked([]) }}>
            {parties.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
          </TextField>
          <TextField label="PO number" value={number} required slotProps={{ htmlInput: { maxLength: 100 } }}
            onChange={(e) => setNumber(e.target.value)} />
          <TextField select label="Cap on" value={capType} onChange={(e) => setCapType(e.target.value as CapType)}>
            {(Object.keys(CAP_TYPES) as CapType[]).map((t) => <MenuItem key={t} value={t}>{CAP_TYPES[t]}</MenuItem>)}
          </TextField>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            {needHours && (
              <TextField label="Cap (hours)" value={capHours} required fullWidth error={capHours !== '' && capMinutes === null}
                slotProps={{ htmlInput: { inputMode: 'decimal' } }} onChange={(e) => setCapHours(e.target.value)} />
            )}
            {needAmount && (
              <TextField label="Cap ($, labour only)" value={capAmount} required fullWidth
                error={capAmount !== '' && capCents === null}
                slotProps={{ htmlInput: { inputMode: 'decimal' } }} onChange={(e) => setCapAmount(e.target.value)} />
            )}
          </Stack>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            <TextField type="date" label="Start date" value={start} required fullWidth
              slotProps={{ inputLabel: { shrink: true } }} onChange={(e) => setStart(e.target.value)} />
            <TextField type="date" label="End date" value={end} required fullWidth error={Boolean(end) && end < start}
              slotProps={{ inputLabel: { shrink: true } }} onChange={(e) => setEnd(e.target.value)} />
          </Stack>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            <TextField label="Net terms printed (days)" value={terms} fullWidth placeholder="e.g. 30"
              slotProps={{ htmlInput: { inputMode: 'numeric' } }} onChange={(e) => setTerms(e.target.value.replace(/\D/g, ''))} />
            <TextField label="Rate printed ($/h)" value={rate} fullWidth placeholder="optional"
              error={rate.trim() !== '' && !rateCents} slotProps={{ htmlInput: { inputMode: 'decimal' } }}
              onChange={(e) => setRate(e.target.value)} />
          </Stack>
          {partyId > 0 && <AssignmentPicker value={linked} options={options} onChange={setLinked} />}
          {mismatched.length > 0 && (
            <Alert severity="warning">
              The PO’s rate differs from the bill rate of {mismatched.map((a) => `${a.user_name} (${formatPay(a.bill_rate_cents)}/h)`).join(', ')}.
              It is kept as a reference; invoices can’t reach Ready until someone resolves it.
            </Alert>
          )}
          <Button component="label" variant="outlined">
            {file ? file.name : 'Attach the PO (PDF)'}
            <input hidden type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </Button>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="contained" disabled={busy || !ready}>Save</Button>
      </DialogActions>
    </Dialog>
  )
}

function PoDetailDialog({ poId, assignments, onClose }: { poId: number, assignments: Assignment[], onClose: () => void }) {
  const [po, setPo] = useState<PoDetailOut | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.purchaseOrder(poId).then(setPo).catch((e) => setError(message(e, 'Could not load the PO')))
  }, [poId])

  async function run(action: () => Promise<PoDetailOut>, fallback: string) {
    setBusy(true)
    setError('')
    try {
      setPo(await action())
      return true
    } catch (e) {
      setError(message(e, fallback))
      return false
    } finally {
      setBusy(false)
    }
  }

  async function download(version: number) {
    try {
      const blob = await api.purchaseOrderDocument(poId, version)
      const url = URL.createObjectURL(blob)
      window.open(url, '_blank', 'noopener')
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) {
      setError(message(e, 'Could not open the document'))
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>{po ? `PO ${po.number} · ${po.party_name}` : 'Purchase order'}</DialogTitle>
      <DialogContent>
        <Stack spacing={2.5}>
          {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
          {!po && !error && <LinearProgress />}
          {po && (
            <>
              <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', sm: 'repeat(3, 1fr)' } }}>
                <Fact label="Cap">{[po.cap_minutes !== null && hours(po.cap_minutes), po.cap_cents !== null && formatPay(po.cap_cents)].filter(Boolean).join(' and ')}</Fact>
                <Fact label="Dates">{fullDate(po.start_date)} – {fullDate(po.end_date)}</Fact>
                <Fact label="Printed on the PO">
                  {po.net_terms_days !== null ? `Net ${po.net_terms_days}` : 'No terms'} · {po.rate_cents ? `${formatPay(po.rate_cents)}/h` : 'no rate'}
                </Fact>
              </Box>
              <Alert severity={po.over_minutes > 0 ? 'error' : 'info'}>
                {usageText(po)}.
                {po.over_minutes > 0 && ` ${hours(po.over_minutes)} (${formatPay(po.over_cents)}) ${po.over_label}: approved for pay, `
                  + (po.over_label === 'blocked' ? 'but can’t be client-confirmed or invoiced' : 'but kept off invoices')
                  + ' until the PO is amended.'}
                {po.unpriced_minutes > 0 && ` ${hours(po.unpriced_minutes)} fall on days with no bill rate.`}
              </Alert>

              <FlagsSection po={po} busy={busy}
                onResolve={(kind, assignmentId, note) => run(() => api.resolvePurchaseOrderFlag(po.id, kind, assignmentId, note), 'Could not resolve it')} />

              <Box>
                <Typography variant="subtitle1" gutterBottom>Assignments</Typography>
                {po.assignments.length === 0
                  ? <Typography color="text.secondary">None linked yet.</Typography>
                  : (
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          <TableCell>Person</TableCell><TableCell>Bill rate</TableCell>
                          <TableCell align="right">Used</TableCell><TableCell align="right">Above the cap</TableCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {po.assignments.map((a) => (
                          <TableRow key={a.assignment_id}>
                            <TableCell>{a.user_name}</TableCell>
                            <TableCell sx={{ fontFamily: 'monospace' }}>{a.bill_rate_cents ? `${formatPay(a.bill_rate_cents)}/h` : '—'}</TableCell>
                            <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{hours(a.used_minutes)} · {formatPay(a.used_cents)}</TableCell>
                            <TableCell align="right" sx={{ fontFamily: 'monospace', color: a.over_minutes ? 'error.main' : undefined }}>
                              {a.over_minutes ? `${hours(a.over_minutes)} · ${formatPay(a.over_cents)}` : '—'}
                            </TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  )}
                {po.over_days.length > 0 && (
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
                    Above the cap: {po.over_days.map((d) => `${fullDate(d.work_date)} ${d.user_name} ${hours(d.minutes)}`).join(' · ')}
                  </Typography>
                )}
                {po.status === 'open' && (
                  <LinkAssignments po={po} assignments={assignments} busy={busy}
                    onSave={(ids) => run(() => api.setPurchaseOrderAssignments(po.id, ids), 'Could not change the assignments')} />
                )}
              </Box>

              <Divider />
              {po.status === 'open'
                ? <AmendForm po={po} busy={busy} onAmend={async (body, file) => {
                  const ok = await run(() => api.amendPurchaseOrder(po.id, body), 'Could not amend the PO')
                  if (ok && file) await run(() => api.uploadPurchaseOrderDocument(po.id, po.version + 1, file), 'Could not upload the PDF')
                  return ok
                }} />
                : <Alert severity="info">This PO is closed. Reopen it to amend it or change its assignments.</Alert>}

              <Box>
                <Typography variant="subtitle1" gutterBottom>History</Typography>
                <Table size="small">
                  <TableBody>
                    {po.versions.map((v) => (
                      <TableRow key={v.version}>
                        <TableCell sx={{ fontFamily: 'monospace' }}>v{v.version}</TableCell>
                        <TableCell>
                          {[v.cap_minutes !== null && hours(v.cap_minutes), v.cap_cents !== null && formatPay(v.cap_cents)].filter(Boolean).join(' and ')}
                          {' · to '}{fullDate(v.end_date)}{v.net_terms_days !== null && ` · Net ${v.net_terms_days}`}
                          <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                            {v.reason} — {v.created_by_email}, {fullDate(v.created_at.slice(0, 10))}
                          </Typography>
                        </TableCell>
                        <TableCell align="right">
                          {v.has_document
                            ? <Button size="small" onClick={() => void download(v.version)}>PDF</Button>
                            : <UploadButton disabled={busy}
                              onFile={(f) => void run(() => api.uploadPurchaseOrderDocument(po.id, v.version, f), 'Could not upload the PDF')} />}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Box>
            </>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        {po && (
          <Button disabled={busy} onClick={() => void run(() => api.setPurchaseOrderStatus(po.id, po.status === 'open' ? 'closed' : 'open'),
            'Could not change the status')}>
            {po.status === 'open' ? 'Close PO' : 'Reopen PO'}
          </Button>
        )}
        <Button onClick={onClose}>Done</Button>
      </DialogActions>
    </Dialog>
  )
}

function Fact({ label, children }: { label: string, children: ReactNode }) {
  return (
    <Box>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography sx={{ fontWeight: 700 }}>{children}</Typography>
    </Box>
  )
}

function UploadButton({ disabled, onFile }: { disabled: boolean, onFile: (f: File) => void }) {
  return (
    <Button size="small" component="label" disabled={disabled}>
      Attach PDF
      <input hidden type="file" accept="application/pdf" onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f) }} />
    </Button>
  )
}

function FlagsSection({ po, busy, onResolve }: {
  po: PoDetailOut, busy: boolean, onResolve: (kind: 'terms' | 'rate', assignmentId: number | null, note: string) => Promise<boolean>
}) {
  const [notes, setNotes] = useState<Record<string, string>>({})
  if (po.flags.length === 0) return null
  return (
    <Box>
      <Typography variant="subtitle1" gutterBottom>Mismatches</Typography>
      <Stack spacing={1}>
        {po.flags.map((f) => {
          const key = `${f.kind}-${f.assignment_id ?? ''}`
          return (
            <Alert key={key} severity={f.resolved ? 'success' : 'warning'}>
              {f.label}.{' '}
              {f.resolved
                ? `Resolved by ${f.resolved_by_email}: ${f.note}`
                : (f.kind === 'terms' ? 'The client’s policy applies' : 'The bill rate applies')
                  + ' and invoices on this PO can’t reach Ready until this is resolved.'}
              {!f.resolved && (
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mt: 1 }}>
                  <TextField size="small" fullWidth placeholder="How was it resolved? e.g. Client confirmed Net 30 by email"
                    value={notes[key] ?? ''} onChange={(e) => setNotes((n) => ({ ...n, [key]: e.target.value }))} />
                  <Button size="small" variant="outlined" disabled={busy || !(notes[key] ?? '').trim()}
                    onClick={() => void onResolve(f.kind, f.assignment_id, (notes[key] ?? '').trim())}>
                    Resolve
                  </Button>
                </Stack>
              )}
            </Alert>
          )
        })}
      </Stack>
    </Box>
  )
}

function LinkAssignments({ po, assignments, busy, onSave }: {
  po: PoDetailOut, assignments: Assignment[], busy: boolean, onSave: (ids: number[]) => Promise<boolean>
}) {
  const [ids, setIds] = useState(po.assignment_ids)
  const options = assignments.filter((a) => a.party_id === po.party_id)
  const changed = JSON.stringify([...ids].sort()) !== JSON.stringify([...po.assignment_ids].sort())
  return (
    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ mt: 1.5, alignItems: { sm: 'flex-start' } }}>
      <AssignmentPicker value={ids} options={options} onChange={setIds} />
      <Button variant="outlined" disabled={busy || !changed} onClick={() => void onSave(ids)} sx={{ whiteSpace: 'nowrap' }}>
        Save assignments
      </Button>
    </Stack>
  )
}

function AmendForm({ po, busy, onAmend }: {
  po: PoDetailOut, busy: boolean, onAmend: (body: Parameters<typeof api.amendPurchaseOrder>[1], file: File | null) => Promise<boolean>
}) {
  const [capHours, setCapHours] = useState(po.cap_minutes !== null ? String(po.cap_minutes / 60) : '')
  const [capAmount, setCapAmount] = useState(po.cap_cents !== null ? centsToInput(po.cap_cents) : '')
  const [end, setEnd] = useState(po.end_date)
  const [terms, setTerms] = useState(po.net_terms_days !== null ? String(po.net_terms_days) : '')
  const [reason, setReason] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const capMinutes = po.cap_minutes !== null ? hoursToMinutes(capHours) : null
  const capCents = po.cap_cents !== null ? inputToCents(capAmount) : null
  const lower = (capMinutes !== null && po.cap_minutes !== null && capMinutes < po.cap_minutes)
    || (capCents !== null && po.cap_cents !== null && capCents < po.cap_cents) || end < po.end_date
  const valid = (po.cap_minutes === null || capMinutes !== null) && (po.cap_cents === null || capCents !== null)
    && end >= po.start_date && reason.trim()

  async function submit(e: FormEvent) {
    e.preventDefault()
    const ok = await onAmend({
      cap_minutes: capMinutes, cap_cents: capCents, end_date: end,
      net_terms_days: terms.trim() ? Number(terms) : null, reason: reason.trim(),
    }, file)
    if (ok) { setReason(''); setFile(null) }
  }

  return (
    <Box component="form" onSubmit={submit}>
      <Typography variant="subtitle1" gutterBottom>Amend</Typography>
      <Stack spacing={1.5}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
          {po.cap_minutes !== null && (
            <TextField size="small" label="Cap (hours)" value={capHours} fullWidth error={capMinutes === null}
              onChange={(e) => setCapHours(e.target.value)} />
          )}
          {po.cap_cents !== null && (
            <TextField size="small" label="Cap ($)" value={capAmount} fullWidth error={capCents === null}
              onChange={(e) => setCapAmount(e.target.value)} />
          )}
          <TextField size="small" type="date" label="End date" value={end} fullWidth
            slotProps={{ inputLabel: { shrink: true } }} onChange={(e) => setEnd(e.target.value)} />
          <TextField size="small" label="Net terms (days)" value={terms} fullWidth
            onChange={(e) => setTerms(e.target.value.replace(/\D/g, ''))} />
        </Stack>
        <TextField size="small" label="Reason" value={reason} required placeholder="e.g. Amendment 1: +40 h"
          slotProps={{ htmlInput: { maxLength: 1000 } }} onChange={(e) => setReason(e.target.value)} />
        {lower && (
          <Alert severity="warning">
            This lowers the cap or brings the end date forward. It can’t go below what approved hours already use, and it
            is recorded in the audit trail.
          </Alert>
        )}
        <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
          <Button type="submit" variant="contained" disabled={busy || !valid}>Save amendment</Button>
          <Button component="label" size="small">
            {file ? file.name : 'Attach the amendment (PDF)'}
            <input hidden type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </Button>
        </Stack>
      </Stack>
    </Box>
  )
}
