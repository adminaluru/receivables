// Log hours for a Sunday→Saturday week and submit them for admin approval, in as many batches
// as needed (e.g. Mon–Wed now, Thu–Fri later — each becomes its own row). Shows pay from the
// user's hourly and OT rates. The regular/OT split and all pay maths happen on the backend.
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import {
  Alert, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, Divider, MenuItem, Skeleton, Stack,
  Table, TableBody, TableCell, TableContainer, TableFooter, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { EntryType, RateStatus, TimesheetHistoryRow, TimesheetSubmission, TimesheetWeek } from '../api/types'
import { HoursStat, MoneyStat, TimesheetStatusChip } from '../components/common'
import { PageHeader } from '../components/PageHeader'
import { ScreenshotGallery } from '../components/ScreenshotGallery'
import { TimesheetHistoryTable } from '../components/TimesheetHistoryTable'
import { TimesheetSubmissionsTable } from '../components/TimesheetSubmissionsTable'
import { WeekNavigator } from '../components/WeekNavigator'
import {
  ENTRY_TYPE_LABEL, formatDay, formatMinutes, formatPay, hoursInputToMinutes, inputToCents, minutesToInput, toIsoDay,
  weekFromLink,
} from '../utils/format'

interface Row {
  hours: string
  /** One type per day: a mixed day (e.g. 4h work + 4h time off) takes its main type, explained in the note. */
  type: EntryType
  note: string
}

// Screenshots, PDFs and Word documents (the server checks the actual file contents too).
const ACCEPT = 'image/jpeg,image/png,image/webp,application/pdf,.pdf,.docx,.doc,'
  + 'application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword'

// A day logged as 0 hours shows "0"; only a day never entered is blank.
const rowsFrom = (w: TimesheetWeek): Row[] => w.days.map((d) => ({
  hours: d.logged && d.minutes === 0 ? '0' : minutesToInput(d.minutes), type: d.entry_type, note: d.note,
}))

/** Whether the row counts as logged: any hours typed (0 included), a note, or a type other than work.
 *  Blank rows are not sent. */
const isEntered = (r: Row): boolean => r.hours.trim() !== '' || r.note.trim() !== '' || r.type !== 'work'

export function TimesheetPage() {
  const [params] = useSearchParams()
  // Opens on ?week= when linked from Notifications, otherwise on this week.
  const [day, setDay] = useState(() => weekFromLink(params.get('week')) ?? toIsoDay(new Date()))
  const [week, setWeek] = useState<TimesheetWeek | null>(null)
  const [rows, setRows] = useState<Row[]>([])
  const [history, setHistory] = useState<TimesheetHistoryRow[]>([])
  const [loadError, setLoadError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [viewing, setViewing] = useState<TimesheetSubmission | null>(null)
  const [submitOpen, setSubmitOpen] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const loadWeek = useCallback(async () => {
    setLoadError('')
    try {
      const w = await api.myTimesheet(day)
      setWeek(w)
      setRows(rowsFrom(w))
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : 'Could not load the timesheet')
    }
  }, [day])

  const loadHistory = useCallback(async () => {
    try {
      setHistory(await api.myTimesheetHistory())
    } catch {
      setHistory([]) // history is secondary; the week grid still works without it
    }
  }, [])

  useEffect(() => { void loadWeek() }, [loadWeek])
  useEffect(() => { void loadHistory() }, [loadHistory])

  if (loadError) return <Alert severity="error" action={<Button onClick={loadWeek}>Retry</Button>}>{loadError}</Alert>
  if (!week) return <Skeleton variant="rounded" height={420} />

  const today = toIsoDay(new Date())
  const minutes = rows.map((r) => hoursInputToMinutes(r.hours))
  const editable = (i: number) => !week.days[i].locked
  const invalid = minutes.some((m, i) => editable(i) && m === null)
  const dirty = rows.some((r, i) => editable(i) && (minutes[i] !== week.days[i].minutes || r.type !== week.days[i].entry_type
    || r.note.trim() !== week.days[i].note || isEntered(r) !== week.days[i].logged))
  const enteredTotal = minutes.reduce<number>((sum, m) => sum + (m ?? 0), 0)
  const submissionStatus = new Map(week.submissions.map((s) => [s.id, s.status]))
  const latest = week.submissions.at(-1)
  // Pay is frozen at submission, so the server requires admin-approved rates before submitting.
  const ratesMissing = week.rates.hourly_rate_cents === null || week.rates.overtime_rate_cents === null

  // Future days may be logged but not submitted (the server enforces it; this mirrors it in the UI).
  const isFuture = (workDate: string) => workDate > today
  // Submittable hours as typed — days up to today (saved automatically when the user clicks Submit).
  const submittable = (i: number) => editable(i) && !isFuture(week.days[i].work_date) && isEntered(rows[i])
  const pendingTyped = minutes.reduce<number>((sum, m, i) => sum + (submittable(i) ? m ?? 0 : 0), 0)
  const canSubmit = week.days.some((_, i) => submittable(i))
  // 0-hour days need no pay rate; the server only asks for one when there are hours to pay.
  const needsRates = week.rates.hourly_rate_cents === null && pendingTyped > 0
  const unsubmittedDays = week.days.filter((d) => !d.locked && d.logged)
  const pendingDays = unsubmittedDays.filter((d) => !isFuture(d.work_date))
  const heldBackDays = unsubmittedDays.filter((d) => isFuture(d.work_date))
  const pendingTotal = pendingDays.reduce((sum, d) => sum + d.minutes, 0)

  const setRow = (i: number, patch: Partial<Row>) => {
    setNotice('')
    setRows((prev) => prev.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  }

  function goTo(newDay: string) {
    if (dirty && !window.confirm('Discard unsaved hours for this week?')) return
    setNotice('')
    setError('')
    setWeek(null)
    setDay(newDay)
  }

  /** Runs a server action that returns the updated week, with shared busy/error handling.
   *  Resolves to whether it succeeded. */
  async function act(action: () => Promise<TimesheetWeek>, success: string, keepRows = false): Promise<boolean> {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const w = await action()
      setWeek(w)
      if (!keepRows) setRows(rowsFrom(w))
      setNotice(success)
      void loadHistory()
      return true
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong')
      return false
    } finally {
      setBusy(false)
    }
  }

  const save = (): Promise<boolean> => {
    if (invalid) return Promise.resolve(false)
    // Submitted days are kept by the server as they are, so only the editable days are sent.
    return act(() => api.saveTimesheet({
      week_start: week.week_start,
      // Blank days are left out (cleared); a day typed as 0 is kept as a logged 0-hour day.
      days: week.days
        .map((d, i) => ({ work_date: d.work_date, minutes: minutes[i] ?? 0, entry_type: rows[i].type, note: rows[i].note.trim(), i }))
        .filter(({ i }) => !week.days[i].locked && isEntered(rows[i]))
        .map(({ i: _i, ...day }) => day),
    }), 'Timesheet saved.')
  }

  /** Save any edits first, then open the submit dialog (attachments + confirm). */
  async function openSubmit() {
    if (dirty && !(await save())) return
    setSubmitOpen(true)
  }

  async function uploadAttachments(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? [])
    e.target.value = ''
    for (const file of files) {
      // Keep unsaved hour edits on screen while files upload.
      await act(() => api.addTimesheetScreenshot(week!.week_start, file), `${file.name} attached.`, true)
    }
  }

  const removeAttachment = (id: number) => {
    if (!window.confirm('Remove this file?')) return
    void act(() => api.removeTimesheetScreenshot(week.week_start, id), 'File removed.', true)
  }

  async function submit() {
    const hours = formatMinutes(pendingTotal)
    if (await act(() => api.submitTimesheet(week!.week_start), `Submitted ${hours} for approval. Those days are now locked.`)) {
      setSubmitOpen(false)
    }
  }

  const weeklyLimit = formatMinutes(week.weekly_regular_minutes)
  const overtimeRule = week.daily_regular_minutes === null
    ? `Regular time is up to ${weeklyLimit} a week; hours beyond that are overtime.`
    : `Regular time is up to ${formatMinutes(week.daily_regular_minutes)} a day and ${weeklyLimit} a week; hours beyond either limit are overtime.`
  // While editing, the saved split is stale (the weekly cap can move OT between days), so fade it.
  const splitColor = dirty ? 'text.disabled' : undefined

  return (
    <Stack spacing={2}>
      <PageHeader title="Timesheet" subtitle="Log hours for the week, then submit them for approval — all at once or a few days at a time." />
      <WeekNavigator weekStart={week.week_start} weekEnd={week.week_end} onChange={goTo} />

      {latest?.status === 'returned' && (
        <Alert severity="warning">
          <strong>Sent back by the admin:</strong> {latest.admin_comment} — those days are open again; fix them and submit.
        </Alert>
      )}

      <Card variant="outlined">
        <CardContent>
          <Stack direction="row" spacing={{ xs: 3, sm: 6 }} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
            <HoursStat label="Total hours" minutes={week.total_minutes} />
            <HoursStat label="Regular" minutes={week.regular_minutes} />
            <HoursStat label="Overtime" minutes={week.overtime_minutes} warn={week.overtime_minutes > 0} />
          </Stack>
          <Divider sx={{ my: 1.5 }} />
          <Stack direction="row" spacing={{ xs: 3, sm: 6 }} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
            <MoneyStat label="Regular pay" cents={week.regular_pay_cents} />
            <MoneyStat label="OT pay" cents={week.overtime_pay_cents} warn={Boolean(week.overtime_pay_cents)} />
            <MoneyStat label="Total pay this week" cents={week.total_pay_cents} />
          </Stack>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            {overtimeRule}
            {ratesMissing
              ? ' Pay appears once the admin approves your pay rates (request them below). You can submit hours after that.'
              : ' Pay is fixed when you submit: the admin approves that exact amount.'}
          </Typography>
        </CardContent>
      </Card>

      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {notice && !dirty && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
      {dirty && <Alert severity="info">Unsaved changes. Regular, OT and pay update when you save.</Alert>}

      <Card variant="outlined">
        <CardContent>
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Day</TableCell>
                  <TableCell sx={{ width: 110 }}>Hours</TableCell>
                  <TableCell sx={{ width: 130 }}>Type</TableCell>
                  <TableCell>Note</TableCell>
                  <TableCell align="right" sx={{ width: 90 }}>Regular</TableCell>
                  <TableCell align="right" sx={{ width: 90 }}>OT</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {week.days.map((d, i) => {
                  const status = d.submission_id !== null ? submissionStatus.get(d.submission_id) : undefined
                  return (
                    <TableRow key={d.work_date} selected={d.work_date === today}>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        {formatDay(d.work_date, { weekday: 'short', month: 'short', day: 'numeric' })}
                        {status && <><br /><TimesheetStatusChip status={status} /></>}
                      </TableCell>
                      <TableCell sx={{ px: 0.5 }}>
                        <TextField
                          size="small"
                          value={rows[i].hours}
                          placeholder="0"
                          disabled={!editable(i)}
                          error={editable(i) && minutes[i] === null}
                          slotProps={{ htmlInput: { inputMode: 'decimal', 'aria-label': `Hours on ${d.work_date}` } }}
                          onChange={(e) => setRow(i, { hours: e.target.value })}
                        />
                      </TableCell>
                      <TableCell sx={{ px: 0.5 }}>
                        <TextField
                          select
                          size="small"
                          fullWidth
                          value={rows[i].type}
                          disabled={!editable(i)}
                          slotProps={{ htmlInput: { 'aria-label': `Type of day on ${d.work_date}` } }}
                          onChange={(e) => setRow(i, { type: e.target.value as EntryType })}
                        >
                          {(Object.keys(ENTRY_TYPE_LABEL) as EntryType[]).map((t) => (
                            <MenuItem key={t} value={t}>{ENTRY_TYPE_LABEL[t]}</MenuItem>
                          ))}
                        </TextField>
                      </TableCell>
                      <TableCell sx={{ px: 0.5 }}>
                        <TextField
                          size="small"
                          fullWidth
                          value={rows[i].note}
                          placeholder={d.locked ? '' : 'Optional'}
                          disabled={!editable(i)}
                          slotProps={{ htmlInput: { maxLength: 500, 'aria-label': `Note for ${d.work_date}` } }}
                          onChange={(e) => setRow(i, { note: e.target.value })}
                        />
                      </TableCell>
                      <TableCell align="right" sx={{ color: splitColor }}>
                        {d.regular_minutes ? formatMinutes(d.regular_minutes) : '—'}
                      </TableCell>
                      <TableCell align="right" sx={{ color: splitColor ?? (d.overtime_minutes ? 'warning.dark' : undefined) }}>
                        {d.overtime_minutes ? formatMinutes(d.overtime_minutes) : '—'}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
              <TableFooter>
                <TableRow>
                  <TableCell>Total</TableCell>
                  <TableCell>{formatMinutes(enteredTotal)}</TableCell>
                  <TableCell />
                  <TableCell />
                  <TableCell align="right" sx={{ color: splitColor }}>{formatMinutes(week.regular_minutes)}</TableCell>
                  <TableCell align="right" sx={{ color: splitColor }}>{formatMinutes(week.overtime_minutes)}</TableCell>
                </TableRow>
              </TableFooter>
            </Table>
          </TableContainer>

          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mt: 2, justifyContent: 'space-between', alignItems: { sm: 'center' } }}>
            <Typography variant="caption" color="text.secondary">
              Enter hours as 8, 8.5 or 8:30. <strong>Save week</strong> keeps a draft;{' '}
              <strong>Submit for approval</strong> sends days up to today to the admin and locks them; future days wait.
            </Typography>
            <Stack direction="row" spacing={1} sx={{ flexShrink: 0 }}>
              <Button disabled={!dirty || busy} onClick={() => { setRows(rowsFrom(week)); setError('') }}>
                Undo
              </Button>
              <Button variant="outlined" disabled={!dirty || invalid || busy} onClick={() => void save()}>
                Save week
              </Button>
              <Button variant="contained" color="success" disabled={!canSubmit || invalid || busy || needsRates}
                title={needsRates ? 'Your pay rates need admin approval first' : undefined}
                onClick={() => void openSubmit()}>
                Submit for approval
              </Button>
            </Stack>
          </Stack>
        </CardContent>
      </Card>

      <Card variant="outlined">
        <CardContent>
          <Typography variant="subtitle1" gutterBottom>Submissions this week</Typography>
          <TimesheetSubmissionsTable
            rows={week.submissions}
            empty="Nothing submitted for this week yet."
            action={(s) => <Button size="small" onClick={() => setViewing(s)}>Attachments</Button>}
          />
        </CardContent>
      </Card>

      <PayRatesCard onChanged={() => { void loadWeek(); void loadHistory() }} />

      <Card variant="outlined">
        <CardContent>
          <Typography variant="subtitle1" gutterBottom>Past weeks</Typography>
          <TimesheetHistoryTable rows={history} onSelect={goTo} selected={week.week_start} />
        </CardContent>
      </Card>

      <Dialog open={viewing !== null} onClose={() => setViewing(null)} fullWidth maxWidth="md">
        <DialogTitle>Submitted attachments</DialogTitle>
        <DialogContent>
          {viewing && (
            <ScreenshotGallery
              attachments={viewing.attachments}
              load={(id) => api.timesheetScreenshot(week.week_start, id)}
              cachePrefix={`ts-${week.week_start}`}
            />
          )}
        </DialogContent>
        <DialogActions><Button onClick={() => setViewing(null)}>Close</Button></DialogActions>
      </Dialog>

      <Dialog open={submitOpen} onClose={() => !busy && setSubmitOpen(false)} fullWidth maxWidth="md">
        <DialogTitle>Submit hours for approval</DialogTitle>
        <DialogContent>
          <Stack spacing={2}>
            {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
            {pendingDays.length === 0 ? (
              <Alert severity="info">
                {heldBackDays.length
                  ? 'Only future days are left. They can be submitted once their date arrives.'
                  : 'There are no new hours to submit for this week.'}
              </Alert>
            ) : (
              <>
                <Typography>
                  These days will be sent to the admin as one submission and locked:
                </Typography>
                <Table size="small">
                  <TableBody>
                    {pendingDays.map((d) => (
                      <TableRow key={d.work_date}>
                        <TableCell>{formatDay(d.work_date, { weekday: 'long', month: 'short', day: 'numeric' })}</TableCell>
                        <TableCell align="right">{formatMinutes(d.minutes)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                  <TableFooter>
                    <TableRow>
                      <TableCell>Total</TableCell>
                      <TableCell align="right">{formatMinutes(pendingTotal)}</TableCell>
                    </TableRow>
                  </TableFooter>
                </Table>
              </>
            )}
            {heldBackDays.length > 0 && pendingDays.length > 0 && (
              <Alert severity="info">
                Not included — future dates can't be submitted yet:{' '}
                {heldBackDays.map((d) => `${formatDay(d.work_date, { weekday: 'short', month: 'short', day: 'numeric' })} (${formatMinutes(d.minutes)})`).join(', ')}.
                They stay saved as a draft.
              </Alert>
            )}
            <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <Typography variant="subtitle2">Approved timesheet: screenshot, PDF or Word document (required)</Typography>
              <Button size="small" startIcon={<AttachFileIcon />} disabled={busy} onClick={() => fileRef.current?.click()}>
                Attach file
              </Button>
              <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={uploadAttachments} />
            </Stack>
            <ScreenshotGallery
              attachments={week.pending_attachments}
              load={(id) => api.timesheetScreenshot(week.week_start, id)}
              cachePrefix={`ts-${week.week_start}`}
              onRemove={removeAttachment}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button disabled={busy} onClick={() => setSubmitOpen(false)}>Cancel</Button>
          <Button variant="contained" color="success" onClick={() => void submit()}
            disabled={busy || pendingDays.length === 0 || week.pending_attachments.length === 0}>
            {week.pending_attachments.length === 0 ? 'Attach a file to submit' : `Submit ${formatMinutes(pendingTotal)}`}
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}

/** The user's pay rates: the admin-approved ones (used for pay), and a form to request new ones.
 *  A request waits for the admin; until then the approved rates stay in force. */
function PayRatesCard({ onChanged }: { onChanged: () => void }) {
  const [status, setStatus] = useState<RateStatus | null>(null)
  const [hourly, setHourly] = useState('')
  const [overtime, setOvertime] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setStatus(await api.myRates())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load pay rates')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  const hourlyCents = inputToCents(hourly)
  const overtimeCents = inputToCents(overtime)
  const invalid = !hourlyCents || !overtimeCents // both required, above zero

  async function run(action: () => Promise<RateStatus>, message: string) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      setStatus(await action())
      setNotice(message)
      setHourly('')
      setOvertime('')
      onChanged()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not update pay rates')
    } finally {
      setBusy(false)
    }
  }

  if (!status) return error ? <Alert severity="error">{error}</Alert> : <Skeleton variant="rounded" height={160} />
  const { approved, requested } = status
  const hasApproved = approved.hourly_rate_cents !== null

  return (
    <Card variant="outlined">
      <CardContent>
        <Typography variant="subtitle1" gutterBottom>Pay rates</Typography>
        <Stack direction="row" spacing={{ xs: 3, sm: 6 }} sx={{ flexWrap: 'wrap', rowGap: 1, mb: 1.5 }}>
          <MoneyStat label="Approved hourly" cents={approved.hourly_rate_cents} />
          <MoneyStat label="Approved overtime" cents={approved.overtime_rate_cents} />
        </Stack>
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mb: 1.5 }} onClose={() => setNotice('')}>{notice}</Alert>}
        {status.admin_comment && !requested && (
          <Alert severity="warning" sx={{ mb: 1.5 }}>
            <strong>Your last request was not approved:</strong> {status.admin_comment}
          </Alert>
        )}
        {requested ? (
          <Alert severity="info" sx={{ mb: 1.5 }} action={
            <Button color="inherit" size="small" disabled={busy}
              onClick={() => void run(api.cancelRateRequest, 'Request cancelled.')}>Cancel request</Button>
          }>
            Waiting for the admin to approve {formatPay(requested.hourly_rate_cents)}/h
            and {formatPay(requested.overtime_rate_cents)}/h overtime
            {status.requested_at ? ` (requested ${formatDay(status.requested_at.slice(0, 10))})` : ''}.
          </Alert>
        ) : (
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'flex-start' } }}>
            <TextField label="Hourly rate $" value={hourly} placeholder="e.g. 25.00"
              error={hourly !== '' && !hourlyCents}
              slotProps={{ htmlInput: { inputMode: 'decimal' } }} onChange={(e) => setHourly(e.target.value)} />
            <TextField label="Overtime hourly rate $" value={overtime} placeholder="e.g. 37.50"
              error={overtime !== '' && !overtimeCents}
              slotProps={{ htmlInput: { inputMode: 'decimal' } }} onChange={(e) => setOvertime(e.target.value)} />
            <Button variant="contained" disabled={invalid || busy} sx={{ mt: { sm: 1 } }}
              onClick={() => void run(
                () => api.requestRates({ hourly_rate_cents: hourlyCents, overtime_rate_cents: overtimeCents }),
                'Request sent. The admin will review it.')}>
              {hasApproved ? 'Request change' : 'Request approval'}
            </Button>
          </Stack>
        )}
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
          Regular hours are paid at the hourly rate and overtime hours at the overtime rate. New rates apply
          once the admin approves them, to days you submit after that. Submitted hours keep the pay they were submitted with.
        </Typography>
      </CardContent>
    </Card>
  )
}
