// Admin's approvals: pay rate requests, client approvals (Phase 3 Step 5), then the timesheet queue
// across all users, one row per submission: waiting (oldest first), approved, sent back.
import { useEffect, useState } from 'react'
import { Alert, Button, Card, CardContent, LinearProgress, Stack, Tab, Tabs } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { TimesheetReview, TimesheetStatus } from '../api/types'
import { ClientApprovalsCard } from '../components/ClientApprovalsCard'
import { PageHeader } from '../components/PageHeader'
import { RateRequestsCard } from '../components/RateRequestsCard'
import { TimesheetSubmissionsTable } from '../components/TimesheetSubmissionsTable'

type QueueStatus = Exclude<TimesheetStatus, 'draft'>

export function AdminApprovalsPage() {
  const [status, setStatus] = useState<QueueStatus>('submitted')
  const [items, setItems] = useState<TimesheetReview[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    setItems(null)
    setError('')
    api.timesheetQueue(status)
      .then((r) => !cancelled && setItems(r))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : 'Could not load'))
    return () => { cancelled = true }
  }, [status])

  return (
    <Stack spacing={2}>
      <PageHeader title="Approvals" subtitle="Pay rate requests, and timesheets: each row is one submission. Compare the hours with the attached timesheet, then approve or send back. Within a week, decide submissions oldest first." />
      <RateRequestsCard />
      <ClientApprovalsCard />
      <Tabs value={status} onChange={(_, v: QueueStatus) => setStatus(v)}>
        <Tab value="submitted" label="Waiting" />
        <Tab value="approved" label="Approved" />
        <Tab value="returned" label="Sent back" />
      </Tabs>
      {error && <Alert severity="error">{error}</Alert>}
      <Card variant="outlined">
        <CardContent>
          {!items ? (!error && <LinearProgress />) : (
            <TimesheetSubmissionsTable
              rows={items}
              showUser
              showWeek
              empty={status === 'submitted' ? 'Nothing waiting for approval.' : 'Nothing here.'}
              action={(t) => (
                <Button size="small" variant={t.status === 'submitted' ? 'contained' : 'text'} component={RouterLink}
                  to={`/admin/timesheets/${t.id}`}>
                  {t.status === 'submitted' ? 'Review' : 'View'}
                </Button>
              )}
            />
          )}
        </CardContent>
      </Card>
    </Stack>
  )
}
