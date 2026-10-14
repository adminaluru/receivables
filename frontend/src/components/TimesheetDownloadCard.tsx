// Admin download of one employee's timesheets for a month or a week: a ZIP with each day's hours
// and notes, submission totals and pay, and the attached files (screenshots, PDFs, Word documents).
import { useState } from 'react'
import { Alert, Button, Card, CardContent, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography } from '@mui/material'
import DownloadIcon from '@mui/icons-material/Download'
import { api } from '../api/client'
import { addDays, formatDay, parseDay, toIsoDay } from '../utils/format'

type Period = 'month' | 'week'

const pad = (n: number) => String(n).padStart(2, '0')

/** 'YYYY-MM' → first and last day of that month. */
function monthRange(month: string): [string, string] {
  const [y, m] = month.split('-').map(Number)
  return [`${y}-${pad(m)}-01`, toIsoDay(new Date(y, m, 0))]
}

/** Any day → the Sunday–Saturday week containing it. */
function weekRange(day: string): [string, string] {
  const sunday = addDays(day, -parseDay(day).getDay())
  return [sunday, addDays(sunday, 6)]
}

function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function TimesheetDownloadCard({ userId, userLabel }: { userId: number; userLabel: string }) {
  const [period, setPeriod] = useState<Period>('month')
  // Default to the current month / today, computed once when the card first shows.
  const [month, setMonth] = useState(() => toIsoDay(new Date()).slice(0, 7))
  const [day, setDay] = useState(() => toIsoDay(new Date()))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const valid = period === 'month' ? /^\d{4}-\d{2}$/.test(month) : /^\d{4}-\d{2}-\d{2}$/.test(day)
  const [start, end] = valid ? (period === 'month' ? monthRange(month) : weekRange(day)) : ['', '']
  const rangeLabel = valid
    ? `${formatDay(start, { weekday: 'short', month: 'short', day: 'numeric' })} – ${formatDay(end, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })}`
    : 'Choose a period'

  async function download() {
    setBusy(true)
    setError('')
    try {
      const blob = await api.downloadUserTimesheets(userId, start, end)
      const who = userLabel.replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').toLowerCase() || 'employee'
      saveFile(blob, `timesheets_${who}_${start}_to_${end}.zip`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not download the timesheets')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card variant="outlined">
      <CardContent>
        <Typography variant="subtitle1">Download timesheets</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          A ZIP file with each day's hours and notes, submission totals and pay, and the attached files (screenshots, PDFs, Word documents).
        </Typography>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'center' } }}>
          <ToggleButtonGroup size="small" exclusive value={period} onChange={(_e, v: Period | null) => v && setPeriod(v)}>
            <ToggleButton value="month">Month</ToggleButton>
            <ToggleButton value="week">Week</ToggleButton>
          </ToggleButtonGroup>
          {period === 'month'
            ? <TextField size="small" type="month" label="Month" value={month} onChange={(e) => setMonth(e.target.value)}
                slotProps={{ inputLabel: { shrink: true } }} />
            : <TextField size="small" type="date" label="Any day in the week" value={day} onChange={(e) => setDay(e.target.value)}
                slotProps={{ inputLabel: { shrink: true } }} />}
          <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>{rangeLabel}</Typography>
          <Button variant="contained" startIcon={<DownloadIcon />} disabled={!valid || busy} onClick={download}>
            {busy ? 'Preparing…' : 'Download ZIP'}
          </Button>
        </Stack>
      </CardContent>
    </Card>
  )
}
