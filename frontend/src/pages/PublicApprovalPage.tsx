// The one-click client approval page (Phase 3 Step 5b; UI spec: mobile-first, no sign-in). Opened
// from the approval email: it shows only that timesheet. The approver gives their name and email,
// then approves the hours shown or asks for changes with a note. The link works once and expires.
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Alert, Box, Button, Card, CardContent, Container, LinearProgress, Stack, TextField, Typography } from '@mui/material'
import { api } from '../api/client'
import type { PublicApprovalOut } from '../api/types'
import { formatDay } from '../utils/format'
import { emailError } from '../utils/validation'

const hours = (minutes: number) => `${Number((minutes / 60).toFixed(2))} h`
const longDate = (iso: string) => formatDay(iso, { month: 'short', day: 'numeric', year: 'numeric' })
const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

export function PublicApprovalPage() {
  const { token = '' } = useParams()
  const [data, setData] = useState<PublicApprovalOut | null>(null)
  const [error, setError] = useState('')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [changes, setChanges] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.publicApproval(token).then(setData).catch((e) => setError(message(e, 'This link isn’t valid')))
  }, [token])

  async function act(action: () => Promise<PublicApprovalOut>) {
    setBusy(true)
    setError('')
    try {
      setData(await action())
    } catch (e) {
      setError(message(e, 'Something went wrong. Please try again.'))
    } finally {
      setBusy(false)
    }
  }

  const total = data ? data.regular_minutes + data.overtime_minutes : 0
  const whoOk = name.trim() !== '' && email.trim() !== '' && !emailError(email)
  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default', py: { xs: 2, sm: 5 } }}>
      <Container maxWidth="sm">
        {!data && !error && <LinearProgress />}
        {!data && error && <Alert severity="error">{error}</Alert>}
        {data && (
          <Card>
            <CardContent sx={{ p: { xs: 2.5, sm: 3.5 } }}>
              <Stack spacing={2.5}>
                <Box>
                  <Typography variant="overline" color="text.secondary">{data.company_name}</Typography>
                  <Typography variant="h5" component="h1" sx={{ fontWeight: 800 }}>Approve timesheet</Typography>
                  <Typography color="text.secondary">
                    {data.person_name} · {data.client_name} · {longDate(data.start_date)} – {longDate(data.end_date)}
                  </Typography>
                </Box>
                <Box sx={{ display: 'grid', gap: 1, gridTemplateColumns: 'repeat(auto-fill, minmax(84px, 1fr))' }}>
                  {data.days.map((d) => (
                    <Box key={d.work_date} sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1, textAlign: 'center' }}>
                      <Typography variant="caption" color="text.secondary">
                        {formatDay(d.work_date, { weekday: 'short', day: 'numeric' })}
                      </Typography>
                      <Typography sx={{ fontFamily: 'monospace', fontWeight: 700 }}>{hours(d.regular_minutes + d.overtime_minutes)}</Typography>
                    </Box>
                  ))}
                </Box>
                <Typography>
                  Total <b>{hours(total)}</b>{data.overtime_minutes > 0 && ` (${hours(data.regular_minutes)} regular, ${hours(data.overtime_minutes)} overtime)`}
                  {data.po_numbers.length > 0 && <> · PO <span style={{ fontFamily: 'monospace' }}>{data.po_numbers.join(', ')}</span></>}
                </Typography>
                {error && <Alert severity="error">{error}</Alert>}

                {data.state === 'open' && (
                  <Stack spacing={1.5}>
                    <TextField label="Your name" value={name} required onChange={(e) => setName(e.target.value)} />
                    <TextField label="Your email" type="email" value={email} required
                      error={email !== '' && Boolean(emailError(email))} onChange={(e) => setEmail(e.target.value)} />
                    {changes === null
                      ? (
                        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
                          <Button variant="contained" size="large" disabled={busy || !whoOk}
                            onClick={() => void act(() => api.publicApprove(token, name.trim(), email.trim()))}>
                            Approve {hours(total)}
                          </Button>
                          <Button size="large" disabled={busy} onClick={() => setChanges('')}>Request changes</Button>
                        </Stack>
                      )
                      : (
                        <>
                          <TextField label="What needs changing?" multiline minRows={3} value={changes} required
                            onChange={(e) => setChanges(e.target.value)} />
                          <Stack direction="row" spacing={1.5}>
                            <Button variant="contained" color="warning" disabled={busy || !whoOk || !changes.trim()}
                              onClick={() => void act(() => api.publicRequestChanges(token, name.trim(), email.trim(), changes.trim()))}>
                              Send
                            </Button>
                            <Button disabled={busy} onClick={() => setChanges(null)}>Back</Button>
                          </Stack>
                        </>
                      )}
                  </Stack>
                )}
                {data.state === 'approved' && <Alert severity="success">Thank you: these hours are approved.</Alert>}
                {data.state === 'changes_requested' && <Alert severity="info">Thank you: your request for changes was sent.</Alert>}
                {(data.state === 'used' || data.state === 'expired') && (
                  <Alert severity="warning">This link has already been used or has expired. Ask {data.requested_by} for a new one if needed.</Alert>
                )}
                <Typography variant="caption" color="text.secondary">
                  Requested by {data.requested_by}. Single use; valid until {longDate(data.expires_at.slice(0, 10))}.
                </Typography>
              </Stack>
            </CardContent>
          </Card>
        )}
      </Container>
    </Box>
  )
}
