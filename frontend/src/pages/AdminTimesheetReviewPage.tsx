// Admin reviews one submission: the days it covers, hours and pay as submitted, the attached files
// that back them up, and Approve / Send back (with a comment the user will see).
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, Divider, LinearProgress, Stack,
  TextField, Typography,
} from '@mui/material'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { TimesheetReview } from '../api/types'
import { HoursStat, MoneyStat, TimesheetStatusChip } from '../components/common'
import { PageHeader } from '../components/PageHeader'
import { ScreenshotGallery } from '../components/ScreenshotGallery'
import { formatDayRange, formatPay, nonWorkSummary } from '../utils/format'

const formatWhen = (iso: string) => new Date(iso).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })

export function AdminTimesheetReviewPage() {
  const submissionId = Number(useParams().submissionId)
  const navigate = useNavigate()
  const [review, setReview] = useState<TimesheetReview | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [returnOpen, setReturnOpen] = useState(false)
  const [comment, setComment] = useState('')

  const load = useCallback(async () => {
    try {
      setReview(await api.timesheetReview(submissionId))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load')
    }
  }, [submissionId])
  useEffect(() => { void load() }, [load])

  async function decide(action: () => Promise<TimesheetReview>) {
    setBusy(true)
    setError('')
    try {
      setReview(await action())
      setReturnOpen(false)
      setComment('')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the decision')
    } finally {
      setBusy(false)
    }
  }

  const back = (
    <Button onClick={() => navigate(-1)} startIcon={<ArrowBackIcon />} sx={{ alignSelf: 'flex-start' }}>Back</Button>
  )
  if (!review) return <Stack spacing={2}>{back}{error ? <Alert severity="error">{error}</Alert> : <LinearProgress />}</Stack>

  return (
    <Stack spacing={2}>
      {back}
      <PageHeader
        title={review.user_name || review.user_email}
        badge={<TimesheetStatusChip status={review.status} />}
        subtitle={
          formatDayRange(review.first_day, review.last_day, review.week_start, review.week_end)
          + ` · ${review.days_worked} day${review.days_worked === 1 ? '' : 's'}`
          + (review.submitted_at ? ` · submitted ${formatWhen(review.submitted_at)}` : '')
        }
      />

      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {review.po_warnings.map((w) => <Alert key={w} severity="warning">{w}</Alert>)}
      {review.status === 'approved' && review.decided_at && <Alert severity="success">Approved {formatWhen(review.decided_at)}.</Alert>}
      {review.status === 'returned' && (
        <Alert severity="warning">
          Sent back{review.decided_at && ` ${formatWhen(review.decided_at)}`}: {review.admin_comment}
          <br />
          {review.acknowledged_at
            ? `The user acknowledged it ${formatWhen(review.acknowledged_at)}.`
            : 'The user has not acknowledged it yet.'}
        </Alert>
      )}

      <Card variant="outlined">
        <CardContent>
          <Typography variant="subtitle2" color="text.secondary" gutterBottom>As submitted</Typography>
          <Stack direction="row" spacing={{ xs: 3, sm: 6 }} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
            <HoursStat label="Total hours" minutes={review.total_minutes} />
            <HoursStat label="Regular" minutes={review.regular_minutes} />
            <HoursStat label="Overtime" minutes={review.overtime_minutes} warn={review.overtime_minutes > 0} />
            {review.holiday_minutes > 0 && <HoursStat label="Holiday" minutes={review.holiday_minutes} />}
            {review.time_off_minutes > 0 && <HoursStat label="Time off" minutes={review.time_off_minutes} />}
          </Stack>
          {nonWorkSummary(review) && (
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
              Holiday and time-off hours are included in the total and paid like any other hours.
            </Typography>
          )}
          <Divider sx={{ my: 1.5 }} />
          <Stack direction="row" spacing={{ xs: 3, sm: 6 }} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
            <MoneyStat label="Regular pay" cents={review.regular_pay_cents} />
            <MoneyStat label="OT pay" cents={review.overtime_pay_cents} warn={Boolean(review.overtime_pay_cents)} />
            <MoneyStat label="Total pay" cents={review.total_pay_cents} />
          </Stack>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            Rates: {formatPay(review.hourly_rate_cents)}/h regular, {formatPay(review.overtime_rate_cents)}/h overtime.
          </Typography>
        </CardContent>
      </Card>

      <Card variant="outlined">
        <CardContent>
          <Typography variant="subtitle1" gutterBottom>Approved timesheet attachments</Typography>
          <ScreenshotGallery
            attachments={review.attachments}
            load={(id) => api.timesheetReviewScreenshot(submissionId, id)}
            cachePrefix={`admin-ts-${submissionId}`}
          />
        </CardContent>
      </Card>

      {review.status === 'submitted' && (
        <Stack direction="row" spacing={1} sx={{ justifyContent: 'flex-end' }}>
          <Button color="warning" disabled={busy} onClick={() => setReturnOpen(true)}>Send back</Button>
          <Button variant="contained" color="success" disabled={busy} onClick={() => decide(() => api.approveTimesheet(submissionId))}>
            Approve
          </Button>
        </Stack>
      )}

      <Dialog open={returnOpen} onClose={() => setReturnOpen(false)} fullWidth maxWidth="sm">
        <DialogTitle>Send back to the user</DialogTitle>
        <DialogContent>
          <TextField autoFocus fullWidth multiline minRows={3} sx={{ mt: 1 }} label="What needs fixing?" value={comment}
            slotProps={{ htmlInput: { maxLength: 1000 } }} onChange={(e) => setComment(e.target.value)} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setReturnOpen(false)}>Cancel</Button>
          <Button variant="contained" color="warning" disabled={busy || !comment.trim()}
            onClick={() => decide(() => api.returnTimesheet(submissionId, comment.trim()))}>
            Send back
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}
