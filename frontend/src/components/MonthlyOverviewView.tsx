// One calendar month of hours worked next to expenses — the user's landing page, and the admin's
// view of a user. Hours and money have different units, so they get separate charts (never a dual
// axis). Every week of the month is always drawn — on day one the charts are empty frames that
// fill in as the user logs.
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, IconButton, Skeleton, Stack, Table, TableBody, TableCell,
  TableContainer, TableFooter, TableHead, TableRow, Typography } from '@mui/material'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import { Link as RouterLink } from 'react-router-dom'
import type { AdvanceSummary, MonthlyOverview, OverviewWeek } from '../api/types'
import { HBarList } from './Charts'
import { ChartLegend, DonutChart, StackedColumnChart } from './OverviewCharts'
import { CHART } from '../utils/chartColors'
import { formatCents, formatMinutes, formatPay, parseDay, toIsoDay } from '../utils/format'

const monthLabel = (iso: string) => parseDay(iso).toLocaleDateString('en-US', { month: 'long', year: 'numeric' })

function shiftMonth(iso: string, months: number): string {
  const d = parseDay(iso)
  return toIsoDay(new Date(d.getFullYear(), d.getMonth() + months, 1))
}

/** The part of a week that falls inside the month, e.g. "Oct 1–3" or "Oct 4–10". */
function weekLabel(w: OverviewWeek, o: MonthlyOverview): string {
  const start = w.week_start < o.month_start ? o.month_start : w.week_start
  const end = w.week_end > o.month_end ? o.month_end : w.week_end
  const a = parseDay(start)
  const b = parseDay(end)
  const month = a.toLocaleDateString('en-US', { month: 'short' })
  return a.getTime() === b.getTime() ? `${month} ${a.getDate()}` : `${month} ${a.getDate()}–${b.getDate()}`
}

/** Headline number, in the mono font used for every figure. */
function StatTile({ label, value, detail, accent }: { label: string; value: string; detail?: ReactNode; accent: string }) {
  return (
    <Card sx={{ position: 'relative', overflow: 'hidden' }}>
      <Box sx={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 4, bgcolor: accent }} />
      <CardContent>
        <Typography variant="overline" color="text.secondary">{label}</Typography>
        <Typography sx={{ fontFamily: (t) => t.typography.mono.fontFamily, fontWeight: 500, fontSize: '1.8rem', lineHeight: 1.2 }}>{value}</Typography>
        {detail && <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{detail}</Typography>}
      </CardContent>
    </Card>
  )
}

interface Props {
  /** Fetches the month containing `day` (the user's own, or a user's via the admin API). */
  load: (day: string) => Promise<MonthlyOverview>
  /** Admin view: read-only wording, no "log hours" / "set rates" calls to action. */
  forAdmin?: boolean
  /** The employee's advances: adds an "Advance paid" card next to Expenses (all time, not just this month). */
  advances?: AdvanceSummary | null
}

export function MonthlyOverviewView({ load, forAdmin = false, advances }: Props) {
  const [day, setDay] = useState(() => toIsoDay(new Date()))
  const [data, setData] = useState<MonthlyOverview | null>(null)
  const [error, setError] = useState('')
  const [showTable, setShowTable] = useState(false)

  const fetchMonth = useCallback(async () => {
    setError('')
    try {
      setData(await load(day))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the overview')
    }
  }, [load, day])
  useEffect(() => { void fetchMonth() }, [fetchMonth])

  if (error) return <Alert severity="error" action={<Button onClick={fetchMonth}>Retry</Button>}>{error}</Alert>
  if (!data) return <Skeleton variant="rounded" height={520} />

  const today = toIsoDay(new Date())
  const isCurrentMonth = today >= data.month_start && today <= data.month_end
  const nothingYet = data.total_minutes === 0 && data.expense_cents === 0
  const isThisWeek = (w: OverviewWeek) => today >= w.week_start && today <= w.week_end
  const approval = data.hours_by_approval

  const hoursData = data.weeks.map((w) => ({
    key: w.week_start,
    label: weekLabel(w, data),
    highlight: isCurrentMonth && isThisWeek(w),
    segments: [
      { name: 'Regular', value: w.regular_minutes, color: CHART.regular },
      { name: 'Overtime', value: w.overtime_minutes, color: CHART.overtime },
    ],
    tooltip: `${weekLabel(w, data)}: ${formatMinutes(w.regular_minutes + w.overtime_minutes)} `
      + `(${formatMinutes(w.regular_minutes)} regular, ${formatMinutes(w.overtime_minutes)} OT)`,
  }))
  const expenseData = data.weeks.map((w) => ({
    key: w.week_start,
    label: weekLabel(w, data),
    highlight: isCurrentMonth && isThisWeek(w),
    segments: [{ name: 'Expenses', value: w.expense_cents, color: CHART.expense }],
    tooltip: `${weekLabel(w, data)}: ${formatCents(w.expense_cents)}`,
  }))

  return (
    <Stack spacing={2.5}>
      {/* One filter row above everything it scopes */}
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
        <IconButton aria-label="Previous month" onClick={() => setDay(shiftMonth(data.month_start, -1))}><ChevronLeftIcon /></IconButton>
        <Typography variant="h6" sx={{ minWidth: 150, textAlign: 'center' }}>{monthLabel(data.month_start)}</Typography>
        <IconButton aria-label="Next month" disabled={isCurrentMonth} onClick={() => setDay(shiftMonth(data.month_start, 1))}><ChevronRightIcon /></IconButton>
        {!isCurrentMonth && <Button size="small" onClick={() => setDay(today)}>This month</Button>}
      </Stack>

      {nothingYet && (forAdmin ? (
        <Alert severity="info">Nothing logged for {monthLabel(data.month_start)} yet.</Alert>
      ) : (
        <Alert severity="info" action={
          <Stack direction="row" spacing={1}>
            <Button color="inherit" size="small" component={RouterLink} to="/timesheets">Log hours</Button>
            <Button color="inherit" size="small" component={RouterLink} to="/upload">Upload receipt</Button>
          </Stack>
        }>
          Nothing logged for {monthLabel(data.month_start)} yet — these charts fill in week by week as you add hours and receipts.
        </Alert>
      ))}

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', lg: `repeat(${advances ? 5 : 4}, 1fr)` } }}>
        <StatTile label="Hours worked" value={formatMinutes(data.total_minutes)} accent={CHART.regular}
          detail={`${formatMinutes(data.regular_minutes)} regular`} />
        <StatTile label="Overtime" value={formatMinutes(data.overtime_minutes)} accent={CHART.overtime}
          detail={data.total_minutes ? `${Math.round((data.overtime_minutes / data.total_minutes) * 100)}% of hours` : 'No hours yet'} />
        <StatTile label="Pay this month" value={formatPay(data.total_pay_cents)} accent={CHART.approved}
          detail={data.total_pay_cents === null
            ? (forAdmin ? 'Pay rates not set' : <>Set your pay rates on <RouterLink to="/timesheets">Timesheets</RouterLink></>)
            : `${formatPay(data.regular_pay_cents)} regular · ${formatPay(data.overtime_pay_cents)} OT`} />
        <StatTile label="Expenses" value={formatCents(data.expense_cents)} accent={CHART.expense}
          detail={`${data.receipt_count} confirmed receipt${data.receipt_count === 1 ? '' : 's'}`
            + (data.pending_review_count ? ` · ${data.pending_review_count} awaiting review` : '')} />
        {advances && (
          <StatTile label="Advance paid" value={formatCents(advances.paid_cents)} accent={CHART.waiting}
            detail={advances.paid_cents === 0 ? 'No advances paid'
              : `${formatCents(advances.outstanding_cents)} outstanding · ${formatCents(advances.repaid_cents)} repaid`} />
        )}
      </Box>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' } }}>
        <Card>
          <CardContent>
            <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'baseline', mb: 2, flexWrap: 'wrap', rowGap: 1 }}>
              <Typography variant="subtitle1">Hours by week</Typography>
              <ChartLegend items={[
                { color: CHART.regular, label: 'Regular', value: formatMinutes(data.regular_minutes) },
                { color: CHART.overtime, label: 'Overtime', value: formatMinutes(data.overtime_minutes) },
              ]} />
            </Stack>
            <StackedColumnChart data={hoursData} format={(m) => formatMinutes(m)} unit={60} emptyMax={40 * 60}
              ariaLabel={`Hours by week: ${hoursData.map((d) => d.tooltip).join('; ')}`} />
          </CardContent>
        </Card>
        <Card>
          <CardContent>
            <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'baseline', mb: 2, flexWrap: 'wrap', rowGap: 1 }}>
              <Typography variant="subtitle1">Expenses by week</Typography>
              <ChartLegend items={[{ color: CHART.expense, label: 'Confirmed receipts', value: formatCents(data.expense_cents) }]} />
            </Stack>
            <StackedColumnChart data={expenseData} format={(c) => `$${Math.round(c / 100).toLocaleString('en-US')}`}
              unit={100} emptyMax={100 * 100}
              ariaLabel={`Expenses by week: ${expenseData.map((d) => d.tooltip).join('; ')}`} />
          </CardContent>
        </Card>
      </Box>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' } }}>
        <Card>
          <CardContent>
            <Typography variant="subtitle1" sx={{ mb: 2 }}>Hours by approval</Typography>
            <DonutChart
              centerValue={formatMinutes(data.total_minutes)}
              centerLabel={data.total_minutes ? 'this month' : 'no hours yet'}
              ariaLabel="Hours by approval state"
              slices={[
                { name: 'Approved', value: approval.approved_minutes, color: CHART.approved, display: formatMinutes(approval.approved_minutes) },
                { name: 'Waiting for approval', value: approval.submitted_minutes, color: CHART.waiting, display: formatMinutes(approval.submitted_minutes) },
                { name: 'Not submitted', value: approval.not_submitted_minutes, color: CHART.neutral, display: formatMinutes(approval.not_submitted_minutes) },
              ]}
            />
          </CardContent>
        </Card>
        <Card>
          <CardContent>
            <Typography variant="subtitle1" sx={{ mb: 2 }}>Spending by category</Typography>
            {data.by_category.length === 0 ? (
              <Box sx={{ height: 160, display: 'grid', placeItems: 'center', borderRadius: 2, bgcolor: CHART.empty }}>
                <Typography color="text.secondary">No confirmed receipts this month yet.</Typography>
              </Box>
            ) : (
              <HBarList total={data.expense_cents}
                data={data.by_category.map((c) => ({ key: c.category, label: c.category, value: c.amount_cents }))} />
            )}
          </CardContent>
        </Card>
      </Box>

      {/* Table view: every charted value, readable without hover or color */}
      <Box>
        <Button size="small" onClick={() => setShowTable((v) => !v)}>{showTable ? 'Hide table' : 'Show as table'}</Button>
        {showTable && (
          <Card sx={{ mt: 1 }}>
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Week</TableCell>
                    <TableCell align="right">Regular</TableCell>
                    <TableCell align="right">Overtime</TableCell>
                    <TableCell align="right">Total hours</TableCell>
                    <TableCell align="right">Expenses</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {data.weeks.map((w) => (
                    <TableRow key={w.week_start}>
                      <TableCell>{weekLabel(w, data)}</TableCell>
                      <TableCell align="right">{formatMinutes(w.regular_minutes)}</TableCell>
                      <TableCell align="right">{formatMinutes(w.overtime_minutes)}</TableCell>
                      <TableCell align="right">{formatMinutes(w.regular_minutes + w.overtime_minutes)}</TableCell>
                      <TableCell align="right">{formatCents(w.expense_cents)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
                <TableFooter>
                  <TableRow>
                    <TableCell>{monthLabel(data.month_start)}</TableCell>
                    <TableCell align="right">{formatMinutes(data.regular_minutes)}</TableCell>
                    <TableCell align="right">{formatMinutes(data.overtime_minutes)}</TableCell>
                    <TableCell align="right">{formatMinutes(data.total_minutes)}</TableCell>
                    <TableCell align="right">{formatCents(data.expense_cents)}</TableCell>
                  </TableRow>
                </TableFooter>
              </Table>
            </TableContainer>
          </Card>
        )}
      </Box>

      <Typography variant="caption" color="text.secondary">
        Expenses count confirmed receipts dated in {monthLabel(data.month_start)}. Hours count days in the month; a week that
        starts or ends in another month shows only its days in this one.
      </Typography>
    </Stack>
  )
}
