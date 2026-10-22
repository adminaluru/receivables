// Pop-up for timesheets the admin sent back. It can't be dismissed: it stays until the user
// acknowledges each one, and the server records when they did (shown to the admin).
import { useEffect, useState } from 'react'
import { Alert, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, Stack, Typography } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { TimesheetSubmission } from '../api/types'
import { formatDayRange, formatMinutes, formatWhen } from '../utils/format'

export function SentBackDialog() {
  const location = useLocation()
  const navigate = useNavigate()
  const [pending, setPending] = useState<TimesheetSubmission[]>([])
  const [busyId, setBusyId] = useState<number | null>(null)
  const [error, setError] = useState('')

  // Checked on every page change, so a send-back shows up without signing in again.
  useEffect(() => {
    let cancelled = false
    api.myUnacknowledgedReturns()
      .then((rows) => !cancelled && setPending(rows))
      .catch(() => {}) // the pop-up is a reminder; the Timesheets page still shows the comment
    return () => { cancelled = true }
  }, [location.pathname])

  async function acknowledge(s: TimesheetSubmission) {
    setBusyId(s.id)
    setError('')
    try {
      await api.acknowledgeReturn(s.id)
      const rest = pending.filter((p) => p.id !== s.id)
      setPending(rest)
      if (rest.length === 0 && location.pathname !== '/timesheets') navigate('/timesheets')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not acknowledge')
    } finally {
      setBusyId(null)
    }
  }

  return (
    // No onClose: Escape and backdrop clicks can't dismiss it — only acknowledging does.
    <Dialog open={pending.length > 0} fullWidth maxWidth="sm" aria-labelledby="sent-back-title">
      <DialogTitle id="sent-back-title">
        {pending.length === 1 ? 'A timesheet was sent back' : `${pending.length} timesheets were sent back`}
      </DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          <Typography color="text.secondary">
            The admin sent these back for changes. Their days are open again: fix them on the Timesheets page and submit.
          </Typography>
          {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
          {pending.map((s) => (
            <Card key={s.id} variant="outlined">
              <CardContent>
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ justifyContent: 'space-between', alignItems: { sm: 'flex-start' } }}>
                  <div>
                    <Typography sx={{ fontWeight: 650 }}>
                      {formatDayRange(s.first_day, s.last_day, s.week_start, s.week_end)} · {formatMinutes(s.total_minutes)}
                    </Typography>
                    {s.decided_at && (
                      <Typography variant="caption" color="text.secondary">Sent back {formatWhen(s.decided_at)}</Typography>
                    )}
                  </div>
                  <Button variant="contained" size="small" disabled={busyId !== null} onClick={() => void acknowledge(s)}
                    sx={{ flexShrink: 0 }}>
                    Acknowledge
                  </Button>
                </Stack>
                <Alert severity="warning" sx={{ mt: 1.5 }}><strong>Admin's comment:</strong> {s.admin_comment}</Alert>
              </CardContent>
            </Card>
          ))}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Typography variant="caption" color="text.secondary" sx={{ px: 2 }}>
          Acknowledge each one to continue.
        </Typography>
      </DialogActions>
    </Dialog>
  )
}
