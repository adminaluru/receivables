// Work › Approvals (UI spec 4.3, Phase 3 Step 9). Left, "Waiting for you": pay rate requests, then
// one row per timesheet submission (oldest first) with its hours and Approve / Send back; the name
// opens the full review with the attached timesheet. Approved and sent-back submissions are one
// chip away. Right, "Waiting on clients": the client approvals (components/ClientApprovalsCard).
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Avatar, Box, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, Grid, LinearProgress,
  Link, Stack, TextField, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { TimesheetReview, TimesheetStatus } from '../api/types'
import { FilterChips } from '../components/BoardParts'
import { ClientApprovalsCard } from '../components/ClientApprovalsCard'
import { PageHeader } from '../components/PageHeader'
import { RateRequestsCard } from '../components/RateRequestsCard'
import { formatDay } from '../utils/format'
import { font } from '../tokens'

type QueueStatus = Exclude<TimesheetStatus, 'draft'>
const hours = (minutes: number) => `${(minutes / 60).toFixed(1)} h`
const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join('') || '?'

/** The line under the hours: overtime, holiday or time off, and whether a timesheet is attached. */
function detail(t: TimesheetReview): string {
  const parts = []
  if (t.overtime_minutes) parts.push(`${hours(t.overtime_minutes)} overtime`)
  if (t.holiday_minutes) parts.push(`+ ${hours(t.holiday_minutes)} holiday`)
  if (t.time_off_minutes) parts.push(`+ ${hours(t.time_off_minutes)} time off`)
  parts.push(t.attachments.length ? 'attached' : 'nothing attached')
  const text = parts.join(' · ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

function SendBackDialog({ open, onClose, onConfirm }: { open: boolean, onClose: () => void, onConfirm: (comment: string) => void }) {
  const [comment, setComment] = useState('')
  useEffect(() => { if (open) setComment('') }, [open])
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Send this timesheet back?</DialogTitle>
      <DialogContent>
        <TextField label="What to fix (the employee sees this)" value={comment} multiline minRows={2} fullWidth autoFocus sx={{ mt: 1 }}
          slotProps={{ htmlInput: { maxLength: 1000 } }} onChange={(e) => setComment(e.target.value)} />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" color="error" disabled={!comment.trim()} onClick={() => onConfirm(comment.trim())}>Send back</Button>
      </DialogActions>
    </Dialog>
  )
}

function SubmissionRow({ t, busy, onApprove, onSendBack }: {
  t: TimesheetReview, busy: boolean, onApprove: () => void, onSendBack: () => void
}) {
  const name = t.user_name || t.user_email
  const waiting = t.status === 'submitted'
  return (
    <Card>
      <CardContent sx={{ '&:last-child': { pb: 2 } }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'center' } }}>
          <Stack direction="row" spacing={2} sx={{ alignItems: 'center', flex: 1, minWidth: 0 }}>
            <Avatar sx={{ bgcolor: 'success.light', color: 'success.main', fontWeight: 700 }}>{initials(name)}</Avatar>
            <Box sx={{ minWidth: 0 }}>
              <Link component={RouterLink} to={`/admin/timesheets/${t.id}`} underline="hover"
                sx={{ fontWeight: 700, color: 'text.primary', fontSize: 17 }}>{name}</Link>
              <Typography variant="body2" color="text.secondary">
                {formatDay(t.first_day ?? t.week_start)} – {formatDay(t.last_day ?? t.week_end)}
                {t.po_warnings.length > 0 && ` · ${t.po_warnings[0]}`}
              </Typography>
            </Box>
          </Stack>
          <Box sx={{ textAlign: { sm: 'right' } }}>
            <Typography sx={{ fontFamily: font.mono, fontWeight: 600, fontSize: 20 }}>{hours(t.total_minutes)}</Typography>
            <Typography variant="caption" color="text.secondary">{detail(t)}</Typography>
          </Box>
          {waiting
            ? (
              <Stack direction="row" spacing={1}>
                <Button variant="contained" color="secondary" disabled={busy} onClick={onApprove}>Approve</Button>
                <Button variant="outlined" disabled={busy} onClick={onSendBack}>Send back</Button>
              </Stack>
            )
            : (
              <Typography variant="body2" sx={{ minWidth: 140, fontWeight: 600, color: t.status === 'approved' ? 'success.main' : 'warning.main' }}>
                {t.status === 'approved' ? 'Approved' : 'Sent back'}{t.decided_at ? ` ${formatDay(t.decided_at.slice(0, 10))}` : ''}
              </Typography>
            )}
        </Stack>
      </CardContent>
    </Card>
  )
}

export function AdminApprovalsPage() {
  const [status, setStatus] = useState<QueueStatus>('submitted')
  const [items, setItems] = useState<TimesheetReview[] | null>(null)
  const [waitingCount, setWaitingCount] = useState<number | null>(null)
  const [sendingBack, setSendingBack] = useState<TimesheetReview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback((s: QueueStatus) => {
    setError('')
    api.timesheetQueue(s)
      .then((r) => { setItems(r); if (s === 'submitted') setWaitingCount(r.length) })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load'))
  }, [])
  useEffect(() => { setItems(null); load(status) }, [status, load])

  async function decide(t: TimesheetReview, action: () => Promise<TimesheetReview>, done: string) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const after = await action()
      // Decided rows show their outcome in place until the next load.
      setItems((rows) => rows && rows.map((r) => (r.id === t.id ? after : r)))
      setWaitingCount((n) => (n === null ? n : Math.max(0, n - 1)))
      setNotice(done)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That didn’t work')
    } finally {
      setBusy(false)
    }
  }

  const n = waitingCount
  return (
    <Stack spacing={3}>
      <PageHeader
        title={n === null ? 'Approvals' : n === 0 ? 'Nothing waiting for you' : `${n} timesheet${n === 1 ? '' : 's'} waiting for you`}
        subtitle="Your team’s timesheets on the left. Approvals you’re waiting for from clients on the right." />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
      <Grid container spacing={3}>
        <Grid size={{ xs: 12, lg: 7 }}>
          <Stack spacing={1.5}>
            <Typography variant="overline" color="text.secondary">Waiting for you</Typography>
            <RateRequestsCard />
            <FilterChips<QueueStatus> value={status} onChange={setStatus} options={[
              { key: 'submitted', label: 'Waiting', count: n ?? undefined },
              { key: 'approved', label: 'Approved' },
              { key: 'returned', label: 'Sent back' },
            ]} />
            {items === null && !error && <LinearProgress />}
            {items && items.length === 0 && (
              <Typography color="text.secondary">{status === 'submitted' ? 'Nothing waiting for approval.' : 'Nothing here.'}</Typography>
            )}
            {items?.map((t) => (
              <SubmissionRow key={t.id} t={t} busy={busy}
                onApprove={() => void decide(t, () => api.approveTimesheet(t.id), `Approved: ${t.user_name || t.user_email}.`)}
                onSendBack={() => setSendingBack(t)} />
            ))}
          </Stack>
        </Grid>
        <Grid size={{ xs: 12, lg: 5 }}>
          <ClientApprovalsCard />
        </Grid>
      </Grid>
      <SendBackDialog open={sendingBack !== null} onClose={() => setSendingBack(null)}
        onConfirm={(comment) => {
          const t = sendingBack
          setSendingBack(null)
          if (t) void decide(t, () => api.returnTimesheet(t.id, comment), `Sent back to ${t.user_name || t.user_email}.`)
        }} />
    </Stack>
  )
}
