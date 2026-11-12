// Client page › Waiting to send (Phase 6 Step 5b, P6-18): the client emails the app sends by itself
// (approval reminders, accepted agent emails) wait here for the client's daily send. Every contact
// gets one email a day with all of their items. Each row says when it goes and, when a contact is at
// the limit, why it waits. An admin can cancel one (audited); a cancelled approval reminder skips
// that one only.
import { useState } from 'react'
import {
  Alert, Button, Card, CardContent, Chip, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle,
  LinearProgress, Stack, Table, TableBody, TableCell, TableHead, TableRow, Typography,
} from '@mui/material'
import { api } from '../api/client'
import { useLoad } from '../api/useLoad'
import type { WaitingEmailOut } from '../api/types'
import { formatWhen } from '../utils/format'

export function WaitingEmailsCard({ partyId }: { partyId: number }) {
  const { data, error, setError, reload } = useLoad(() => api.waitingEmails(partyId), [partyId],
    'Could not load the waiting emails')
  const [cancelling, setCancelling] = useState<WaitingEmailOut | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')

  async function cancel() {
    if (!cancelling) return
    setBusy(true)
    try {
      await api.cancelWaitingEmail(cancelling.id)
      setNotice(`Cancelled: ${cancelling.description}. Recorded in the audit log.`)
      setCancelling(null)
      void reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not cancel the email')
      setCancelling(null)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Waiting to send</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Reminders and accepted agent emails go out once a day, at the send time in this client's time zone.
          Each contact gets one email with everything for them that day.
        </Typography>
        {error && <Alert severity="error" onClose={() => setError('')} sx={{ mb: 1 }}>{error}</Alert>}
        {notice && <Alert severity="success" onClose={() => setNotice('')} sx={{ mb: 1 }}>{notice}</Alert>}
        {!data ? (!error && <LinearProgress />) : data.length === 0
          ? <Typography color="text.secondary">Nothing is waiting.</Typography>
          : (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Email</TableCell>
                  <TableCell>To</TableCell>
                  <TableCell>Goes out</TableCell>
                  <TableCell />
                </TableRow>
              </TableHead>
              <TableBody>
                {data.map((w) => (
                  <TableRow key={w.id}>
                    <TableCell>
                      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                        <span>{w.description}</span>
                        {w.source === 'agent' && <Chip size="small" label="Agent" />}
                      </Stack>
                    </TableCell>
                    <TableCell sx={{ color: 'text.secondary' }}>{w.recipients.join(', ') || '—'}</TableCell>
                    <TableCell>
                      {w.sends_at ? formatWhen(w.sends_at) : '—'}
                      {w.reason && (
                        <Typography variant="body2" color="warning.main">Waiting: {w.reason}</Typography>
                      )}
                    </TableCell>
                    <TableCell align="right">
                      <Button size="small" color="error" onClick={() => setCancelling(w)}>Cancel</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
      </CardContent>
      <Dialog open={cancelling !== null} onClose={() => setCancelling(null)}>
        <DialogTitle>Cancel this email?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            {cancelling?.description}. It won't be sent.
            {cancelling?.source === 'automatic' && ' The next reminder still comes on its usual schedule.'}
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setCancelling(null)}>Keep it</Button>
          <Button color="error" variant="contained" disabled={busy} onClick={() => void cancel()}>Cancel email</Button>
        </DialogActions>
      </Dialog>
    </Card>
  )
}
