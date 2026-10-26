// An employee's profile, read-only: who they are, their role and responsibilities, the client they
// work for, and their contact details. Shown on the employee's own landing page and to admins.
import type { ReactNode } from 'react'
import { Avatar, Box, Card, CardContent, Chip, Link, Stack, Typography } from '@mui/material'
import BadgeOutlinedIcon from '@mui/icons-material/BadgeOutlined'
import BusinessOutlinedIcon from '@mui/icons-material/BusinessOutlined'
import ContactPhoneOutlinedIcon from '@mui/icons-material/ContactPhoneOutlined'
import TaskAltIcon from '@mui/icons-material/TaskAlt'
import type { EmployeeProfileOut } from '../api/types'
import { formatDay } from '../utils/format'

const LONG_DATE: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric', year: 'numeric' }
const dateOrBlank = (iso: string | null) => (iso ? formatDay(iso, LONG_DATE) : '')

const initials = (name: string) =>
  name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join('')

/** "Build APIs\nReview code" → ["Build APIs", "Review code"] (blank lines and bullets dropped). */
const responsibilityList = (text: string) =>
  text.split('\n').map((l) => l.replace(/^\s*[-*•]\s*/, '').trim()).filter(Boolean)

function Field({ label, value, wide }: { label: string; value: ReactNode; wide?: boolean }) {
  const empty = value === '' || value === null || value === undefined
  return (
    <Box sx={{ gridColumn: wide ? '1 / -1' : undefined, minWidth: 0 }}>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography component="div" sx={{ whiteSpace: 'pre-line', overflowWrap: 'anywhere', color: empty ? 'text.disabled' : 'text.primary' }}>
        {empty ? 'Not set' : value}
      </Typography>
    </Box>
  )
}

function Section({ icon, title, action, children }: { icon: ReactNode; title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <Card>
      <CardContent>
        <Stack direction="row" spacing={1.25} sx={{ alignItems: 'center', mb: 2 }}>
          <Box sx={{ display: 'flex', color: 'primary.main' }}>{icon}</Box>
          <Typography variant="subtitle1" sx={{ flex: 1 }}>{title}</Typography>
          {action}
        </Stack>
        {children}
      </CardContent>
    </Card>
  )
}

const GRID = { display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' } } as const

interface Props {
  profile: EmployeeProfileOut
  /** Shown next to the Contact details title, e.g. an Edit button for the employee. */
  contactAction?: ReactNode
  /** Shown below the Role and Client cards, e.g. who maintains them. */
  note?: ReactNode
  /** Leave out the role and client cards (the admin edits them in a form instead). */
  contactOnly?: boolean
}

export function ProfileView({ profile: p, contactAction, note, contactOnly = false }: Props) {
  const name = p.full_name || p.email
  const duties = responsibilityList(p.responsibilities)
  const assignment = p.assignment_start
    ? `${dateOrBlank(p.assignment_start)} – ${p.assignment_end ? dateOrBlank(p.assignment_end) : 'Present'}`
    : ''

  const contact = (
    <Section icon={<ContactPhoneOutlinedIcon />} title="Contact details" action={contactAction}>
      <Box sx={GRID}>
        <Field label="Email" value={p.email} />
        <Field label="Phone" value={p.phone} />
        <Field label="Address" value={p.address} wide />
        <Field label="Emergency contact" value={p.emergency_contact_name} />
        <Field label="Emergency contact phone" value={p.emergency_contact_phone} />
      </Box>
    </Section>
  )
  if (contactOnly) return contact

  return (
    <Stack spacing={2}>
      <Card sx={{ bgcolor: 'brand.ink', color: 'common.white', border: 0,
        backgroundImage: (t) => `radial-gradient(circle at 90% 120%, ${t.palette.brand.panel} 0%, ${t.palette.brand.ink} 60%)` }}>
        <CardContent sx={{ p: { xs: 2.5, sm: 3 } }}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2.5} sx={{ alignItems: { sm: 'center' } }}>
            <Avatar sx={{ width: 64, height: 64, fontSize: '1.4rem', fontWeight: 700, bgcolor: 'brand.accent', color: 'brand.ink' }}>
              {initials(name)}
            </Avatar>
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography variant="h5" sx={{ color: 'common.white' }}>{name}</Typography>
              <Typography sx={{ color: 'brand.mutedOnDark' }}>
                {[p.job_title, p.client_name && `at ${p.client_name}`].filter(Boolean).join(' ') || p.email}
              </Typography>
            </Box>
            <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', gap: 1 }}>
              {[p.employee_code && `ID ${p.employee_code}`, p.department, p.employment_type].filter(Boolean).map((t) => (
                <Chip key={t as string} label={t} size="small" sx={{ bgcolor: 'brand.panel', color: 'common.white' }} />
              ))}
            </Stack>
          </Stack>
        </CardContent>
      </Card>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, alignItems: 'start' }}>
        <Section icon={<BadgeOutlinedIcon />} title="Role and responsibilities">
          <Box sx={GRID}>
            <Field label="Job title" value={p.job_title} />
            <Field label="Department" value={p.department} />
            <Field label="Employment type" value={p.employment_type} />
            <Field label="Start date" value={dateOrBlank(p.start_date)} />
            <Field label="Work location" value={p.work_location} />
            <Field label="Reports to" value={p.reports_to} />
          </Box>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 2.5, mb: 1 }}>Responsibilities</Typography>
          {duties.length === 0 ? <Typography color="text.disabled">Not set</Typography> : (
            <Stack spacing={1}>
              {duties.map((d, i) => (
                <Stack key={i} direction="row" spacing={1.25} sx={{ alignItems: 'flex-start' }}>
                  <TaskAltIcon fontSize="small" sx={{ color: 'success.main', mt: '2px' }} />
                  <Typography>{d}</Typography>
                </Stack>
              ))}
            </Stack>
          )}
        </Section>

        <Section icon={<BusinessOutlinedIcon />} title="Client assignment">
          <Box sx={GRID}>
            <Field label="Client" value={p.client_name} />
            <Field label="Project" value={p.client_project} />
            <Field label="Client location" value={p.client_address} wide />
            <Field label="Client manager" value={p.client_manager_name} />
            <Field label="Manager phone" value={p.client_manager_phone} />
            <Field label="Manager email" wide
              value={p.client_manager_email && <Link href={`mailto:${p.client_manager_email}`}>{p.client_manager_email}</Link>} />
            <Field label="Assignment period" value={assignment} wide />
          </Box>
        </Section>
      </Box>
      {note}

      {contact}
    </Stack>
  )
}
