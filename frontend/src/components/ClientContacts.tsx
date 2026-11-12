// A client's contacts, default recipients and emails (Phase 3 Step 3, P3-16), on the client page (Step 9). Contacts are never
// deleted, only made inactive; one with no email (an approver carried over from the retired policy
// field) is flagged "needs an email". Default recipients: To and CC per message type, from active
// contacts with an email; BCC is always the company's internal list. Emails open as drafts with
// those defaults, edited in the shared EmailDraftEditor before sending.
import { useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Divider, FormControlLabel,
  LinearProgress, ListItemText, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { api } from '../api/client'
import { useLoad } from '../api/useLoad'
import type {
  ClientEmailOut, ContactIn, ContactOut, MessageType, Party, RecipientDefaultsOut, RecipientLine,
} from '../api/types'
import { EmailDraftEditor } from './EmailDraftEditor'
import { formatWhen } from '../utils/format'
import { emailError, phoneError } from '../utils/validation'

const MESSAGE_TYPES: Record<MessageType, string> = {
  approval_request: 'Approval request and reminders',
  invoice_submission: 'Invoice submission',
  po_request: 'PO request or amendment',
  payment_reminder: 'Payment reminder',
}

/** A sent email's kind; "combined" is the app's daily email of several waiting items. */
const typeLabel = (t: ClientEmailOut['message_type']) => (t === 'combined' ? 'Daily email (several messages)' : MESSAGE_TYPES[t])

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)
const EMPTY: ContactIn = { name: '', email: '', role: '', phone: '', can_approve: false, is_escalation: false, active: true }

export function ClientContactsPanel({ party }: { party: Party }) {
  const [editing, setEditing] = useState<ContactOut | 'new' | null>(null)
  const [openEmail, setOpenEmail] = useState<ClientEmailOut | null>(null)
  const { data, setData, error, setError, reload: load } = useLoad(async () => {
    const [contacts, defaults, emails] = await Promise.all(
      [api.contacts(party.id), api.recipientDefaults(party.id), api.clientEmails(party.id)])
    return { contacts, defaults, emails }
  }, [party.id], 'Could not load the contacts')
  const contacts = data?.contacts ?? null
  const defaults = data?.defaults ?? null
  const emails = data?.emails ?? []
  const setDefaults = (d: RecipientDefaultsOut) => setData((x) => x && { ...x, defaults: d })
  const setEmails = (change: (list: ClientEmailOut[]) => ClientEmailOut[]) =>
    setData((x) => x && { ...x, emails: change(x.emails) })

  async function newEmail(type: MessageType) {
    setError('')
    try {
      const draft = await api.createClientEmail(party.id, { message_type: type, subject: '', body: '' })
      setEmails((list) => [draft, ...list])
      setOpenEmail(draft)
    } catch (err) {
      setError(message(err, 'Could not start the email'))
    }
  }

  return (
    <Card>
      <CardContent>
        <Stack spacing={3}>
          {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
          {contacts === null && !error && <LinearProgress />}
          {contacts && (
            <Box>
              <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1 }}>
                <Typography variant="h6">Contacts</Typography>
                <Button size="small" startIcon={<AddIcon />} onClick={() => setEditing('new')}>Add contact</Button>
              </Stack>
              {contacts.length === 0
                ? <Typography color="text.secondary">No contacts yet. Add who approves time and who receives invoices.</Typography>
                : <ContactsTable contacts={contacts} onEdit={setEditing} />}
            </Box>
          )}
          {contacts && defaults && (
            <>
              <Divider />
              <RecipientsEditor partyId={party.id} contacts={contacts} defaults={defaults} onSaved={setDefaults} />
              <Divider />
              <Box>
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}
                  sx={{ justifyContent: 'space-between', alignItems: { sm: 'center' }, mb: 1 }}>
                  <Typography variant="h6">Emails</Typography>
                  <TextField select size="small" label="New email" value="" sx={{ minWidth: 240 }}
                    onChange={(e) => void newEmail(e.target.value as MessageType)}>
                    {(['invoice_submission', 'po_request', 'payment_reminder'] as MessageType[]).map((t) => (
                      <MenuItem key={t} value={t}>{MESSAGE_TYPES[t]}</MenuItem>
                    ))}
                  </TextField>
                </Stack>
                {openEmail
                  ? (
                    <Stack spacing={1.5}>
                      <Typography variant="subtitle2">{typeLabel(openEmail.message_type)}</Typography>
                      <EmailDraftEditor key={openEmail.id} email={openEmail} contacts={contacts}
                        onChanged={(saved) => {
                          setOpenEmail(saved)
                          setEmails((list) => list.map((x) => (x.id === saved.id ? saved : x)))
                        }} />
                      <Box><Button size="small" onClick={() => setOpenEmail(null)}>Back to the list</Button></Box>
                    </Stack>
                  )
                  : emails.length === 0
                    ? <Typography color="text.secondary">No emails yet.</Typography>
                    : (
                      <Table size="small">
                        <TableBody>
                          {emails.map((m) => (
                            <TableRow key={m.id} hover sx={{ cursor: 'pointer' }} onClick={() => setOpenEmail(m)}>
                              <TableCell>{m.subject || <em>No subject</em>}</TableCell>
                              <TableCell>{typeLabel(m.message_type)}</TableCell>
                              <TableCell sx={{ color: 'text.secondary' }}>{m.to.join(', ') || '—'}</TableCell>
                              <TableCell>
                                <Chip size="small" color={m.status === 'sent' ? 'success' : 'default'}
                                  label={m.status === 'sent' && m.sent_at ? `Sent ${formatWhen(m.sent_at)}` : 'Draft'} />
                              </TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    )}
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
                  Approval requests go out with the defaults when an admin sends them; the rest open as drafts.
                  Reminders and accepted agent emails wait for the client's daily send (Waiting to send, above).
                </Typography>
              </Box>
            </>
          )}
        </Stack>
      </CardContent>
      {editing !== null && (
        <ContactDialog partyId={party.id} contact={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); void load() }} />
      )}
    </Card>
  )
}

function ContactsTable({ contacts, onEdit }: { contacts: ContactOut[], onEdit: (c: ContactOut) => void }) {
  return (
    <Table size="small">
      <TableHead>
        <TableRow>
          <TableCell>Name</TableCell>
          <TableCell>Email</TableCell>
          <TableCell>Role</TableCell>
          <TableCell>Flags</TableCell>
          <TableCell />
        </TableRow>
      </TableHead>
      <TableBody>
        {contacts.map((c) => (
          <TableRow key={c.id} sx={{ opacity: c.active ? 1 : 0.6 }}>
            <TableCell>
              <Typography sx={{ fontWeight: 700 }}>{c.name}</Typography>
              {c.phone && <Typography variant="caption" color="text.secondary">{c.phone}</Typography>}
            </TableCell>
            <TableCell>{c.email ?? <Chip size="small" color="warning" variant="outlined" label="Needs an email" />}</TableCell>
            <TableCell>{c.role || '—'}</TableCell>
            <TableCell>
              <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', rowGap: 0.5 }}>
                {c.can_approve && <Chip size="small" color="primary" label="Can approve" />}
                {c.is_escalation && <Chip size="small" color="secondary" label="Escalation" />}
                {!c.active && <Chip size="small" label="Inactive" />}
              </Stack>
            </TableCell>
            <TableCell align="right"><Button size="small" onClick={() => onEdit(c)}>Edit</Button></TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function ContactDialog({ partyId, contact, onClose, onSaved }: {
  partyId: number, contact: ContactOut | null, onClose: () => void, onSaved: () => void
}) {
  const [form, setForm] = useState<ContactIn>(() => (contact ? { ...contact, email: contact.email ?? '' } : EMPTY))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<ContactIn>) => setForm((f) => ({ ...f, ...patch }))
  const emailProblem = emailError(form.email)
  const phoneProblem = phoneError(form.phone)
  const noEmailButActive = form.active && !form.email.trim()

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await (contact ? api.updateContact(contact.id, form) : api.addContact(partyId, form))
      onSaved()
    } catch (err) {
      setError(message(err, 'Could not save the contact'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" slotProps={{ paper: { component: 'form', onSubmit: save } }}>
      <DialogTitle>{contact ? `Edit ${contact.name}` : 'Add a contact'}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField label="Name" value={form.name} required autoFocus slotProps={{ htmlInput: { maxLength: 200 } }}
            onChange={(e) => set({ name: e.target.value })} />
          <TextField label="Email" type="email" value={form.email} error={Boolean(emailProblem) || noEmailButActive}
            helperText={emailProblem || (noEmailButActive ? 'Add an email to make this contact active.' : ' ')}
            onChange={(e) => set({ email: e.target.value })} />
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            <TextField label="Role" value={form.role} fullWidth placeholder="e.g. Client manager"
              slotProps={{ htmlInput: { maxLength: 100 } }} onChange={(e) => set({ role: e.target.value })} />
            <TextField label="Phone" type="tel" value={form.phone} fullWidth error={Boolean(phoneProblem)}
              helperText={phoneProblem || ' '} onChange={(e) => set({ phone: e.target.value })} />
          </Stack>
          <Stack>
            <FormControlLabel label="Can approve time"
              control={<Checkbox checked={form.can_approve} onChange={(e) => set({ can_approve: e.target.checked })} />} />
            <FormControlLabel label="Escalation contact (copied on reminders after the escalation days)"
              control={<Checkbox checked={form.is_escalation} onChange={(e) => set({ is_escalation: e.target.checked })} />} />
            <FormControlLabel label="Active"
              control={<Checkbox checked={form.active} onChange={(e) => set({ active: e.target.checked })} />} />
          </Stack>
          {contact?.active && !form.active && (
            <Alert severity="info">An inactive contact is taken off the default recipients.</Alert>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="contained"
          disabled={busy || !form.name.trim() || Boolean(emailProblem) || Boolean(phoneProblem) || noEmailButActive}>
          Save
        </Button>
      </DialogActions>
    </Dialog>
  )
}

function RecipientsEditor({ partyId, contacts, defaults, onSaved }: {
  partyId: number, contacts: ContactOut[], defaults: RecipientDefaultsOut, onSaved: (d: RecipientDefaultsOut) => void
}) {
  const types = Object.keys(MESSAGE_TYPES) as MessageType[]
  const [lines, setLines] = useState<Record<MessageType, RecipientLine>>(
    () => Object.fromEntries(types.map((t) => [t, defaults.defaults[t] ?? { to: [], cc: [] }])) as Record<MessageType, RecipientLine>)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const usable = contacts.filter((c) => c.active && c.email)
  const names = new Map(contacts.map((c) => [c.id, c.name]))

  function change(type: MessageType, slot: 'to' | 'cc', ids: number[]) {
    setSaved(false)
    setLines((l) => {
      const other = slot === 'to' ? 'cc' : 'to'
      return { ...l, [type]: { ...l[type], [slot]: ids, [other]: l[type][other].filter((id) => !ids.includes(id)) } }
    })
  }

  async function save() {
    setBusy(true)
    setError('')
    try {
      onSaved(await api.setRecipientDefaults(partyId, { defaults: lines }))
      setSaved(true)
    } catch (err) {
      setError(message(err, 'Could not save the default recipients'))
    } finally {
      setBusy(false)
    }
  }

  const picker = (type: MessageType, slot: 'to' | 'cc') => (
    <TextField select size="small" fullWidth label={slot === 'to' ? 'To' : 'CC'} value={lines[type][slot]}
      slotProps={{ select: { multiple: true, renderValue: (ids) => (ids as number[]).map((id) => names.get(id)).join(', ') } }}
      onChange={(e) => change(type, slot, e.target.value as unknown as number[])}>
      {usable.map((c) => (
        <MenuItem key={c.id} value={c.id}>
          <Checkbox size="small" checked={lines[type][slot].includes(c.id)} />
          <ListItemText primary={c.name} secondary={c.email} />
        </MenuItem>
      ))}
    </TextField>
  )

  return (
    <Box>
      <Typography variant="h6" gutterBottom>Default recipients</Typography>
      {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
      {saved && <Alert severity="success" sx={{ mb: 1.5 }}>Saved.</Alert>}
      {usable.length === 0
        ? <Typography color="text.secondary">Add active contacts with an email first.</Typography>
        : (
          <Stack spacing={1.5}>
            {types.map((t) => (
              <Stack key={t} direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ alignItems: { sm: 'center' } }}>
                <Typography variant="body2" sx={{ minWidth: 220, fontWeight: 700 }}>{MESSAGE_TYPES[t]}</Typography>
                {picker(t, 'to')}
                {picker(t, 'cc')}
              </Stack>
            ))}
          </Stack>
        )}
      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
        BCC is always your internal list{defaults.internal_bcc.length ? ` (${defaults.internal_bcc.join(', ')})` : ' (empty)'}.
        Client contacts are never copied in BCC.
      </Typography>
      <Button variant="contained" sx={{ mt: 1.5 }} disabled={busy || usable.length === 0} onClick={() => void save()}>
        Save default recipients
      </Button>
    </Box>
  )
}
