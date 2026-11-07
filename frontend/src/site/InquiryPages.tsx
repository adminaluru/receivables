// The public site's two forms: Contact Us and Free Business Assessment (same fields as the
// original pages). Submissions are saved on the server, emailed to the team and listed for admins.
// Off in the demo.
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, Link, MenuItem, Stack, TextField, Typography } from '@mui/material'
import CheckCircleOutlinedIcon from '@mui/icons-material/CheckCircleOutlined'
import { api } from '../api/client'
import { useMeta } from '../api/useMeta'
import type { InquiryIn, InquiryKind } from '../api/types'
import { BLUE, NAVY } from './nav'
import { pageFor } from './pages'
import { SiteFrame } from './SitePage'
import { emailError, fieldErrors, hasErrors, nameError, phoneError, requiredError } from '../utils/validation'

const EMPTY: Omit<InquiryIn, 'kind'> = {
  topic: '', name: '', email: '', phone: '', subject: '', company: '', job_title: '', industry: '',
  best_day: '', best_time: '', message: '', website: '',
}

type Field = keyof typeof EMPTY
type Values = typeof EMPTY
type Errors = Partial<Record<Field, string>>

function useInquiry(kind: InquiryKind, initialTopic: string, validate: (v: Values) => Errors) {
  const [values, setValues] = useState({ ...EMPTY, topic: initialTopic })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)
  // Field errors appear after the first submit attempt, then update as the person types.
  const [showErrors, setShowErrors] = useState(false)
  const errors = validate(values)

  const bind = (field: Field) => ({
    name: field,
    value: values[field],
    onChange: (e: { target: { value: string } }) => setValues((v) => ({ ...v, [field]: e.target.value })),
    ...fieldErrors(errors, showErrors)(field),
  })

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (hasErrors(errors)) {
      setShowErrors(true)
      setError('Please correct the highlighted fields.')
      return
    }
    setBusy(true)
    setError('')
    try {
      await api.submitInquiry({ kind, ...values })
      setSent(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send your message. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  const reset = () => { setValues({ ...EMPTY, topic: initialTopic }); setSent(false); setShowErrors(false); setError('') }
  return { bind, submit, busy, error, sent, reset }
}

/** Off-screen field people never fill; bots that do are dropped by the server. */
function Honeypot({ bind }: { bind: ReturnType<typeof useInquiry>['bind'] }) {
  return (
    <Box aria-hidden sx={{ position: 'absolute', left: -10000, width: 1, height: 1, overflow: 'hidden' }}>
      <label>Website <input type="text" tabIndex={-1} autoComplete="off" name="website" value={bind('website').value}
        onChange={bind('website').onChange} /></label>
    </Box>
  )
}

function ThankYou({ onAgain, children }: { onAgain: () => void; children: ReactNode }) {
  return (
    <Stack spacing={2} sx={{ alignItems: 'flex-start', py: 2 }}>
      <CheckCircleOutlinedIcon sx={{ fontSize: 48, color: 'success.main' }} />
      <Typography variant="h5" sx={{ color: NAVY }}>Thank you!</Typography>
      <Typography color="text.secondary">{children}</Typography>
      <Button variant="outlined" onClick={onAgain}>Send another message</Button>
    </Stack>
  )
}

const SUBMIT_SX = { bgcolor: NAVY, alignSelf: 'flex-start', px: 4, '&:hover': { bgcolor: BLUE } }

// ---------------------------------------------------------------- Contact Us
const SEND_TO = ['General', 'Sales', 'Support', 'Employment']

const EMAILS = [
  { label: 'General', email: 'info@kalventech.com' },
  { label: 'Sales', email: 'sales@kalventech.com' },
  { label: 'Support', email: 'support@kalventech.com' },
  { label: 'Employment', email: 'resume@kalventech.com' },
]

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Stack direction="row" spacing={1.5}>
      <Typography sx={{ width: 96, flexShrink: 0, fontWeight: 600, color: 'text.primary' }}>{label}</Typography>
      <Typography component="div" color="text.secondary">{children}</Typography>
    </Stack>
  )
}

const validateContact = (v: Values): Errors => ({
  name: nameError(v.name, true),
  email: emailError(v.email, true),
  phone: phoneError(v.phone),
  subject: requiredError(v.subject, 'Subject'),
})

export function ContactPage() {
  const page = pageFor('/contact')!
  const form = useInquiry('contact', 'General', validateContact)
  const demo = useMeta()?.demo ?? false

  return (
    <SiteFrame page={page}>
      <Box sx={{ display: 'grid', gap: 3, gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 1.25fr) minmax(0, 1fr)' } }}>
        <Card>
          <CardContent sx={{ p: { xs: 2.5, sm: 3 } }}>
            {form.sent ? (
              <ThankYou onAgain={form.reset}>Your message has been sent. Our team will get back to you shortly.</ThankYou>
            ) : demo ? (
              <Alert severity="info">The website's forms are off in the demo, so no message can be sent from here.</Alert>
            ) : (
              <Stack component="form" noValidate spacing={2} onSubmit={form.submit} sx={{ position: 'relative' }}>
                {form.error && <Alert severity="error">{form.error}</Alert>}
                <TextField select label="Send to" {...form.bind('topic')}>
                  {SEND_TO.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
                </TextField>
                <TextField label="Name" required autoComplete="name" {...form.bind('name')} />
                <TextField label="E-mail" type="email" required autoComplete="email" {...form.bind('email')} />
                <TextField label="Phone" type="tel" autoComplete="tel" placeholder="(847) 555-0123" {...form.bind('phone')} />
                <TextField label="Subject" required {...form.bind('subject')} />
                <TextField label="Comments" multiline minRows={4} {...form.bind('message')} />
                <Honeypot bind={form.bind} />
                <Button type="submit" variant="contained" size="large" disabled={form.busy} sx={SUBMIT_SX}>
                  {form.busy ? 'Sending…' : 'Submit'}
                </Button>
                <Typography variant="caption" color="text.secondary">
                  Note: By providing a telephone number and submitting this form you are consenting to be contacted by SMS
                  text message. Message &amp; data rates may apply. You can reply STOP to opt-out of further messaging.
                </Typography>
              </Stack>
            )}
          </CardContent>
        </Card>

        <Stack spacing={3}>
          <Card>
            <CardContent>
              <Typography variant="h6" sx={{ color: NAVY, mb: 1.5 }}>USA</Typography>
              <Typography sx={{ fontWeight: 600 }}>Corporate Office:</Typography>
              <Typography color="text.secondary" sx={{ mb: 2 }}>
                1701 E. Woodfield Rd, Suite 300<br />Schaumburg, IL 60173
              </Typography>
              <Stack spacing={0.75}>
                <Row label="Phone"><Link href="tel:+18473640455">(847) 364-0455</Link>/0486</Row>
                <Row label="Fax">(847) 364-3631</Row>
                <Row label="E-Mail"><Link href="mailto:kalven@kalventech.com">kalven@kalventech.com</Link></Row>
              </Stack>
            </CardContent>
          </Card>
          <Card>
            <CardContent>
              <Typography variant="h6" sx={{ color: NAVY, mb: 1.5 }}>E-Mail</Typography>
              <Stack spacing={0.75}>
                {EMAILS.map((e) => <Row key={e.email} label={e.label}><Link href={`mailto:${e.email}`}>{e.email}</Link></Row>)}
              </Stack>
            </CardContent>
          </Card>
        </Stack>
      </Box>
    </SiteFrame>
  )
}

// ---------------------------------------------------------------- Free Business Assessment
const CATEGORIES = [
  'Supply Chain requires restructuring (Re-engineering)',
  'Operations optimization (Process Improvement)',
  'Under utilization of resources (Resource Optimization)',
  'Marketing Plan using Probability Study (Marketing)',
  'Improve Promotion/Warranty/Guarantee methods',
  'Enhance Production, Materials, Inventory Planning',
  'Improve Transportation, Logistics Planning (Planning)',
  'Re-Strategizing business (Strategy Planning)',
]

const validateAssessment = (v: Values): Errors => ({
  topic: v.topic ? '' : 'Choose a category',
  email: emailError(v.email, true),
  company: requiredError(v.company, 'Company Name'),
  name: nameError(v.name, true),
  job_title: requiredError(v.job_title, 'Title'),
  industry: requiredError(v.industry, 'Industry'),
  phone: phoneError(v.phone),
})

export function AssessmentPage() {
  const page = pageFor('/free-business-assessment')!
  const form = useInquiry('assessment', '', validateAssessment)
  const demo = useMeta()?.demo ?? false

  return (
    <SiteFrame page={page}>
      <Card>
        <CardContent sx={{ p: { xs: 2.5, sm: 3.5 } }}>
          {form.sent ? (
            <ThankYou onAgain={form.reset}>
              Your request has been received. A Subject Matter Expert will contact you.
            </ThankYou>
          ) : demo ? (
            <Alert severity="info">The website's forms are off in the demo, so no message can be sent from here.</Alert>
          ) : (
            <Stack component="form" noValidate spacing={2} onSubmit={form.submit} sx={{ position: 'relative' }}>
              <Typography color="text.secondary">
                Please complete the below form and a Subject Matter Expert will contact you.
              </Typography>
              {form.error && <Alert severity="error">{form.error}</Alert>}
              <TextField select label="Category" required {...form.bind('topic')}>
                {CATEGORIES.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
              </TextField>
              <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' } }}>
                <TextField label="E-mail" type="email" required autoComplete="email" {...form.bind('email')} />
                <TextField label="Company Name" required autoComplete="organization" {...form.bind('company')} />
                <TextField label="Name" required autoComplete="name" {...form.bind('name')} />
                <TextField label="Title" required autoComplete="organization-title" {...form.bind('job_title')} />
                <TextField label="Industry" required {...form.bind('industry')} />
                <TextField label="Phone" type="tel" autoComplete="tel" placeholder="(847) 555-0123" {...form.bind('phone')} />
                <TextField label="Best Day to reach me" {...form.bind('best_day')} />
                <TextField label="Best time to reach me" {...form.bind('best_time')} />
              </Box>
              <TextField label="Comments" multiline minRows={4} {...form.bind('message')} />
              <Honeypot bind={form.bind} />
              <Typography variant="caption" color="text.secondary">
                * Required Fields. The information you provide is confidential.
              </Typography>
              <Button type="submit" variant="contained" size="large" disabled={form.busy} sx={SUBMIT_SX}>
                {form.busy ? 'Sending…' : 'Submit'}
              </Button>
            </Stack>
          )}
        </CardContent>
      </Card>
    </SiteFrame>
  )
}
