// "Hours without a client" on Billing › Clients and assignments: work hours since the company's
// cutoff date with no client and not marked internal, on days the person had an assignment. An
// admin picks which assignment each one was, or marks it internal. Changes billing only (pay is unchanged), works on submitted hours too, and is audited.
// Hidden when there is nothing to assign.
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Chip, MenuItem, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { UnassignedEntryOut } from '../api/types'
import { formatDay, formatMinutes } from '../utils/format'

const INTERNAL = 'internal'

export function UnassignedHoursCard({ refreshKey }: { refreshKey: number }) {
  const [rows, setRows] = useState<UnassignedEntryOut[]>([])
  const [picked, setPicked] = useState<Record<number, string>>({})
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<number | null>(null)

  const load = useCallback(async () => {
    try {
      const list = await api.unassignedTimeEntries()
      setRows(list)
      // With exactly one assignment that day, it is the obvious choice.
      setPicked(Object.fromEntries(list.filter((r) => r.choices.length === 1).map((r) => [r.id, String(r.choices[0].id)])))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load hours without a client')
    }
  }, [])

  useEffect(() => { void load() }, [load, refreshKey])

  async function assign(row: UnassignedEntryOut) {
    setBusy(row.id)
    setError('')
    setNotice('')
    try {
      const internal = picked[row.id] === INTERNAL
      await api.editTimeEntry(row.id, { assignment_id: internal ? null : Number(picked[row.id]) })
      const client = internal ? 'internal work'
        : row.choices.find((c) => String(c.id) === picked[row.id])?.client_name ?? 'the client'
      setNotice(`${row.user_name || row.user_email}'s ${formatMinutes(row.minutes)} on ${formatDay(row.work_date)} marked as ${client}.`)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not assign the hours')
    } finally {
      setBusy(null)
    }
  }

  if (rows.length === 0 && !error && !notice) return null
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Hours without a client</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Work hours with no client, on days the person had an assignment. Pick the assignment each one belongs to,
          or Internal.
          This changes billing only; pay stays as submitted.
        </Typography>
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mb: 1.5 }} onClose={() => setNotice('')}>{notice}</Alert>}
        {rows.length === 0
          ? <Typography color="text.secondary">Every hour has a client now.</Typography>
          : (
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Person</TableCell>
                    <TableCell>Day</TableCell>
                    <TableCell align="right">Hours</TableCell>
                    <TableCell>Note</TableCell>
                    <TableCell sx={{ minWidth: 180 }}>Assignment</TableCell>
                    <TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {rows.map((r) => (
                    <TableRow key={r.id}>
                      <TableCell>
                        <Typography sx={{ fontWeight: 700 }}>{r.user_name || r.user_email}</Typography>
                        {r.user_name && <Typography variant="caption" color="text.secondary">{r.user_email}</Typography>}
                      </TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        {formatDay(r.work_date, { weekday: 'short', month: 'short', day: 'numeric' })}
                        {r.submitted && <><br /><Chip size="small" label="Submitted" /></>}
                      </TableCell>
                      <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{formatMinutes(r.minutes)}</TableCell>
                      <TableCell sx={{ color: 'text.secondary' }}>{r.note || '—'}</TableCell>
                      <TableCell sx={{ px: 0.5 }}>
                        <TextField select size="small" fullWidth value={picked[r.id] ?? ''}
                          slotProps={{ htmlInput: { 'aria-label': `Assignment for ${r.user_email} on ${r.work_date}` } }}
                          onChange={(e) => setPicked((p) => ({ ...p, [r.id]: e.target.value }))}>
                          {r.choices.map((c) => <MenuItem key={c.id} value={String(c.id)}>{c.client_name}</MenuItem>)}
                          <MenuItem value={INTERNAL}>Internal</MenuItem>
                        </TextField>
                      </TableCell>
                      <TableCell align="right">
                        <Button size="small" variant="outlined" disabled={!picked[r.id] || busy !== null}
                          onClick={() => void assign(r)}>
                          Assign
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
      </CardContent>
    </Card>
  )
}
