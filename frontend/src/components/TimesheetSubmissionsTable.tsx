// One row per timesheet submission (e.g. Mon–Wed, then Thu–Fri). Shared by the user's week view,
// the admin's approval queue and the admin's per-user page.
import type { ReactNode } from 'react'
import { Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@mui/material'
import type { TimesheetReview, TimesheetSubmission } from '../api/types'
import { formatDay, formatDayRange, formatMinutes, formatPay, nonWorkSummary } from '../utils/format'
import { TimesheetStatusChip } from './common'

interface Props<T extends TimesheetSubmission> {
  rows: T[]
  /** Adds a User column (admin views). */
  showUser?: boolean
  /** Adds a Week column — needed when rows span several weeks. */
  showWeek?: boolean
  /** Renders the last cell of each row (e.g. a Review or Attachments button). */
  action?: (row: T) => ReactNode
  empty?: string
}

const isReview = (row: TimesheetSubmission): row is TimesheetReview => 'user_email' in row

export function TimesheetSubmissionsTable<T extends TimesheetSubmission>(
  { rows, showUser = false, showWeek = false, action, empty = 'Nothing submitted yet.' }: Props<T>,
) {
  if (rows.length === 0) return <Typography color="text.secondary">{empty}</Typography>

  return (
    <TableContainer>
      <Table size="small">
        <TableHead>
          <TableRow>
            {showUser && <TableCell>User</TableCell>}
            {showWeek && <TableCell>Week of</TableCell>}
            <TableCell>Days</TableCell>
            <TableCell>Status</TableCell>
            <TableCell align="right">Total</TableCell>
            <TableCell align="right">Regular</TableCell>
            <TableCell align="right">OT</TableCell>
            <TableCell align="right">Pay</TableCell>
            {action && <TableCell />}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((s) => (
            <TableRow key={s.id} hover>
              {showUser && <TableCell>{isReview(s) ? s.user_name || s.user_email : s.user_id}</TableCell>}
              {showWeek && (
                <TableCell sx={{ whiteSpace: 'nowrap' }}>
                  {formatDay(s.week_start, { month: 'short', day: 'numeric', year: 'numeric' })}
                </TableCell>
              )}
              <TableCell sx={{ whiteSpace: 'nowrap' }}>
                {formatDayRange(s.first_day, s.last_day, s.week_start, s.week_end)}
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                  {s.days_worked} day{s.days_worked === 1 ? '' : 's'} · {s.attachments.length} file{s.attachments.length === 1 ? '' : 's'}
                </Typography>
              </TableCell>
              <TableCell>
                <TimesheetStatusChip status={s.status} />
                {s.status === 'returned' && s.admin_comment && (
                  <Typography variant="caption" color="warning.dark" sx={{ display: 'block', mt: 0.5, maxWidth: 260 }}>
                    “{s.admin_comment}”
                  </Typography>
                )}
              </TableCell>
              <TableCell align="right">
                {formatMinutes(s.total_minutes)}
                {nonWorkSummary(s) && (
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block', whiteSpace: 'nowrap' }}>
                    {nonWorkSummary(s)}
                  </Typography>
                )}
              </TableCell>
              <TableCell align="right">{formatMinutes(s.regular_minutes)}</TableCell>
              <TableCell align="right" sx={{ color: s.overtime_minutes ? 'warning.dark' : undefined }}>
                {formatMinutes(s.overtime_minutes)}
              </TableCell>
              <TableCell align="right">{formatPay(s.total_pay_cents)}</TableCell>
              {action && <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{action(s)}</TableCell>}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
