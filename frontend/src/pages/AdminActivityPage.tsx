// Admin: who is using the app and how — to confirm real usage during the pilot. Data comes from
// the app's own activity log (no third-party analytics). Counts only; never passwords or content.
import { useEffect, useState } from 'react'
import {
  Alert, Card, CardContent, Chip, LinearProgress, Stack, Tab, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, Tabs, Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { ActivitySummary } from '../api/types'
import { ColumnChart } from '../components/Charts'
import { PageHeader } from '../components/PageHeader'
import { formatDay } from '../utils/format'

const EVENT_LABELS: Record<string, string> = {
  login_success: 'Signed in',
  login_failed: 'Sign-in failed',
  login_locked: 'Sign-in blocked (too many tries)',
  sessions_revoked: 'Signed out on other devices',
  receipt_uploaded: 'Receipt uploaded',
  receipt_confirmed: 'Receipt confirmed',
  receipts_submitted: 'Expenses submitted',
  timesheet_saved: 'Timesheet saved',
  timesheet_submitted: 'Timesheet submitted',
  timesheet_approved: 'Timesheet approved',
  timesheet_returned: 'Timesheet sent back',
  timesheet_return_acknowledged: 'Sent-back timesheet acknowledged',
  timesheets_exported: 'Timesheets downloaded',
  advance_requested: 'Advance requested',
  advance_cancelled: 'Advance request cancelled',
  advance_recorded: 'Advance recorded',
  advance_approved: 'Advance approved',
  advance_rejected: 'Advance rejected',
  advance_paid: 'Advance paid out',
  advance_repayment_recorded: 'Advance repayment recorded',
  rates_requested: 'Pay rates requested',
  rates_approved: 'Pay rates approved',
  rates_rejected: 'Pay rates rejected',
  user_created: 'User created',
  password_reset: 'Password reset',
}
const label = (event: string) => EVENT_LABELS[event] ?? event.replace(/_/g, ' ')
const count = (n: number) => String(n)

export function AdminActivityPage() {
  const [days, setDays] = useState(14)
  const [data, setData] = useState<ActivitySummary | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    setData(null)
    setError('')
    api.activity(days)
      .then((r) => !cancelled && setData(r))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : 'Could not load activity'))
    return () => { cancelled = true }
  }, [days])

  return (
    <Stack spacing={2}>
      <PageHeader title="Activity" subtitle="Who used the app and what they did. Use it to confirm real usage during the pilot." />
      <Tabs value={days} onChange={(_, v: number) => setDays(v)}>
        <Tab value={7} label="7 days" />
        <Tab value={14} label="14 days" />
        <Tab value={30} label="30 days" />
      </Tabs>
      {error && <Alert severity="error">{error}</Alert>}
      {!data ? (!error && <LinearProgress />) : (
        <>
          <Card variant="outlined">
            <CardContent>
              <Stack direction="row" spacing={6} sx={{ flexWrap: 'wrap', rowGap: 1, mb: 2 }}>
                <Stat label="Active users" value={data.active_users} />
                <Stat label="Actions" value={data.by_day.reduce((s, d) => s + d.events, 0)} />
              </Stack>
              <Typography variant="subtitle2" gutterBottom>Active users per day</Typography>
              <ColumnChart
                format={count}
                data={data.by_day.map((d) => ({
                  key: d.day,
                  label: formatDay(d.day, { day: 'numeric' }),
                  value: d.active_users,
                  tooltip: `${formatDay(d.day)}: ${d.active_users} user(s), ${d.events} action(s)`,
                }))}
              />
            </CardContent>
          </Card>

          <Card variant="outlined">
            <CardContent>
              <Typography variant="subtitle2" gutterBottom>What people did</Typography>
              {Object.keys(data.events_by_type).length === 0 ? (
                <Typography variant="body2" color="text.secondary">No activity in this period.</Typography>
              ) : (
                <Stack direction="row" sx={{ flexWrap: 'wrap', gap: 1 }}>
                  {Object.entries(data.events_by_type).map(([event, n]) => (
                    <Chip key={event} label={`${label(event)}: ${n}`} variant="outlined"
                      color={event === 'login_failed' || event === 'login_locked' ? 'warning' : 'default'} />
                  ))}
                </Stack>
              )}
            </CardContent>
          </Card>

          <Card variant="outlined">
            <CardContent>
              <Typography variant="subtitle2" gutterBottom>Latest actions</Typography>
              <TableContainer>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>When</TableCell>
                      <TableCell>Who</TableCell>
                      <TableCell>What</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {data.recent.map((e) => (
                      <TableRow key={e.id}>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{new Date(e.created_at).toLocaleString()}</TableCell>
                        <TableCell>{e.user_email ?? (e.event === 'login_failed' ? 'Unknown account' : '—')}</TableCell>
                        <TableCell>{label(e.event)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            </CardContent>
          </Card>
        </>
      )}
    </Stack>
  )
}

function Stat({ label: text, value }: { label: string; value: number }) {
  return (
    <div>
      <Typography variant="overline" color="text.secondary">{text}</Typography>
      <Typography variant="h4" sx={{ fontVariantNumeric: 'tabular-nums' }}>{value}</Typography>
    </div>
  )
}
