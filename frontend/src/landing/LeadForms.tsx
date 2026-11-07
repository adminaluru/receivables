// "Let's begin": the Book a demo form beside the Ask us anything form. Both post to /api/leads
// (platform-level leads, emailed to the product team) and link to the privacy notice. Off in the demo.
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, Link, Stack, TextField, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import { useMeta } from '../api/useMeta'
import type { LeadIn } from '../api/types'

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function PrivacyLine() {
  return (
    <Typography variant="body2" color="text.secondary">
      We use these details only to reply to you. See our{' '}
      <Link component={RouterLink} to="/privacy-notice">privacy notice</Link>.
    </Typography>
  )
}

/** Off-screen field people never fill; bots that do are dropped by the server. */
function Honeypot({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <Box aria-hidden sx={{ position: 'absolute', left: -10000, width: 1, height: 1, overflow: 'hidden' }}>
      <label>Website <input type="text" tabIndex={-1} autoComplete="off" name="website" value={value}
        onChange={(e) => onChange(e.target.value)} /></label>
    </Box>
  )
}

/** Shared submit state for one form: busy, the server's error, and whether it was sent. */
function useSend() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)
  async function send(body: LeadIn) {
    setBusy(true)
    setError('')
    try {
      await api.submitLead(body)
      setSent(true)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not send. Please try again.')
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, sent, send, again: () => setSent(false) }
}

function FormCard({ id, title, intro, onSubmit, children, state, thanks }: {
  id: string; title: string; intro: string; onSubmit: (e: FormEvent) => void; children: ReactNode
  state: ReturnType<typeof useSend>; thanks: string
}) {
  return (
    <Card component="section" aria-labelledby={id} sx={{ height: '100%', position: 'relative' }}>
      <CardContent>
        <Typography id={id} variant="h5" component="h3">{title}</Typography>
        <Typography color="text.secondary" sx={{ mt: 0.75, mb: 2.5 }}>{intro}</Typography>
        {state.sent ? (
          <Stack spacing={2} role="status">
            <Alert severity="success">{thanks}</Alert>
            <Box><Button variant="outlined" onClick={state.again}>Send another</Button></Box>
          </Stack>
        ) : (
          <Stack component="form" spacing={2} noValidate onSubmit={onSubmit}>
            {children}
            {state.error && <Alert severity="error" role="alert">{state.error}</Alert>}
            <PrivacyLine />
          </Stack>
        )}
      </CardContent>
    </Card>
  )
}

function DemoForm() {
  const [values, setValues] = useState({ name: '', email: '', company: '', consultants: '', website: '' })
  const [touched, setTouched] = useState(false)
  const state = useSend()
  const set = (k: keyof typeof values) => (e: { target: { value: string } }) => setValues((v) => ({ ...v, [k]: e.target.value }))
  const errors = {
    name: !values.name.trim() ? 'Enter your name' : '',
    email: !EMAIL.test(values.email.trim()) ? 'Enter a work email' : '',
    company: !values.company.trim() ? 'Enter your company' : '',
    consultants: values.consultants.trim() && !/^\d{1,6}$/.test(values.consultants.trim()) ? 'Enter a whole number' : '',
  }
  const show = (k: keyof typeof errors) => (touched && errors[k] ? errors[k] : '')

  function submit(e: FormEvent) {
    e.preventDefault()
    setTouched(true)
    if (Object.values(errors).some(Boolean)) return
    const consultants = values.consultants.trim()
    void state.send({
      kind: 'demo', name: values.name, email: values.email, company: values.company,
      consultants_placed: consultants ? Number(consultants) : null, question: '', website: values.website,
    })
  }

  return (
    <FormCard id="book-demo" title="Book a demo" intro="We'll walk you through the line with your own kind of contracts."
      onSubmit={submit} state={state} thanks="Thank you. We'll be in touch to find a time for your demo.">
      <TextField label="Name" required value={values.name} onChange={set('name')} autoComplete="name"
        error={!!show('name')} helperText={show('name')} slotProps={{ htmlInput: { maxLength: 200 } }} />
      <TextField label="Work email" type="email" required value={values.email} onChange={set('email')} autoComplete="email"
        error={!!show('email')} helperText={show('email')} slotProps={{ htmlInput: { maxLength: 255 } }} />
      <TextField label="Company" required value={values.company} onChange={set('company')} autoComplete="organization"
        error={!!show('company')} helperText={show('company')} slotProps={{ htmlInput: { maxLength: 200 } }} />
      <TextField label="Consultants placed" value={values.consultants} onChange={set('consultants')}
        error={!!show('consultants')} helperText={show('consultants') || 'Roughly how many consultants you have placed with clients.'}
        slotProps={{ htmlInput: { inputMode: 'numeric', maxLength: 6 } }} />
      <Honeypot value={values.website} onChange={(v) => setValues((s) => ({ ...s, website: v }))} />
      <Box><Button type="submit" variant="contained" size="large" disabled={state.busy}>
        {state.busy ? 'Sending…' : 'Book a demo'}
      </Button></Box>
    </FormCard>
  )
}

function QuestionForm() {
  const [values, setValues] = useState({ email: '', question: '', website: '' })
  const [touched, setTouched] = useState(false)
  const state = useSend()
  const errors = {
    email: !EMAIL.test(values.email.trim()) ? 'Enter your email' : '',
    question: !values.question.trim() ? 'Write your question' : '',
  }
  const show = (k: keyof typeof errors) => (touched && errors[k] ? errors[k] : '')

  function submit(e: FormEvent) {
    e.preventDefault()
    setTouched(true)
    if (Object.values(errors).some(Boolean)) return
    void state.send({
      kind: 'question', name: '', email: values.email, company: '', consultants_placed: null,
      question: values.question, website: values.website,
    })
  }

  return (
    <FormCard id="ask-us" title="Ask us anything" intro="A question about how it would work for your firm? Ask away."
      onSubmit={submit} state={state} thanks="Thank you. We'll reply to your email soon.">
      <TextField label="Email" type="email" required value={values.email} autoComplete="email"
        onChange={(e) => setValues((v) => ({ ...v, email: e.target.value }))}
        error={!!show('email')} helperText={show('email')} slotProps={{ htmlInput: { maxLength: 255 } }} />
      <TextField label="Your question" required multiline minRows={5} value={values.question}
        onChange={(e) => setValues((v) => ({ ...v, question: e.target.value }))}
        error={!!show('question')} helperText={show('question')} slotProps={{ htmlInput: { maxLength: 4000 } }} />
      <Honeypot value={values.website} onChange={(v) => setValues((s) => ({ ...s, website: v }))} />
      <Box><Button type="submit" variant="outlined" size="large" disabled={state.busy}>
        {state.busy ? 'Sending…' : 'Send question'}
      </Button></Box>
    </FormCard>
  )
}

export function LeadForms() {
  const demo = useMeta()?.demo ?? false
  if (demo) return <Alert severity="info">The website's forms are off in the demo, so no message can be sent from here.</Alert>
  return (
    <Box sx={{ display: 'grid', gap: 3, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, alignItems: 'stretch' }}>
      <DemoForm />
      <QuestionForm />
    </Box>
  )
}
