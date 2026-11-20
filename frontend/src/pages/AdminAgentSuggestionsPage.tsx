// Work › Agent suggestions (Phase 6 Step 7, P6-02): the Deadline guard's internal flags for the firm's
// admins. Open flags, grouped by client (or newest first), each with the day it was raised, its text
// (counted values such as "days left" worked out for today), and a "Standard wording" label when the
// text is the app's fixed sentence rather than AI writing. Accept, edit then accept, or reject with a
// reason. A refused accept says why in plain words (the flag no longer holds, or a fact changed). Notes
// above the list say what today's run could not do: flags not raised at the daily limit, flags given
// the fixed sentence when time ran short, or the run failing.
import { useState } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Stack, TextField,
  ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { AgentNoteOut, AgentProposalOut } from '../api/types'
import { useLoad } from '../api/useLoad'
import { PageHeader } from '../components/PageHeader'
import { message } from '../utils/invoices'

const AGENT = 'deadline-guard'

/** Why the text is a fixed sentence, in words (backend STANDARD_WORDING). */
const WORDING: Record<string, string> = {
  demo_standard_wording: 'The demo shows the app’s standard sentences, not AI writing.',
  no_ai_provider: 'No AI provider is approved, so the app’s standard sentence was used.',
  checks_failed_twice: 'The AI’s two drafts failed the checks, so the app’s standard sentence was used.',
  ai_limit_reached: 'This month’s AI limit was reached, so the app’s standard sentence was used.',
  time_limit_reached: 'The run ran short of time for the AI, so the app’s standard sentence was used.',
}

/** What the flag is about, from the placeholders it was given. */
function kindOf(p: AgentProposalOut): string {
  const names = new Set(p.facts.map((f) => f.name))
  if (names.has('po_number')) return 'PO ending'
  if (names.has('days_overdue')) return 'Invoice overdue'
  if (names.has('days_left')) return 'Invoice due'
  if (names.has('age_days')) return 'Hours not billed'
  return 'Flag'
}

const raisedOn = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** A refused accept, in plain words (the server's sentences: app/services/proposals.py accept). */
function plainRefusal(text: string): string {
  const gone = /no longer true \((.+?)\), so it was closed/i.exec(text)
  if (gone) return `No longer true: ${gone[1]}. The flag was closed.`
  const changed = /changed since this was proposed \((.+?) changed\)/i.exec(text)
  if (changed) {
    const names = changed[1].split(/,\s*/)
    if (names.includes('deadline')) return 'The deadline changed since this was raised. Reject it, and the agent will raise it again with the new date.'
    return `The facts changed since this was raised (${names.join(', ')}). Reject it, and the agent will raise it again with the new figures.`
  }
  if (/already decided/i.test(text)) return 'Someone already decided this one.'
  if (/expired/i.test(text)) return 'This flag expired before it was accepted.'
  return text
}

function noteText(n: AgentNoteOut): string {
  switch (n.kind) {
    case 'cap_reached':
      return `${plural(n.count, 'flag', 'flags')} not raised today: the daily limit of suggestions was reached. They are raised on a later day.`
    case 'time_limit_reached':
      return `${plural(n.count, 'flag', 'flags')} raised today with standard wording: the run ran short of time for the AI.`
    case 'run_failed':
      return `Today’s Deadline guard run failed at ${new Date(n.at).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })}. The flags below may be out of date.`
    case 'fact_changed_outside_app':
      return `${plural(n.count, 'accept was', 'accepts were')} refused in the last 7 days because a deadline or period changed with no change in the app behind it (latest ${new Date(n.at).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}). That means the data was corrected outside the app: look into each one. Your platform admin can find them in the run log.`
  }
}

function decidedLabel(p: AgentProposalOut): string {
  switch (p.status) {
    case 'accepted': return `Accepted by ${p.decided_by_email}`
    case 'edited': return `Edited and accepted by ${p.decided_by_email}`
    case 'rejected': return `Rejected: ${p.decision_reason}`
    case 'expired': return 'Expired'
    case 'closed': return p.error ? `Closed: ${p.error}` : 'Closed'
    default: return p.status
  }
}

function StandardWording({ reason }: { reason: string }) {
  if (!reason) return null
  return (
    <Tooltip title={WORDING[reason] ?? 'The app’s standard sentence was used.'}>
      <Chip size="small" variant="outlined" label="Standard wording" />
    </Tooltip>
  )
}

interface CardProps {
  p: AgentProposalOut
  refusal?: string
  busy: boolean
  onAccept: (p: AgentProposalOut) => void
  onEdit: (p: AgentProposalOut) => void
  onReject: (p: AgentProposalOut) => void
}

function SuggestionCard({ p, refusal, busy, onAccept, onEdit, onReject }: CardProps) {
  const open = p.status === 'proposed'
  return (
    <Card data-testid={`suggestion-${p.id}`} sx={{ borderRadius: 3 }}>
      <CardContent sx={{ '&:last-child': { pb: 2 } }}>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 0.5 }}>
          <Typography sx={{ fontWeight: 700 }}>{kindOf(p)}</Typography>
          <Typography variant="body2" color="text.secondary">Raised on {raisedOn(p.proposed_at)}</Typography>
          <StandardWording reason={p.standard_wording} />
        </Stack>
        <Typography sx={{ mb: 1.5, overflowWrap: 'anywhere' }}>{p.body}</Typography>
        {refusal && <Alert severity="warning" sx={{ mb: 1.5 }}>{refusal}</Alert>}
        {open
          ? (
            <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap' }}>
              <Button variant="contained" size="small" disabled={busy} onClick={() => onAccept(p)}>Accept</Button>
              <Button size="small" disabled={busy} onClick={() => onEdit(p)}>Edit</Button>
              <Button size="small" color="error" disabled={busy} onClick={() => onReject(p)}>Reject</Button>
            </Stack>
          )
          : <Chip size="small" label={decidedLabel(p)} sx={{ maxWidth: '100%' }} />}
      </CardContent>
    </Card>
  )
}

function byClient(items: AgentProposalOut[]): [string, AgentProposalOut[]][] {
  const groups = new Map<string, AgentProposalOut[]>()
  for (const p of items) {
    const key = p.client_name || 'No client'
    groups.set(key, [...(groups.get(key) ?? []), p])
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b))
}

export function AdminAgentSuggestionsPage() {
  const loaded = useLoad(() => Promise.all([api.agentProposals(AGENT), api.agentNotes(AGENT)]), [],
    'Could not load the agent suggestions')
  const [view, setView] = useState<'client' | 'newest'>('client')
  const [busy, setBusy] = useState(false)
  const [refusals, setRefusals] = useState<Record<number, string>>({})
  const [editing, setEditing] = useState<AgentProposalOut | null>(null)
  const [editText, setEditText] = useState('')
  const [rejecting, setRejecting] = useState<AgentProposalOut | null>(null)
  const [reason, setReason] = useState('')
  const [dialogError, setDialogError] = useState('')

  if (loaded.error) return <Alert severity="error">{loaded.error}</Alert>
  if (!loaded.data) return null
  const [proposals, notes] = loaded.data
  const open = proposals.filter((p) => p.status === 'proposed')
  const decided = proposals.filter((p) => p.status !== 'proposed')
    .sort((a, b) => (b.decided_at ?? '').localeCompare(a.decided_at ?? '')).slice(0, 20)

  const act = async (p: AgentProposalOut, call: () => Promise<AgentProposalOut>): Promise<boolean> => {
    setBusy(true)
    try {
      await call()
      setRefusals((r) => {
        const next = { ...r }
        delete next[p.id]
        return next
      })
      return true
    } catch (e) {
      setRefusals((r) => ({ ...r, [p.id]: plainRefusal(message(e, 'Could not save')) }))
      return false
    } finally {
      setBusy(false)
      await loaded.reload()
    }
  }

  const accept = (p: AgentProposalOut) => void act(p, () => api.acceptProposal(p.id))
  const saveEdit = async () => {
    if (!editing) return
    const p = editing
    setEditing(null)
    await act(p, () => api.acceptProposal(p.id, { body: editText }))
  }
  const saveReject = async () => {
    if (!rejecting) return
    if (!reason.trim()) {
      setDialogError('Say why: the reason helps measure and improve the agent.')
      return
    }
    const p = rejecting
    setRejecting(null)
    await act(p, () => api.rejectProposal(p.id, reason.trim()))
  }

  const card = (p: AgentProposalOut) => (
    <SuggestionCard key={p.id} p={p} refusal={refusals[p.id]} busy={busy} onAccept={accept}
      onEdit={(x) => { setEditText(x.draft_body); setEditing(x) }}
      onReject={(x) => { setReason(''); setDialogError(''); setRejecting(x) }} />
  )

  return (
    <Stack spacing={3}>
      <PageHeader
        title={open.length ? `${plural(open.length, 'flag', 'flags')} from the Deadline guard` : 'No open flags'}
        subtitle="Internal notes for your admins about billing deadlines, unbilled hours and POs ending. Nothing here is sent to a client."
        actions={(
          <ToggleButtonGroup size="small" exclusive value={view} onChange={(_, v) => v && setView(v)} aria-label="Order">
            <ToggleButton value="client">By client</ToggleButton>
            <ToggleButton value="newest">Newest first</ToggleButton>
          </ToggleButtonGroup>
        )} />

      {notes.map((n, i) => (
        <Alert key={i} severity={n.kind === 'run_failed' ? 'error' : 'warning'}>{noteText(n)}</Alert>
      ))}

      {open.length === 0 && (
        <Box sx={{ border: '1px dashed', borderColor: 'divider', borderRadius: 3, py: 3, textAlign: 'center' }}>
          <Typography color="text.secondary">Nothing waiting. New flags appear after the daily run.</Typography>
        </Box>
      )}

      {view === 'client'
        ? byClient(open).map(([client, items]) => (
          <Box component="section" key={client} aria-label={client}>
            <Typography variant="overline" color="text.secondary">
              {client} · {plural(items.length, 'flag', 'flags')}
            </Typography>
            <Stack spacing={1.5} sx={{ mt: 0.5 }}>{items.map(card)}</Stack>
          </Box>
        ))
        : <Stack spacing={1.5}>{[...open].sort((a, b) => b.proposed_at.localeCompare(a.proposed_at)).map(card)}</Stack>}

      {decided.length > 0 && (
        <Box component="section" aria-label="Recently decided">
          <Typography variant="overline" color="text.secondary">Recently decided</Typography>
          <Stack spacing={1.5} sx={{ mt: 0.5 }}>{decided.map(card)}</Stack>
        </Box>
      )}

      <Dialog open={editing !== null} onClose={() => setEditing(null)} fullWidth maxWidth="sm">
        <DialogTitle>Edit, then accept</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            Words in double braces, such as {'{{client_name}}'}, are filled in with today’s values.
          </Typography>
          <TextField multiline minRows={3} fullWidth value={editText} onChange={(e) => setEditText(e.target.value)}
            slotProps={{ htmlInput: { 'aria-label': 'Flag text', maxLength: 10000 } }} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setEditing(null)}>Cancel</Button>
          <Button variant="contained" disabled={!editText.trim()} onClick={() => void saveEdit()}>Accept edited</Button>
        </DialogActions>
      </Dialog>

      <Dialog open={rejecting !== null} onClose={() => setRejecting(null)} fullWidth maxWidth="sm">
        <DialogTitle>Reject this flag</DialogTitle>
        <DialogContent>
          <TextField autoFocus multiline minRows={2} fullWidth label="Why?" value={reason}
            error={!!dialogError} helperText={dialogError || 'The reason helps measure and improve the agent.'}
            onChange={(e) => { setReason(e.target.value); setDialogError('') }}
            slotProps={{ htmlInput: { maxLength: 2000 } }} sx={{ mt: 1 }} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setRejecting(null)}>Cancel</Button>
          <Button variant="contained" color="error" onClick={() => void saveReject()}>Reject</Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}
