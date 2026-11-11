// A client-facing email draft (Phase 3 Step 3): To, CC and BCC as editable address chips (picked
// from the client's contacts or typed), subject and message, then Save or Send. Reused by every
// one-off client email (invoice submission, PO request, payment reminder). The server refuses a
// client contact in BCC; the editor warns before that. A sent email is shown read-only.
import { useState } from 'react'
import { Alert, Autocomplete, Button, Chip, Stack, TextField, Typography } from '@mui/material'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import { api } from '../api/client'
import type { ClientEmailEdit, ClientEmailOut, ContactOut } from '../api/types'
import { formatWhen } from '../utils/format'

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/
const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

interface Props {
  email: ClientEmailOut
  /** The client's contacts: offered on To and CC, and used to warn about BCC. */
  contacts: ContactOut[]
  onChanged: (email: ClientEmailOut) => void
}

function AddressLine({ label, value, options, disabled, warn, onChange }: {
  label: string, value: string[], options: string[], disabled: boolean, warn?: (address: string) => boolean,
  onChange: (value: string[]) => void
}) {
  const bad = value.filter((a) => !EMAIL.test(a))
  const flagged = warn ? value.filter(warn) : []
  return (
    <Autocomplete multiple freeSolo disabled={disabled} options={options.filter((o) => !value.includes(o))} value={value}
      onChange={(_e, next) => onChange([...new Set(next.map((a) => a.trim().toLowerCase()).filter(Boolean))])}
      renderValue={(items, getItemProps) => items.map((a, index) => {
        const { key, ...props } = getItemProps({ index })
        return <Chip key={key} size="small" label={a} color={!EMAIL.test(a) || warn?.(a) ? 'error' : 'default'} {...props} />
      })}
      renderInput={(params) => (
        <TextField {...params} label={label} size="small"
          error={bad.length > 0 || flagged.length > 0}
          helperText={bad.length ? `Not an email address: ${bad.join(', ')}`
            : flagged.length ? `${flagged.join(', ')}: a client contact can’t be copied in BCC` : ' '} />
      )} />
  )
}

export function EmailDraftEditor({ email, contacts, onChanged }: Props) {
  const [form, setForm] = useState<ClientEmailEdit>(() => ({
    to: email.to, cc: email.cc, bcc: email.bcc, subject: email.subject, body: email.body,
  }))
  const [error, setError] = useState('')
  // Right after sending: the contact is at or over the weekly limit (the email still went out).
  const [limitNote, setLimitNote] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<ClientEmailEdit>) => setForm((f) => ({ ...f, ...patch }))
  const sent = email.status === 'sent'
  const contactEmails = contacts.filter((c) => c.active && c.email).map((c) => c.email as string)
  const isClient = (a: string) => contacts.some((c) => c.email === a)
  const invalid = [...form.to, ...form.cc, ...form.bcc].some((a) => !EMAIL.test(a)) || form.bcc.some(isClient)
  const dirty = (['to', 'cc', 'bcc', 'subject', 'body'] as const)
    .some((k) => JSON.stringify(form[k]) !== JSON.stringify(email[k]))

  async function run(action: 'save' | 'send') {
    setBusy(true)
    setError('')
    try {
      let saved = dirty ? await api.editClientEmail(email.id, form) : email
      if (action === 'send') {
        saved = await api.sendClientEmail(saved.id)
        setLimitNote(saved.limit_note ?? '')
      }
      onChanged(saved)
    } catch (e) {
      setError(message(e, action === 'send' ? 'Could not send the email' : 'Could not save the draft'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Stack spacing={1.5}>
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {sent && (
        <Alert severity="success">Sent {email.sent_at ? formatWhen(email.sent_at) : ''} by {email.sent_by_email}.</Alert>
      )}
      {limitNote && <Alert severity="info" onClose={() => setLimitNote('')}>{limitNote}</Alert>}
      <AddressLine label="To" value={form.to} options={contactEmails} disabled={sent} onChange={(to) => set({ to })} />
      <AddressLine label="CC" value={form.cc} options={contactEmails} disabled={sent} onChange={(cc) => set({ cc })} />
      <AddressLine label="BCC (your staff only)" value={form.bcc} options={[]} disabled={sent} warn={isClient}
        onChange={(bcc) => set({ bcc })} />
      <TextField label="Subject" size="small" value={form.subject} disabled={sent}
        slotProps={{ htmlInput: { maxLength: 300 } }} onChange={(e) => set({ subject: e.target.value })} />
      <TextField label="Message" multiline minRows={6} value={form.body} disabled={sent}
        slotProps={{ htmlInput: { maxLength: 20000 } }} onChange={(e) => set({ body: e.target.value })} />
      {email.attachment_name && (
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <Chip size="small" icon={<AttachFileIcon />} label={email.attachment_name} />
          <Typography variant="caption" color="text.secondary">Attached: the invoice exactly as submitted.</Typography>
        </Stack>
      )}
      {!sent && (
        <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
          <Button variant="contained" disabled={busy || invalid || !form.to.length || !form.subject.trim() || !form.body.trim()}
            onClick={() => void run('send')}>
            Send
          </Button>
          <Button disabled={busy || invalid || !dirty} onClick={() => void run('save')}>Save draft</Button>
          <Typography variant="caption" color="text.secondary">Typed addresses are allowed; press Enter after each.</Typography>
        </Stack>
      )}
    </Stack>
  )
}
