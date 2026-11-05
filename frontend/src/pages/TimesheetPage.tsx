// Log hours for a Sunday→Saturday week and submit them for admin approval, in as many batches
// as needed (e.g. Mon–Wed now, Thu–Fri later — each becomes its own row). Each day has lines of
// client, type, hours and note (e.g. 4h for one client + 4h for another). Shows pay from the
// user's hourly and OT rates. The regular/OT split and all pay maths happen on the backend, on
// each day's total.
import { Fragment, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import {
  Alert, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, Divider, IconButton, MenuItem,
  Skeleton, Stack, Table, TableBody, TableCell, TableContainer, TableFooter, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import CloseIcon from '@mui/icons-material/Close'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useLoad } from '../api/useLoad'
import type {
  EntryType, MyAssignmentOut, RateStatus, TimeEntryIn, TimesheetDay, TimesheetHistoryRow, TimesheetSubmission,
  TimesheetWeek,
} from '../api/types'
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

/** One line of a day. `client` is an assignment id, INTERNAL, or '' (not picked yet). */
interface Line {
  key: number
  work_date: string
  client: string
  type: EntryType
  hours: string
  note: string
}

const INTERNAL = 'internal'
let nextKey = 1

// Screenshots, PDFs and Word documents (the server checks the actual file contents too).
const ACCEPT = 'image/jpeg,image/png,image/webp,application/pdf,.pdf,.docx,.doc,'
  + 'application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword'

const activeOn = (a: MyAssignmentOut, day: string) => a.start_date <= day && (a.end_date === null || a.end_date >= day)

/** The client a new line starts with: the only assignment active that day, Internal when there is
 *  none, and nothing (the user picks) when there are several. */
function defaultClient(assignments: MyAssignmentOut[], day: string): string {
  const active = assignments.filter((a) => activeOn(a, day))
  if (active.length === 1) return String(active[0].id)
  return active.length === 0 ? INTERNAL : ''
}

const blankLine = (assignments: MyAssignmentOut[], day: string): Line => ({
  key: nextKey++, work_date: day, client: defaultClient(assignments, day), type: 'work', hours: '', note: '',
})

// An entry logged as 0 hours shows "0"; a day never entered gets one blank line.
const linesFrom = (w: TimesheetWeek, assignments: MyAssignmentOut[]): Line[] => w.days.flatMap((d) => (
  d.entries.length === 0 ? [blankLine(assignments, d.work_date)] : d.entries.map((e) => ({
    // No client and not internal = not assigned yet: the user picks one.
    key: nextKey++, work_date: d.work_date,
    client: e.assignment_id !== null ? String(e.assignment_id) : e.internal ? INTERNAL : '',
    type: e.entry_type, hours: e.minutes === 0 ? '0' : minutesToInput(e.minutes), note: e.note,
  }))
))

/** Whether the line counts as logged: any hours typed (0 included), a note, or a type other than work.
 *  Blank lines are not sent. */
const isEntered = (l: Line): boolean => l.hours.trim() !== '' || l.note.trim() !== '' || l.type !== 'work'

const toEntry = (l: Line): TimeEntryIn => ({
  work_date: l.work_date, assignment_id: l.client === INTERNAL || l.client === '' ? null : Number(l.client),
  internal: l.client === INTERNAL,
  minutes: hoursInputToMinutes(l.hours) ?? 0, entry_type: l.type, note: l.note.trim(),
})

/** The saved entries of the editable days, in the shape the editor sends, to tell if anything changed. */
const savedEntries = (w: TimesheetWeek): TimeEntryIn[] => w.days.filter((d) => !d.locked).flatMap((d) => d.entries.map((e) => ({
  work_date: e.work_date, assignment_id: e.assignment_id, internal: e.internal, minutes: e.minutes,
  entry_type: e.entry_type, note: e.note,
})))

const lineSlot = (l: Line) => `${l.work_date}|${l.client}|${l.type}`

export function TimesheetPage() {
  const [params] = useSearchParams()
  // Opens on ?week= when linked from Notifications, otherwise on this week.
  const [day, setDay] = useState(() => weekFromLink(params.get('week')) ?? toIsoDay(new Date()))
  const [today] = useState(() => toIsoDay(new Date()))
  // The week and the person's assignments; `loaded` marks each fetch, so the editable rows are
  // rebuilt from a fresh load but not when an action's response replaces the week.
  const weekLoad = useLoad(async () => {
    const [w, mine] = await Promise.all([api.myTimesheet(day), api.myAssignments()])
    return { week: w, assignments: mine, loaded: {} }
  }, [day], 'Could not load the timesheet')
  const week = weekLoad.data?.week ?? null
  const assignments = weekLoad.data?.assignments ?? []
  const loadError = weekLoad.error
  const loadWeek = weekLoad.reload
  const setWeek = (w: TimesheetWeek) => weekLoad.setData((x) => x && { ...x, week: w })
  const [lines, setLines] = useState<Line[]>([])
  const [linesFrom_, setLinesFrom] = useState<object | null>(null)
  if (weekLoad.data && weekLoad.data.loaded !== linesFrom_) {
    setLinesFrom(weekLoad.data.loaded)
    setLines(linesFrom(weekLoad.data.week, weekLoad.data.assignments))
  }
  // History is secondary: the week grid still works without it.
  const historyLoad = useLoad(() => api.myTimesheetHistory().catch(() => [] as TimesheetHistoryRow[]), [])
  const history = historyLoad.data ?? []
  const loadHistory = historyLoad.reload
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [viewing, setViewing] = useState<TimesheetSubmission | null>(null)
  const [submitOpen, setSubmitOpen] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  if (loadError) return <Alert severity="error" action={<Button onClick={loadWeek}>Retry</Button>}>{loadError}</Alert>
  if (!week) return <Skeleton variant="rounded" height={420} />

  const dayOf = new Map(week.days.map((d) => [d.work_date, d]))
  const editableDay = (workDate: string) => !dayOf.get(workDate)?.locked
  const editableLines = lines.filter((l) => editableDay(l.work_date))
  const entered = editableLines.filter(isEntered)
  const slots = entered.map(lineSlot)
  const duplicate = (l: Line) => isEntered(l) && slots.filter((x) => x === lineSlot(l)).length > 1
  const lineError = (l: Line) => editableDay(l.work_date) && isEntered(l) && (
    hoursInputToMinutes(l.hours) === null || l.client === '' || duplicate(l))
  const invalid = editableLines.some(lineError)
  const sortKey = (e: TimeEntryIn) =>
    `${e.work_date}|${e.assignment_id ?? 0}|${e.internal}|${e.entry_type}|${e.minutes}|${e.note}`
  const sameEntries = (a: TimeEntryIn[], b: TimeEntryIn[]) =>
    JSON.stringify(a.map(sortKey).sort()) === JSON.stringify(b.map(sortKey).sort())
  const dirty = !sameEntries(entered.map(toEntry), savedEntries(week))
  const typedMinutes = (d: TimesheetDay) => d.locked
    ? d.minutes
    : lines.filter((l) => l.work_date === d.work_date).reduce((sum, l) => sum + (hoursInputToMinutes(l.hours) ?? 0), 0)
  const enteredTotal = week.days.reduce((sum, d) => sum + typedMinutes(d), 0)
  const submissionStatus = new Map(week.submissions.map((s) => [s.id, s.status]))
  const latest = week.submissions.at(-1)
  // Pay is frozen at submission, so the server requires admin-approved rates before submitting.
  const ratesMissing = week.rates.hourly_rate_cents === null || week.rates.overtime_rate_cents === null

  // Future days may be logged but not submitted (the server enforces it; this mirrors it in the UI).
  const isFuture = (workDate: string) => workDate > today
  // Submittable hours as typed — days up to today (saved automatically when the user clicks Submit).
  const submittable = (d: TimesheetDay) => !d.locked && !isFuture(d.work_date)
    && lines.some((l) => l.work_date === d.work_date && isEntered(l))
  const pendingTyped = week.days.reduce((sum, d) => sum + (submittable(d) ? typedMinutes(d) : 0), 0)
  const canSubmit = week.days.some(submittable)
  // 0-hour days need no pay rate; the server only asks for one when there are hours to pay.
  const needsRates = week.rates.hourly_rate_cents === null && pendingTyped > 0
  const unsubmittedDays = week.days.filter((d) => !d.locked && d.logged)
  const pendingDays = unsubmittedDays.filter((d) => !isFuture(d.work_date))
  const heldBackDays = unsubmittedDays.filter((d) => isFuture(d.work_date))
  const pendingTotal = pendingDays.reduce((sum, d) => sum + d.minutes, 0)

  const setLine = (key: number, patch: Partial<Line>) => {
    setNotice('')
    setLines((prev) => prev.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  }

  const addLine = (workDate: string) => {
    setNotice('')
    setLines((prev) => {
      const at = prev.findLastIndex((l) => l.work_date === workDate) + 1
      return [...prev.slice(0, at), blankLine(assignments, workDate), ...prev.slice(at)]
    })
  }

  /** Remove a line; a day's last line is cleared instead, so every day keeps one. */
  const removeLine = (line: Line) => {
    setNotice('')
    setLines((prev) => (prev.filter((l) => l.work_date === line.work_date).length > 1
      ? prev.filter((l) => l.key !== line.key)
      : prev.map((l) => (l.key === line.key ? blankLine(assignments, line.work_date) : l))))
  }

  /** The client choices on a line: Internal, the assignments active that day, and the line's
   *  current client even when it is no longer active (e.g. set by an admin). */
  const clientOptions = (line: Line): { value: string, label: string }[] => {
    const active = assignments.filter((a) => activeOn(a, line.work_date))
    const options = active.map((a) => ({ value: String(a.id), label: a.client_name }))
    if (line.client !== '' && line.client !== INTERNAL && !options.some((o) => o.value === line.client)) {
      const saved = dayOf.get(line.work_date)?.entries.find((e) => String(e.assignment_id) === line.client)
      const known = assignments.find((a) => String(a.id) === line.client)
      options.push({ value: line.client, label: known?.client_name ?? saved?.client_name ?? 'Assignment' })
    }
    return [...options, { value: INTERNAL, label: 'Internal' }]
  }

  function goTo(newDay: string) {
    if (dirty && !window.confirm('Discard unsaved hours for this week?')) return
    setNotice('')
    setError('')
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
      if (!keepRows) setLines(linesFrom(w, assignments))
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
    // Blank lines are left out (cleared); a line typed as 0 is kept, so its day counts as logged.
    return act(() => api.saveTimesheet({ week_start: week.week_start, entries: entered.map(toEntry) }), 'Timesheet saved.')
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
                  <TableCell sx={{ minWidth: 150 }}>Client</TableCell>
                  <TableCell sx={{ width: 130 }}>Type</TableCell>
                  <TableCell sx={{ width: 100 }}>Hours</TableCell>
                  <TableCell>Note</TableCell>
                  <TableCell sx={{ width: 40 }} />
                  <TableCell align="right" sx={{ width: 90 }}>Regular</TableCell>
                  <TableCell align="right" sx={{ width: 90 }}>OT</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {week.days.map((d) => {
                  const status = d.submission_id !== null ? submissionStatus.get(d.submission_id) : undefined
                  const dayLines = lines.filter((l) => l.work_date === d.work_date)
                  const open = !d.locked
                  const label = formatDay(d.work_date, { weekday: 'short', month: 'short', day: 'numeric' })
                  return (
                    <Fragment key={d.work_date}>
                      {dayLines.map((l, n) => (
                        <TableRow key={l.key} selected={d.work_date === today}
                          sx={n < dayLines.length - 1 || open ? { '& > td': { borderBottom: 0 } } : undefined}>
                          <TableCell sx={{ whiteSpace: 'nowrap' }}>
                            {n === 0 && <>{label}{status && <><br /><TimesheetStatusChip status={status} /></>}</>}
                          </TableCell>
                          <TableCell sx={{ px: 0.5 }}>
                            <TextField
                              select
                              size="small"
                              fullWidth
                              value={l.client}
                              disabled={!open}
                              error={open && isEntered(l) && (l.client === '' || duplicate(l))}
                              helperText={open && duplicate(l) ? 'Same client and type twice' : undefined}
                              slotProps={{ htmlInput: { 'aria-label': `Client on ${d.work_date}, line ${n + 1}` } }}
                              onChange={(e) => setLine(l.key, { client: e.target.value })}
                            >
                              {clientOptions(l).map((o) => <MenuItem key={o.value} value={o.value}>{o.label}</MenuItem>)}
                            </TextField>
                          </TableCell>
                          <TableCell sx={{ px: 0.5 }}>
                            <TextField
                              select
                              size="small"
                              fullWidth
                              value={l.type}
                              disabled={!open}
                              slotProps={{ htmlInput: { 'aria-label': `Type on ${d.work_date}, line ${n + 1}` } }}
                              onChange={(e) => setLine(l.key, { type: e.target.value as EntryType })}
                            >
                              {(Object.keys(ENTRY_TYPE_LABEL) as EntryType[]).map((t) => (
                                <MenuItem key={t} value={t}>{ENTRY_TYPE_LABEL[t]}</MenuItem>
                              ))}
                            </TextField>
                          </TableCell>
                          <TableCell sx={{ px: 0.5 }}>
                            <TextField
                              size="small"
                              value={l.hours}
                              placeholder="0"
                              disabled={!open}
                              error={open && isEntered(l) && hoursInputToMinutes(l.hours) === null}
                              slotProps={{ htmlInput: { inputMode: 'decimal', 'aria-label': `Hours on ${d.work_date}, line ${n + 1}` } }}
                              onChange={(e) => setLine(l.key, { hours: e.target.value })}
                            />
                          </TableCell>
                          <TableCell sx={{ px: 0.5 }}>
                            <TextField
                              size="small"
                              fullWidth
                              value={l.note}
                              placeholder={open ? 'Optional' : ''}
                              disabled={!open}
                              slotProps={{ htmlInput: { maxLength: 500, 'aria-label': `Note for ${d.work_date}, line ${n + 1}` } }}
                              onChange={(e) => setLine(l.key, { note: e.target.value })}
                            />
                          </TableCell>
                          <TableCell sx={{ px: 0 }}>
                            {open && (dayLines.length > 1 || isEntered(l)) && (
                              <IconButton size="small" aria-label={`Remove line ${n + 1} on ${d.work_date}`} onClick={() => removeLine(l)}>
                                <CloseIcon fontSize="small" />
                              </IconButton>
                            )}
                          </TableCell>
                          <TableCell align="right" sx={{ color: splitColor }}>
                            {n === 0 && (d.regular_minutes ? formatMinutes(d.regular_minutes) : '—')}
                          </TableCell>
                          <TableCell align="right" sx={{ color: splitColor ?? (d.overtime_minutes ? 'warning.dark' : undefined) }}>
                            {n === 0 && (d.overtime_minutes ? formatMinutes(d.overtime_minutes) : '—')}
                          </TableCell>
                        </TableRow>
                      ))}
                      {open && (
                        <TableRow selected={d.work_date === today}>
                          <TableCell />
                          <TableCell colSpan={7} sx={{ px: 0.5, pt: 0 }}>
                            <Button size="small" startIcon={<AddIcon />} onClick={() => addLine(d.work_date)}
                              aria-label={`Add a line on ${d.work_date}`}>
                              Add a line
                            </Button>
                          </TableCell>
                        </TableRow>
                      )}
                    </Fragment>
                  )
                })}
              </TableBody>
              <TableFooter>
                <TableRow>
                  <TableCell>Total</TableCell>
                  <TableCell />
                  <TableCell />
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
              Enter hours as 8, 8.5 or 8:30, one line per client and type (<strong>Add a line</strong> to split a
              day). <strong>Save week</strong> keeps a draft;{' '}
              <strong>Submit for approval</strong> sends days up to today to the admin and locks them; future days wait.
            </Typography>
            <Stack direction="row" spacing={1} sx={{ flexShrink: 0 }}>
              <Button disabled={!dirty || busy} onClick={() => { setLines(linesFrom(week, assignments)); setError('') }}>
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
  const { data: status, setData: setStatus, error, setError } = useLoad(api.myRates, [], 'Could not load pay rates')
  const [hourly, setHourly] = useState('')
  const [overtime, setOvertime] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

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
