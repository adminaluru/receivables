// Admin form for an employee's role, responsibilities and client placement. Saving is audited on
// the server; the employee's own contact details are shown read-only next to it.
import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, LinearProgress, MenuItem, Stack, TextField, Typography } from '@mui/material'
import { api } from '../api/client'
import type { EmployeeProfileOut, ProfileAssignmentIn } from '../api/types'
import { ProfileView } from './ProfileView'
import { dateOrderError, emailError, fieldErrors, hasErrors, nameError, phoneError } from '../utils/validation'

const EMPLOYMENT_TYPES = ['Full-time', 'Part-time', 'Contract', 'Intern']

const FIELDS: (keyof ProfileAssignmentIn)[] = [
  'employee_code', 'job_title', 'department', 'employment_type', 'start_date', 'work_location', 'reports_to',
  'responsibilities', 'client_name', 'client_project', 'client_address', 'client_manager_name', 'client_manager_email',
  'client_manager_phone', 'assignment_start', 'assignment_end',
]
const DATE_FIELDS = new Set<keyof ProfileAssignmentIn>(['start_date', 'assignment_start', 'assignment_end'])
// Read-only once the company converted profile client details (Phase 3 Step 3): shown from the
// assignment and sent blank, which the server reads as "unchanged".
const CLIENT_FIELDS = new Set<keyof ProfileAssignmentIn>([
  'client_name', 'client_project', 'client_address', 'client_manager_name', 'client_manager_email',
  'client_manager_phone', 'assignment_start', 'assignment_end',
])

/** Form state keeps dates as '' for "not set"; the API wants null. */
type FormValues = Record<keyof ProfileAssignmentIn, string>

const toForm = (p: EmployeeProfileOut): FormValues =>
  Object.fromEntries(FIELDS.map((f) => [f, p[f] ?? ''])) as FormValues

const toBody = (v: FormValues, clientReadOnly: boolean): ProfileAssignmentIn =>
  Object.fromEntries(FIELDS.map((f) => {
    const value = clientReadOnly && CLIENT_FIELDS.has(f) ? '' : v[f]
    return [f, DATE_FIELDS.has(f) ? value || null : value]
  })) as unknown as ProfileAssignmentIn

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <Typography variant="subtitle1" sx={{ mb: 1.5 }}>{title}</Typography>
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: '1fr 1fr 1fr' } }}>{children}</Box>
    </div>
  )
}

export function ProfileAssignmentForm({ userId }: { userId: number }) {
  const [profile, setProfile] = useState<EmployeeProfileOut | null>(null)
  const [values, setValues] = useState<FormValues | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [showErrors, setShowErrors] = useState(false)

  useEffect(() => {
    api.userProfile(userId)
      .then((p) => { setProfile(p); setValues(toForm(p)) })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load the profile'))
  }, [userId])

  if (!values || !profile) return error ? <Alert severity="error">{error}</Alert> : <LinearProgress />

  const readOnly = profile.client_from_assignment
  const errors: Partial<Record<keyof ProfileAssignmentIn, string>> = readOnly ? {} : {
    client_manager_name: nameError(values.client_manager_name),
    client_manager_email: emailError(values.client_manager_email),
    client_manager_phone: phoneError(values.client_manager_phone),
    assignment_end: dateOrderError(values.assignment_start, values.assignment_end),
  }
  const bind = (field: keyof ProfileAssignmentIn) => ({
    value: values[field],
    disabled: readOnly && CLIENT_FIELDS.has(field),
    onChange: (e: { target: { value: string } }) => { setSaved(false); setValues((v) => v && { ...v, [field]: e.target.value }) },
    ...fieldErrors(errors, showErrors)(field),
  })
  const dateProps = { type: 'date', slotProps: { inputLabel: { shrink: true } } } as const
  const dirty = FIELDS.some((f) => values[f] !== (profile[f] ?? ''))

  async function save(e: FormEvent) {
    e.preventDefault()
    if (!values) return
    if (hasErrors(errors)) {
      setShowErrors(true)
      setError('Please correct the highlighted fields.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const p = await api.updateUserProfile(userId, toBody(values, readOnly))
      setProfile(p)
      setValues(toForm(p))
      setSaved(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the profile')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Stack spacing={2}>
      <Card>
        <CardContent sx={{ p: { xs: 2.5, sm: 3 } }}>
          <Stack component="form" noValidate spacing={3} onSubmit={save}>
            {error && <Alert severity="error">{error}</Alert>}
            {saved && <Alert severity="success">Saved. The employee sees these details on their profile page.</Alert>}

            <Group title="Role">
              <TextField label="Job title" {...bind('job_title')} />
              <TextField label="Department" {...bind('department')} />
              <TextField select label="Employment type" {...bind('employment_type')}>
                <MenuItem value=""><em>Not set</em></MenuItem>
                {[...new Set([...EMPLOYMENT_TYPES, ...(values.employment_type ? [values.employment_type] : [])])].map((t) => (
                  <MenuItem key={t} value={t}>{t}</MenuItem>
                ))}
              </TextField>
              <TextField label="Employee ID" required={profile?.role === 'user'} {...bind('employee_code')} />
              <TextField label="Start date" {...dateProps} {...bind('start_date')} />
              <TextField label="Work location" {...bind('work_location')} />
              <TextField label="Reports to" {...bind('reports_to')} />
            </Group>

            <TextField label="Responsibilities" multiline minRows={4} helperText="One responsibility per line."
              {...bind('responsibilities')} />

            {readOnly && (
              <Alert severity="info">
                Client details come from the employee’s assignment and the client’s contacts. Change them on the
                Assignments and POs page (under Billing).
              </Alert>
            )}
            <Group title="Client assignment">
              <TextField label="Client" {...bind('client_name')} />
              <TextField label="Project" {...bind('client_project')} />
              <TextField label="Client location" {...bind('client_address')} />
              <TextField label="Client manager" {...bind('client_manager_name')} />
              <TextField label="Manager email" type="email" {...bind('client_manager_email')} />
              <TextField label="Manager phone" type="tel" {...bind('client_manager_phone')} />
              <TextField label="Assignment start" {...dateProps} {...bind('assignment_start')} />
              <TextField label="Assignment end" {...dateProps} helperText="Leave empty while the assignment is ongoing."
                {...bind('assignment_end')} />
            </Group>

            <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
              <Button type="submit" variant="contained" disabled={busy || !dirty}>{busy ? 'Saving…' : 'Save profile'}</Button>
              {dirty && <Button onClick={() => { setValues(toForm(profile)); setSaved(false) }}>Discard changes</Button>}
            </Stack>
          </Stack>
        </CardContent>
      </Card>

      <ProfileView profile={profile} contactOnly />
      <Typography variant="caption" color="text.secondary">Contact details are kept up to date by the employee.</Typography>
    </Stack>
  )
}
