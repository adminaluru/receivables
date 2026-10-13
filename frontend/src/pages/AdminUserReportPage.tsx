// Admin's view of one user, in tabs: the monthly overview (same view the user sees; opens first),
// their profile (role, responsibilities and client, which the admin edits here), weekly spend with the receipts they SUBMITTED, and timesheet submissions.
// Unsubmitted receipts and daily timesheet entries never show.
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Stack, Tab, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Tabs,
  Typography,
} from '@mui/material'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import { Link as RouterLink, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { AdvanceSummary, ReceiptOut, TimesheetReview, UserOut } from '../api/types'
import { AdvanceTable } from '../components/Advances'
import { MonthlyOverviewView } from '../components/MonthlyOverviewView'
import { PageHeader } from '../components/PageHeader'
import { ProfileAssignmentForm } from '../components/ProfileAssignmentForm'
import { TimesheetDownloadCard } from '../components/TimesheetDownloadCard'
import { TimesheetSubmissionsTable } from '../components/TimesheetSubmissionsTable'
import { WeeklyReportView } from '../components/WeeklyReportView'
import { formatCents, formatDay } from '../utils/format'

type UserTab = 'overview' | 'profile' | 'spend' | 'timesheets'
const TABS: UserTab[] = ['overview', 'profile', 'spend', 'timesheets']

export function AdminUserReportPage() {
  const userId = Number(useParams().id)
  const [params, setParams] = useSearchParams()
  const tab: UserTab = TABS.includes(params.get('tab') as UserTab) ? (params.get('tab') as UserTab) : 'overview'
  const [user, setUser] = useState<UserOut | null>(null)
  const [error, setError] = useState('')
  const [hours, setHours] = useState<TimesheetReview[] | null>(null)
  const [hoursError, setHoursError] = useState('')
  const load = useCallback((day: string) => api.userWeeklyReport(userId, day), [userId])
  const loadOverview = useCallback((day: string) => api.userMonthlyOverview(userId, day), [userId])
  const [advances, setAdvances] = useState<AdvanceSummary | null>(null)
  const [advancesError, setAdvancesError] = useState('')
  useEffect(() => {
    api.userAdvances(userId).then(setAdvances)
      .catch((e) => setAdvancesError(e instanceof Error ? e.message : 'Could not load advances'))
  }, [userId])

  useEffect(() => {
    api.listUsers()
      .then((all) => {
        const u = all.find((x) => x.id === userId) ?? null
        setUser(u)
        if (!u) setError('User not found')
      })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load user'))
  }, [userId])

  useEffect(() => {
    api.userTimesheetSubmissions(userId)
      .then(setHours)
      .catch((e) => setHoursError(e instanceof Error ? e.message : 'Could not load hours'))
  }, [userId])

  return (
    <Stack spacing={2}>
      <Button component={RouterLink} to="/admin" startIcon={<ArrowBackIcon />} sx={{ alignSelf: 'flex-start' }}>
        All users
      </Button>
      {error ? <Alert severity="error">{error}</Alert> : (
        <>
          <PageHeader title={user ? user.full_name || user.email : '…'}
            subtitle={user?.full_name ? user.email : undefined} />
          <Tabs value={tab} onChange={(_, v: UserTab) => setParams({ tab: v }, { replace: true })}
            sx={{ borderBottom: 1, borderColor: 'divider' }}>
            <Tab value="overview" label="Overview" />
            <Tab value="profile" label="Profile" />
            <Tab value="spend" label="Weekly spend" />
            <Tab value="timesheets" label={hours?.some((s) => s.status === 'submitted')
              ? `Timesheets (${hours.filter((s) => s.status === 'submitted').length} waiting)` : 'Timesheets'} />
          </Tabs>

          {tab === 'profile' && <ProfileAssignmentForm userId={userId} />}

          {tab === 'overview' && (
            <Stack spacing={2}>
              <MonthlyOverviewView load={loadOverview} forAdmin advances={advances} />
              <UserAdvances summary={advances} error={advancesError} />
            </Stack>
          )}

          {tab === 'spend' && (
            <WeeklyReportView load={load}>
              {(report) => <SubmittedReceipts userId={userId} weekStart={report.week_start} />}
            </WeeklyReportView>
          )}

          {tab === 'timesheets' && (
            <Stack spacing={2}>
            <TimesheetDownloadCard userId={userId} userLabel={user?.full_name || user?.email.split('@')[0] || ''} />
            <Card variant="outlined">
              <CardContent>
                <Typography variant="subtitle1" gutterBottom>Timesheet submissions</Typography>
                {hoursError ? <Alert severity="error">{hoursError}</Alert>
                  : hours === null ? <Typography color="text.secondary">Loading…</Typography>
                  : (
                    <TimesheetSubmissionsTable
                      rows={hours}
                      showWeek
                      action={(s) => (
                        <Button size="small" component={RouterLink} to={`/admin/timesheets/${s.id}`}>
                          {s.status === 'submitted' ? 'Review' : 'View'}
                        </Button>
                      )}
                    />
                  )}
              </CardContent>
            </Card>
            </Stack>
          )}
        </>
      )}
    </Stack>
  )
}

function SubmittedReceipts({ userId, weekStart }: { userId: number; weekStart: string }) {
  const [receipts, setReceipts] = useState<ReceiptOut[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    setReceipts(null)
    setError('')
    api.userSubmittedReceipts(userId, weekStart)
      .then((r) => !cancelled && setReceipts(r))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : 'Could not load receipts'))
    return () => { cancelled = true }
  }, [userId, weekStart])

  return (
    <Card variant="outlined">
      <CardContent>
        <Typography variant="subtitle1" gutterBottom>Submitted receipts this week</Typography>
        {error ? <Alert severity="error">{error}</Alert>
          : receipts === null ? <Typography color="text.secondary">Loading…</Typography>
          : receipts.length === 0 ? <Typography color="text.secondary">No receipts submitted for this week.</Typography>
          : (
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Date</TableCell>
                    <TableCell>Merchant</TableCell>
                    <TableCell>Categories</TableCell>
                    <TableCell align="right">Total</TableCell>
                    <TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {receipts.map((r) => (
                    <TableRow key={r.id} hover>
                      <TableCell>{r.receipt_date ? formatDay(r.receipt_date, { weekday: 'short', month: 'short', day: 'numeric' }) : '—'}</TableCell>
                      <TableCell>{r.merchant || '—'}</TableCell>
                      <TableCell>{[...new Set(r.line_items.map((li) => li.category))].join(', ')}</TableCell>
                      <TableCell align="right">{formatCents(r.total_cents)}</TableCell>
                      <TableCell align="right">
                        <Button size="small" component={RouterLink} to={`/admin/users/${userId}/receipts/${r.id}`}>View</Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
          The weekly totals above include every receipt the user has confirmed, submitted or not.
        </Typography>
      </CardContent>
    </Card>
  )
}

/** Read-only list of one employee's advances, under their Overview. Managed on the Advances page. */
function UserAdvances({ summary, error }: { summary: AdvanceSummary | null; error: string }) {
  if (error) return <Alert severity="error">{error}</Alert>
  if (!summary) return null
  return (
    <Card variant="outlined">
      <CardContent sx={{ pb: 0 }}>
        <Typography variant="subtitle1">Advances</Typography>
        <Typography variant="body2" color="text.secondary">
          Approve requests and record payouts and repayments on the <RouterLink to="/admin/advances">Advances</RouterLink> page.
        </Typography>
      </CardContent>
      <AdvanceTable advances={summary.advances} empty="No advances for this employee." />
    </Card>
  )
}
