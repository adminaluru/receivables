// Previous / next / "This week" controls for a Sunday→Saturday week. Shared by the expense
// report and the timesheet so both behave identically (no navigating past the current week).
import { useState } from 'react'
import { Button, IconButton, Stack, Typography } from '@mui/material'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import { addDays, formatDay, toIsoDay } from '../utils/format'

interface Props {
  weekStart: string
  weekEnd: string
  /** Called with any day in the week to show. */
  onChange: (day: string) => void
}

export function WeekNavigator({ weekStart, weekEnd, onChange }: Props) {
  const [today] = useState(() => toIsoDay(new Date()))
  const isCurrentWeek = today >= weekStart && today <= weekEnd

  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
      <IconButton aria-label="Previous week" onClick={() => onChange(addDays(weekStart, -7))}>
        <ChevronLeftIcon />
      </IconButton>
      <Typography variant="h6" sx={{ minWidth: 0 }}>
        {formatDay(weekStart, { weekday: 'short', month: 'short', day: 'numeric' })} –{' '}
        {formatDay(weekEnd, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })}
      </Typography>
      <IconButton aria-label="Next week" onClick={() => onChange(addDays(weekStart, 7))} disabled={isCurrentWeek}>
        <ChevronRightIcon />
      </IconButton>
      {!isCurrentWeek && (
        <Button size="small" onClick={() => onChange(today)}>
          This week
        </Button>
      )}
    </Stack>
  )
}
