// The weekly report screen, shared by the user dashboard and the admin's per-user view.
// The caller passes a loader; `children` renders extra sections (the user's receipt list).
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, Skeleton, Stack, Typography } from '@mui/material'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import { Link as RouterLink } from 'react-router-dom'
import type { WeeklyReport } from '../api/types'
import { formatCents, formatDay, percentChange, toIsoDay, weekdayShort } from '../utils/format'
import { ColumnChart, HBarList } from './Charts'
import { WeekNavigator } from './WeekNavigator'

interface Props {
  load: (day: string) => Promise<WeeklyReport>
  /** Link for the "awaiting review" banner; omit to hide the action (admin view). */
  reviewLink?: string
  children?: (report: WeeklyReport) => ReactNode
  /** Change this to re-fetch the current week (e.g. after the user submits it). */
  reloadKey?: number
  /** Any day of the week to open on (default: this week). */
  initialDay?: string | null
}

export function WeeklyReportView({ load, reviewLink, children, reloadKey = 0, initialDay }: Props) {
  const [day, setDay] = useState(() => initialDay ?? toIsoDay(new Date()))
  const [report, setReport] = useState<WeeklyReport | null>(null)
  const [error, setError] = useState('')

  const fetchReport = useCallback(async () => {
    setError('')
    try {
      setReport(await load(day))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the report')
    }
  }, [load, day])

  useEffect(() => {
    void fetchReport()
  }, [fetchReport, reloadKey])

  const today = toIsoDay(new Date())

  if (error) return <Alert severity="error" action={<Button onClick={fetchReport}>Retry</Button>}>{error}</Alert>
  if (!report) return <Skeleton variant="rounded" height={420} />

  const change = percentChange(report.total_cents, report.previous_week_total_cents)

  return (
    <Stack spacing={2}>
      <WeekNavigator weekStart={report.week_start} weekEnd={report.week_end} onChange={setDay} />

      {/* Headline */}
      <Card variant="outlined">
        <CardContent>
          <Typography variant="overline" color="text.secondary">
            Spent this week
          </Typography>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={{ xs: 0.5, sm: 3 }} sx={{ alignItems: { sm: 'baseline' } }}>
            <Typography variant="h3" sx={{ fontFamily: (t) => t.typography.mono.fontFamily, fontWeight: 500, fontVariantNumeric: 'tabular-nums' }}>
              {formatCents(report.total_cents)}
            </Typography>
            <Typography color="text.secondary">
              {report.receipt_count} receipt{report.receipt_count === 1 ? '' : 's'}
            </Typography>
            {change !== null && (
              <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center' }}>
                {change >= 0 ? <TrendingUpIcon fontSize="small" /> : <TrendingDownIcon fontSize="small" />}
                <Typography>
                  {Math.abs(change)}% {change >= 0 ? 'more' : 'less'} than last week (
                  {formatCents(report.previous_week_total_cents)})
                </Typography>
              </Stack>
            )}
          </Stack>
        </CardContent>
      </Card>

      {report.pending_review_count > 0 && (
        <Alert
          severity="warning"
          action={
            reviewLink ? (
              <Button color="inherit" size="small" component={RouterLink} to={reviewLink}>
                Review
              </Button>
            ) : undefined
          }
        >
          {report.pending_review_count} receipt{report.pending_review_count === 1 ? ' is' : 's are'} not yet confirmed
          and not included in these totals.
        </Alert>
      )}

      {/* By category */}
      <Card variant="outlined">
        <CardContent>
          <Typography variant="subtitle1" gutterBottom>
            By category
          </Typography>
          {report.by_category.length === 0 ? (
            <Typography color="text.secondary">No confirmed receipts this week.</Typography>
          ) : (
            <HBarList
              total={report.total_cents}
              data={report.by_category.map((c) => ({ key: c.category, label: c.category, value: c.amount_cents }))}
            />
          )}
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1.5 }}>
            Tax and tip are included in each category, shared in proportion to the items on each receipt.
          </Typography>
        </CardContent>
      </Card>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' } }}>
        <Card variant="outlined">
          <CardContent>
            <Typography variant="subtitle1" gutterBottom>
              By day
            </Typography>
            <ColumnChart
              data={report.by_day.map((d) => ({
                key: d.day,
                label: weekdayShort(d.day),
                value: d.amount_cents,
                tooltip: `${formatDay(d.day, { weekday: 'long', month: 'short', day: 'numeric' })}: ${formatCents(d.amount_cents)}`,
                highlight: d.day === today,
              }))}
            />
          </CardContent>
        </Card>
        <Card variant="outlined">
          <CardContent>
            <Typography variant="subtitle1" gutterBottom>
              Last 8 weeks
            </Typography>
            <ColumnChart
              data={report.trend.map((w) => ({
                key: w.week_start,
                label: formatDay(w.week_start, { month: 'numeric', day: 'numeric' }),
                value: w.total_cents,
                tooltip: `Week of ${formatDay(w.week_start)}: ${formatCents(w.total_cents)}`,
                highlight: w.week_start === report.week_start,
              }))}
            />
          </CardContent>
        </Card>
      </Box>

      {children?.(report)}
    </Stack>
  )
}
