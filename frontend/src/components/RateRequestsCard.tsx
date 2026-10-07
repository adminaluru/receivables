// Admin: users waiting for their requested pay rates to be approved. Approved rates are used
// for pay on hours the user submits from then on; earlier submissions keep their frozen pay.
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, Stack, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { RateRequestReview } from '../api/types'
import { formatDay, formatPay } from '../utils/format'

export function RateRequestsCard() {
  const [rows, setRows] = useState<RateRequestReview[] | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [rejecting, setRejecting] = useState<RateRequestReview | null>(null)
  const [comment, setComment] = useState('')

  const load = useCallback(async () => {
    try {
      setRows(await api.rateRequests())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load rate requests')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  async function decide(action: () => Promise<unknown>, message: string) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await action()
      setNotice(message)
      setRejecting(null)
      setComment('')
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not update the request')
    } finally {
      setBusy(false)
    }
  }

  if (rows === null && !error) return null
  const who = (r: RateRequestReview) => r.user_name || r.user_email

  return (
    <Card variant="outlined">
      <CardContent>
        <Typography variant="subtitle1" gutterBottom>Pay rate requests</Typography>
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mb: 1.5 }} onClose={() => setNotice('')}>{notice}</Alert>}
        {rows && rows.length === 0 ? (
          <Typography variant="body2" color="text.secondary">No pay rate requests waiting.</Typography>
        ) : rows && (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>User</TableCell>
                  <TableCell align="right">Current (approved)</TableCell>
                  <TableCell align="right">Requested</TableCell>
                  <TableCell>Requested on</TableCell>
                  <TableCell align="right" />
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={r.user_id}>
                    <TableCell>{who(r)}</TableCell>
                    <TableCell align="right">
                      {r.approved.hourly_rate_cents === null
                        ? 'Not set'
                        : `${formatPay(r.approved.hourly_rate_cents)} / ${formatPay(r.approved.overtime_rate_cents)} OT`}
                    </TableCell>
                    <TableCell align="right">
                      <strong>{formatPay(r.requested.hourly_rate_cents)}</strong> / {formatPay(r.requested.overtime_rate_cents)} OT
                    </TableCell>
                    <TableCell>{r.requested_at ? formatDay(r.requested_at.slice(0, 10)) : '—'}</TableCell>
                    <TableCell align="right">
                      <Stack direction="row" spacing={1} sx={{ justifyContent: 'flex-end' }}>
                        <Button size="small" disabled={busy} onClick={() => setRejecting(r)}>Reject</Button>
                        <Button size="small" variant="contained" disabled={busy}
                          onClick={() => void decide(() => api.approveRates(r.user_id, r.requested), `Approved rates for ${who(r)}.`)}>
                          Approve
                        </Button>
                      </Stack>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </CardContent>

      <Dialog open={rejecting !== null} onClose={() => !busy && setRejecting(null)} fullWidth maxWidth="sm">
        <DialogTitle>Reject pay rate request</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            {rejecting && `${who(rejecting)} keeps their current approved rates. Tell them why, so they can request the right ones.`}
          </Typography>
          <TextField label="Reason" value={comment} onChange={(e) => setComment(e.target.value)}
            fullWidth multiline minRows={2} slotProps={{ htmlInput: { maxLength: 1000 } }} autoFocus />
        </DialogContent>
        <DialogActions>
          <Button disabled={busy} onClick={() => setRejecting(null)}>Cancel</Button>
          <Button variant="contained" color="error" disabled={busy || !comment.trim()}
            onClick={() => rejecting && void decide(() => api.rejectRates(rejecting.user_id, comment.trim()),
              `Rejected the request from ${who(rejecting)}.`)}>
            Reject
          </Button>
        </DialogActions>
      </Dialog>
    </Card>
  )
}
