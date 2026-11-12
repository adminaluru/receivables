// Admin › Reminders (Phase 3 Step 11): when this company's reminder emails go out, in its own time
// zone. The owner and admins set the days and hour of the employees' timesheet reminder and of the
// admins' "waiting for approval" summary. The time zone is shown read-only: only the owner changes it,
// on the Company page, because it also drives invoice dates, due dates and deadlines. Audited.
// Client emails (P6-18): the hour the app's own client emails go out, in each client's time zone,
// and whether weekends are skipped.
import { useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Chip, FormControlLabel, LinearProgress, MenuItem, Stack, Switch, TextField, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { DayCode, ReminderTimesIn, ReminderTimesOut } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { PageHeader } from '../components/PageHeader'

const DAYS: [DayCode, string][] = [
  ['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri'], ['sat', 'Sat'], ['sun', 'Sun'],
]
const HOURS = Array.from({ length: 24 }, (_, h) => h)

function hourLabel(h: number) {
  return `${h % 12 === 0 ? 12 : h % 12}:00 ${h < 12 ? 'AM' : 'PM'}`
}

function form(t: ReminderTimesOut): ReminderTimesIn {
  return {
    timesheet_reminder_days: t.timesheet_reminder_days, timesheet_reminder_hour: t.timesheet_reminder_hour,
    admin_digest_days: t.admin_digest_days, admin_digest_hour: t.admin_digest_hour,
    client_send_hour: t.client_send_hour, client_weekdays_only: t.client_weekdays_only,
  }
}

function Schedule({ title, help, days, hour, onDays, onHour, disabled }: {
  title: string, help: string, days: DayCode[], hour: number, disabled: boolean,
  onDays: (d: DayCode[]) => void, onHour: (h: number) => void,
}) {
  const toggle = (d: DayCode) => onDays(days.includes(d) ? days.filter((x) => x !== d) : [...days, d])
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">{title}</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{help}</Typography>
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap', mb: 2 }}>
          {DAYS.map(([d, label]) => (
            <Chip key={d} label={label} disabled={disabled} onClick={() => toggle(d)}
              color={days.includes(d) ? 'primary' : 'default'} variant={days.includes(d) ? 'filled' : 'outlined'}
              aria-pressed={days.includes(d)} />
          ))}
        </Stack>
        <TextField select size="small" label="From" value={hour} disabled={disabled || days.length === 0}
          onChange={(e) => onHour(Number(e.target.value))} sx={{ minWidth: 160 }}>
          {HOURS.map((h) => <MenuItem key={h} value={h}>{hourLabel(h)}</MenuItem>)}
        </TextField>
        {days.length === 0 && (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>No days picked: this email is not sent.</Typography>
        )}
      </CardContent>
    </Card>
  )
}

export function AdminRemindersPage() {
  const { user } = useAuth()
  const [saved, setSaved] = useState<ReminderTimesOut | null>(null)
  const [draft, setDraft] = useState<ReminderTimesIn | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.reminderTimes()
      .then((t) => { setSaved(t); setDraft(form(t)) })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load the reminder times'))
  }, [])

  async function save() {
    if (!draft) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const t = await api.setReminderTimes(draft)
      setSaved(t)
      setDraft(form(t))
      setNotice('Saved. The change is recorded in the audit log.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the reminder times')
    } finally {
      setBusy(false)
    }
  }

  const changed = saved !== null && draft !== null && JSON.stringify(form(saved)) !== JSON.stringify({
    ...draft,
    timesheet_reminder_days: DAYS.map(([d]) => d).filter((d) => draft.timesheet_reminder_days.includes(d)),
    admin_digest_days: DAYS.map(([d]) => d).filter((d) => draft.admin_digest_days.includes(d)),
  })
  return (
    <Stack spacing={2}>
      <PageHeader title="Reminders" subtitle="When this company's reminder emails go out." />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
      {!saved || !draft ? (!error && <LinearProgress />) : (
        <>
          <Alert severity="info">
            Times are in the company's time zone ({saved.time_zone}). Only the owner can change it
            {user?.role === 'owner'
              ? <>, on the <RouterLink to="/admin/company">Company</RouterLink> page.</>
              : ', because it also sets invoice dates, due dates and deadlines.'}
          </Alert>
          <Schedule title="Timesheet reminder"
            help="Every active employee gets one email on each of these days, from this hour, listing what is still open."
            days={draft.timesheet_reminder_days} hour={draft.timesheet_reminder_hour} disabled={busy}
            onDays={(d) => setDraft({ ...draft, timesheet_reminder_days: d })}
            onHour={(h) => setDraft({ ...draft, timesheet_reminder_hour: h })} />
          <Schedule title="Admin summary"
            help="Admins get one summary of everything still waiting for approval on each of these days, from this hour. Who gets which part follows the owner's Notifications settings; nothing is sent when nothing is waiting."
            days={draft.admin_digest_days} hour={draft.admin_digest_hour} disabled={busy}
            onDays={(d) => setDraft({ ...draft, admin_digest_days: d })}
            onHour={(h) => setDraft({ ...draft, admin_digest_hour: h })} />
          <Card>
            <CardContent>
              <Typography variant="h6">Client emails</Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
                Approval reminders and accepted agent emails go out once a day at this hour, in each client's own time
                zone (the company's when the client has none). Each contact gets one email with everything for them.
                Emails a person sends go out at once.
              </Typography>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'center' } }}>
                <TextField select size="small" label="Send at" value={draft.client_send_hour ?? 9} disabled={busy}
                  onChange={(e) => setDraft({ ...draft, client_send_hour: Number(e.target.value) })} sx={{ minWidth: 160 }}>
                  {HOURS.map((h) => <MenuItem key={h} value={h}>{hourLabel(h)}</MenuItem>)}
                </TextField>
                <FormControlLabel label="Weekdays only (Saturday and Sunday wait until Monday)" disabled={busy}
                  control={<Switch checked={draft.client_weekdays_only ?? false}
                    onChange={(e) => setDraft({ ...draft, client_weekdays_only: e.target.checked })} />} />
              </Stack>
            </CardContent>
          </Card>
          <Stack direction="row" spacing={1.5}>
            <Button variant="contained" disabled={busy || !changed} onClick={() => void save()}>Save</Button>
            <Button disabled={busy || !changed} onClick={() => setDraft(form(saved))}>Undo changes</Button>
          </Stack>
        </>
      )}
    </Stack>
  )
}
