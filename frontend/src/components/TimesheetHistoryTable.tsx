// The user's timesheet history: one row per submission (e.g. Mon–Wed, then Thu–Fri) plus a
// "Not submitted" row for each week's remaining days. Click a row to open its week.
import { Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@mui/material'
import type { TimesheetHistoryRow } from '../api/types'
import { formatDay, formatDayRange, formatMinutes, formatPay } from '../utils/format'
import { TimesheetStatusChip } from './common'

interface Props {
  rows: TimesheetHistoryRow[]
  /** Called with the clicked row's week. */
  onSelect?: (weekStart: string) => void
  /** Week to highlight (the one currently open). */
  selected?: string
}

export function TimesheetHistoryTable({ rows, onSelect, selected }: Props) {
  if (rows.length === 0) return <Typography color="text.secondary">No hours logged yet.</Typography>

  return (
    <TableContainer>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Week of</TableCell>
            <TableCell>Days</TableCell>
            <TableCell>Status</TableCell>
            <TableCell align="right">Total</TableCell>
            <TableCell align="right">Regular</TableCell>
            <TableCell align="right">OT</TableCell>
            <TableCell align="right">Pay</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((r) => (
            <TableRow
              key={r.submission_id ?? `pending-${r.week_start}`}
              hover={Boolean(onSelect)}
              selected={r.week_start === selected}
              onClick={onSelect ? () => onSelect(r.week_start) : undefined}
              sx={{ cursor: onSelect ? 'pointer' : 'default' }}
            >
              <TableCell sx={{ whiteSpace: 'nowrap' }}>{formatDay(r.week_start, { month: 'short', day: 'numeric', year: 'numeric' })}</TableCell>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>
                {formatDayRange(r.first_day, r.last_day, r.week_start, r.week_end)}
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                  {r.days_worked} day{r.days_worked === 1 ? '' : 's'}
                </Typography>
              </TableCell>
              <TableCell><TimesheetStatusChip status={r.status} /></TableCell>
              <TableCell align="right">{formatMinutes(r.total_minutes)}</TableCell>
              <TableCell align="right">{formatMinutes(r.regular_minutes)}</TableCell>
              <TableCell align="right" sx={{ color: r.overtime_minutes ? 'warning.dark' : undefined }}>
                {formatMinutes(r.overtime_minutes)}
              </TableCell>
              <TableCell align="right">{formatPay(r.total_pay_cents)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
