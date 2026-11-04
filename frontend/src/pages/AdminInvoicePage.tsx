// The invoice record (UI spec 4.7, Phase 3 Step 9; the agent parts come in Phase 6): title with the
// status and the total, the header facts, the lines, the rules applied, then payments, reminders and
// submissions; on the right, the activity on this invoice, newest first. Shows the checks, the lines (held lines tinted; every expense line with its receipt,
// to review before Ready), the rules applied, each submission with its PDF exactly as sent and its
// email draft, and the timeline. Actions follow the lifecycle:
// Draft → Ready → Submitted → Accepted | Rejected (back to Draft) → Paid; open ones can be voided.
// Step 8 adds the balance and the payments applied, the client's receipt date ("from receipt"
// terms set the due date from it), and payment reminders: drafts for an overdue invoice, paused
// (with the reason shown) while a payment awaits its check or after a same-day void.
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, Grid, LinearProgress, Link, MenuItem, Stack, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, TextField, Typography, alpha,
} from '@mui/material'
import DownloadOutlinedIcon from '@mui/icons-material/DownloadOutlined'
import { Link as RouterLink, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { ClientEmailOut, ContactOut, InvoiceDetailOut, InvoiceLineOut, InvoiceSubmissionOut } from '../api/types'
import { EmailDraftEditor } from '../components/EmailDraftEditor'
import { InvoiceStatusChip, PartialBuildDialog } from '../components/InvoiceParts'
import { RecordPaymentDialog } from '../components/PaymentParts'
import { PAYMENT_METHOD, PAYMENT_STATE, invoiceName, message, period } from '../utils/invoices'
import { AuthFile } from '../components/common'
import { PageHeader } from '../components/PageHeader'
import { formatDay, formatMoney, formatWhen, toIsoDay } from '../utils/format'
import { font } from '../tokens'

const KIND: Record<string, string> = { regular: 'Regular', overtime: 'Overtime', holiday: 'Holiday', time_off: 'Time off', expense: 'Expense' }
const day = (iso: string | null) => (iso ? formatDay(iso, { month: 'short', day: 'numeric', year: 'numeric' }) : '—')

/** Save a file the browser fetched with the auth header. */
function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const pdfName = (number: string) => `${number.replace(/[^A-Za-z0-9._-]+/g, '_')}.pdf`

const hours = (minutes: number) => (minutes / 60).toFixed(1)
const HEAD_SX = { '& th': { textTransform: 'uppercase', fontSize: 13, letterSpacing: '0.06em', color: 'text.secondary' } }

function Fact({ label, children }: { label: string, children: ReactNode }) {
  return (
    <Box>
      <Typography variant="overline" color="text.secondary">{label}</Typography>
      <Typography sx={{ fontWeight: 700 }}>{children}</Typography>
    </Box>
  )
}

/** One timeline entry: date (mono), who (small caps; the system in teal), what happened. */
function TimelineEntry({ at, actor, text }: { at: string, actor: string, text: string }) {
  const person = actor.includes('@')
  return (
    <Stack direction="row" spacing={2} sx={{ py: 1.5, borderTop: 1, borderColor: 'divider' }}>
      <Typography variant="body2" color="text.secondary" sx={{ fontFamily: font.mono, minWidth: 64, whiteSpace: 'nowrap' }}
        title={formatWhen(at)}>
        {formatDay(toIsoDay(new Date(at)))}
      </Typography>
      <Box sx={{ minWidth: 0 }}>
        <Typography variant="caption" sx={{ display: 'block', textTransform: 'uppercase', letterSpacing: '0.06em', fontWeight: 700,
          color: person ? 'text.primary' : 'primary.main', overflowWrap: 'anywhere' }}>
          {actor || 'System'}
        </Typography>
        <Typography variant="body2">{text}</Typography>
      </Box>
    </Stack>
  )
}

function LineRow({ invoice, line }: { invoice: InvoiceDetailOut, line: InvoiceLineOut }) {
  const money = (cents: number) => formatMoney(cents, invoice.currency)
  const expense = line.kind === 'expense'
  return (
    <TableRow sx={line.held ? { bgcolor: (t) => alpha(t.palette.error.main, 0.06) } : undefined}>
      <TableCell>
        {line.description}
        {line.held && (
          <Typography variant="caption" color="error.main" sx={{ display: 'block', fontWeight: 600 }}>
            Held: above PO cap (awaiting amendment)
          </Typography>
        )}
        {expense && (
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
            Cost {money(line.cost_cents)}{line.markup_pct && line.markup_pct !== '0' ? ` + ${line.markup_pct}% markup` : ''}
            {line.receipt_id && line.receipt_user_id && (
              <> · <Link component={RouterLink} to={`/admin/users/${line.receipt_user_id}/receipts/${line.receipt_id}`}>open receipt</Link></>
            )}
          </Typography>
        )}
        {expense && line.receipt_id && (
          <Box sx={{ mt: 1, maxWidth: 260 }}>
            <AuthFile load={() => api.invoiceLineReceipt(invoice.id, line.id)} cacheKey={`invoice-line-${line.id}`}
              alt={`Receipt: ${line.description}`} thumbnail sx={{ maxHeight: 220 }} />
          </Box>
        )}
      </TableCell>
      <TableCell sx={{ color: 'text.secondary' }}>{KIND[line.kind] ?? line.kind}</TableCell>
      <TableCell align="right" sx={{ fontFamily: font.mono }}>{expense ? '' : hours(line.minutes)}</TableCell>
      <TableCell align="right" sx={{ fontFamily: font.mono }}>{line.rate_cents === null ? (expense ? '' : 'No rate') : money(Number(line.rate_cents))}</TableCell>
      <TableCell align="right" sx={{ fontFamily: font.mono, whiteSpace: 'nowrap' }}>{money(line.amount_cents)}</TableCell>
    </TableRow>
  )
}

function SubmitDialog({ invoice, open, onClose, onSubmitted }: {
  invoice: InvoiceDetailOut, open: boolean, onClose: () => void, onSubmitted: (i: InvoiceDetailOut) => void
}) {
  const [channel, setChannel] = useState<'email' | 'portal'>('email')
  const [reference, setReference] = useState('')
  const [confirmBank, setConfirmBank] = useState(false)
  const [draft, setDraft] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setChannel(invoice.default_channel === 'portal' ? 'portal' : 'email')
    setReference('')
    setConfirmBank(false)
    setDraft(true)
    setError('')
  }, [open, invoice.default_channel])

  async function submit() {
    setBusy(true)
    setError('')
    try {
      onSubmitted(await api.submitInvoice(invoice.id, {
        channel, reference: reference.trim(), confirm_bank_details: confirmBank, email_draft: channel === 'email' && draft }))
    } catch (e) {
      setError(message(e, 'Could not submit the invoice'))
    } finally {
      setBusy(false)
    }
  }

  const blocked = (channel === 'portal' && !reference.trim()) || (invoice.bank_confirmation_needed && !confirmBank)
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Submit {invoiceName(invoice)}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 0.5 }}>
          <Typography variant="body2">
            The invoice gets its number and today’s date, and its PDF is made and kept exactly as sent. It downloads
            when you submit.
          </Typography>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField select label="Sent by" value={channel} onChange={(e) => setChannel(e.target.value as 'email' | 'portal')}>
            <MenuItem value="email">Email</MenuItem>
            <MenuItem value="portal">The client’s portal</MenuItem>
          </TextField>
          <TextField label={channel === 'portal' ? 'Portal reference (required)' : 'Reference or note (optional)'}
            value={reference} slotProps={{ htmlInput: { maxLength: 200 } }} onChange={(e) => setReference(e.target.value)} />
          {channel === 'email' && (
            <FormControlLabel control={<Checkbox checked={draft} onChange={(e) => setDraft(e.target.checked)} />}
              label="Prepare an email to the client’s invoice recipients, with the PDF attached (you review it before it goes)" />
          )}
          {invoice.bank_confirmation_needed && (
            <Alert severity="warning">
              Bank details changed on {day(invoice.bank_changed_on)}. Confirm before sending.
              <FormControlLabel sx={{ display: 'flex', mt: 1 }}
                control={<Checkbox checked={confirmBank} onChange={(e) => setConfirmBank(e.target.checked)} />}
                label="I checked the bank details on this invoice with the owner" />
            </Alert>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={busy || blocked} onClick={() => void submit()}>Submit</Button>
      </DialogActions>
    </Dialog>
  )
}

function ReasonDialog({ title, label, action, open, onClose, onConfirm }: {
  title: string, label: string, action: string, open: boolean, onClose: () => void, onConfirm: (reason: string) => void
}) {
  const [reason, setReason] = useState('')
  useEffect(() => { if (open) setReason('') }, [open])
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{title}</DialogTitle>
      <DialogContent>
        <TextField label={label} value={reason} multiline minRows={2} fullWidth autoFocus sx={{ mt: 1 }}
          slotProps={{ htmlInput: { maxLength: 1000 } }} onChange={(e) => setReason(e.target.value)} />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" color="error" disabled={reason.trim().length < 3} onClick={() => onConfirm(reason.trim())}>
          {action}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

/** The day the client received the invoice; correcting it needs a reason. */
function ReceiptDateDialog({ invoice, open, onClose, onSaved }: {
  invoice: InvoiceDetailOut, open: boolean, onClose: () => void, onSaved: (i: InvoiceDetailOut) => void
}) {
  const [day, setDay] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    if (!open) return
    setDay(invoice.received_on ?? toIsoDay(new Date()))
    setReason('')
    setError('')
  }, [open, invoice.received_on])
  const correcting = invoice.received_on !== null
  async function save() {
    setError('')
    try {
      onSaved(await api.recordReceiptDate(invoice.id, day, reason.trim()))
    } catch (e) {
      setError(message(e, 'Could not record the receipt date'))
    }
  }
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>{correcting ? 'Correct the receipt date' : 'When did the client receive it?'}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          <Typography variant="body2">The terms count from this day ({invoice.rules.find((r) => r.startsWith('Payment terms')) ?? 'the client’s terms'}), so it sets the due date.</Typography>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField type="date" label="Received on" value={day} slotProps={{ inputLabel: { shrink: true } }}
            onChange={(e) => setDay(e.target.value)} />
          {correcting && (
            <TextField label="Reason for the correction" value={reason} multiline minRows={2}
              slotProps={{ htmlInput: { maxLength: 1000 } }} onChange={(e) => setReason(e.target.value)} />
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!day || (correcting && reason.trim().length < 3)} onClick={() => void save()}>Save</Button>
      </DialogActions>
    </Dialog>
  )
}

/** The client's answer to a payment reminder, with the date they promised to pay (optional). If that
 * date passes with no payment, the next reminder copies in the escalation contact. */
function ReplyDialog({ open, onClose, onConfirm }: {
  open: boolean, onClose: () => void, onConfirm: (note: string, promisedOn: string | null) => void
}) {
  const [note, setNote] = useState('')
  const [promised, setPromised] = useState('')
  useEffect(() => {
    if (open) { setNote(''); setPromised('') }
  }, [open])
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>The client replied to the reminder</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          <TextField label="What they said" value={note} multiline minRows={2} autoFocus
            slotProps={{ htmlInput: { maxLength: 2000 } }} onChange={(e) => setNote(e.target.value)} />
          <TextField type="date" label="Promised payment date (optional)" value={promised}
            slotProps={{ inputLabel: { shrink: true } }} onChange={(e) => setPromised(e.target.value)}
            helperText="If it passes with no payment, the next reminder copies in the escalation contact." />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!note.trim()} onClick={() => onConfirm(note.trim(), promised || null)}>Record reply</Button>
      </DialogActions>
    </Dialog>
  )
}

/** A client email of this invoice (its submission email or a payment reminder), in the draft editor (read-only once sent). */
function EmailDialog({ partyId, emailId, onClose }: { partyId: number, emailId: number | null, onClose: () => void }) {
  const [email, setEmail] = useState<ClientEmailOut | null>(null)
  const [contacts, setContacts] = useState<ContactOut[]>([])
  const [error, setError] = useState('')
  useEffect(() => {
    if (emailId === null) return
    setEmail(null)
    setError('')
    Promise.all([api.clientEmails(partyId), api.contacts(partyId)])
      .then(([emails, c]) => {
        setContacts(c)
        const found = emails.find((e) => e.id === emailId)
        if (found) setEmail(found)
        else setError('That email is no longer there')
      })
      .catch((e) => setError(message(e, 'Could not load the email')))
  }, [partyId, emailId])
  return (
    <Dialog open={emailId !== null} onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>{email?.message_type === 'payment_reminder' ? 'Payment reminder' : 'Invoice email'}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error">{error}</Alert>}
        {!email && !error && <LinearProgress />}
        {email && <Box sx={{ pt: 1 }}><EmailDraftEditor email={email} contacts={contacts} onChanged={setEmail} /></Box>}
      </DialogContent>
      <DialogActions><Button onClick={onClose}>Close</Button></DialogActions>
    </Dialog>
  )
}

function SubmissionRow({ invoice, s, onEmail }: { invoice: InvoiceDetailOut, s: InvoiceSubmissionOut, onEmail: (id: number) => void }) {
  const [error, setError] = useState('')
  async function download() {
    setError('')
    try {
      saveBlob(await api.invoicePdf(invoice.id, s.attempt), pdfName(s.number))
    } catch (e) {
      setError(message(e, 'Could not download the PDF'))
    }
  }
  return (
    <TableRow>
      <TableCell>{s.attempt}</TableCell>
      <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
        {s.number}{s.number_voided && <Chip size="small" label="Number voided" sx={{ ml: 1 }} />}
      </TableCell>
      <TableCell>
        {formatWhen(s.submitted_at)}
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
          {s.channel === 'portal' ? 'Portal' : 'Email'}{s.reference ? ` · ${s.reference}` : ''} · {s.submitted_by_email}
          {s.bank_confirmed ? ' · bank details confirmed' : ''}
        </Typography>
      </TableCell>
      <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{formatMoney(s.total_cents, invoice.currency)}</TableCell>
      <TableCell>
        {s.outcome === '' ? <Chip size="small" label="Waiting" /> : (
          <Chip size="small" color={s.outcome === 'accepted' ? 'success' : 'error'}
            label={s.outcome === 'accepted' ? 'Accepted' : 'Rejected'} />
        )}
        {s.reason && <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>{s.reason}</Typography>}
      </TableCell>
      <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
        {s.has_pdf && <Button size="small" startIcon={<DownloadOutlinedIcon />} onClick={() => void download()}>PDF</Button>}
        {s.email_draft_id !== null && <Button size="small" onClick={() => onEmail(s.email_draft_id as number)}>Email</Button>}
        {error && <Typography variant="caption" color="error" sx={{ display: 'block' }}>{error}</Typography>}
      </TableCell>
    </TableRow>
  )
}

export function AdminInvoicePage() {
  const id = Number(useParams().id)
  const [invoice, setInvoice] = useState<InvoiceDetailOut | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<'submit' | 'reject' | 'void' | 'pay' | 'received' | { reply: number } | null>(null)
  const [partial, setPartial] = useState<string[] | null>(null)
  const [emailId, setEmailId] = useState<number | null>(null)

  const load = useCallback(() => {
    api.invoice(id).then(setInvoice).catch((e) => setError(message(e, 'Could not load the invoice')))
  }, [id])
  useEffect(() => { load() }, [load])

  async function run(action: () => Promise<InvoiceDetailOut>, done: string) {
    setDialog(null)
    setBusy(true)
    setError('')
    setNotice('')
    try {
      setInvoice(await action())
      setNotice(done)
    } catch (e) {
      setError(message(e, 'That didn’t work'))
    } finally {
      setBusy(false)
    }
  }

  async function rebuild(reason?: string) {
    if (!invoice) return
    setPartial(null)
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.buildInvoices({ party_id: invoice.party_id, period_start: invoice.period_start, partial: reason !== undefined, reason: reason ?? '' })
      setInvoice(await api.invoice(id))
      setNotice('Rebuilt from what is confirmed now.')
    } catch (e) {
      const text = message(e, 'Could not rebuild the invoice')
      if (reason === undefined && text.includes('partial invoice')) setPartial([text])
      else setError(text)
    } finally {
      setBusy(false)
    }
  }

  async function submitted(i: InvoiceDetailOut) {
    setDialog(null)
    setInvoice(i)
    const last = i.submissions[i.submissions.length - 1]
    setNotice(`Submitted as ${i.number}.`)
    if (last?.has_pdf) {
      try {
        saveBlob(await api.invoicePdf(i.id, last.attempt), pdfName(last.number))
      } catch (e) {
        setError(message(e, 'Submitted, but the PDF could not be downloaded: use the PDF button below'))
      }
    }
    if (last?.email_draft_id) setEmailId(last.email_draft_id)
  }

  async function remind() {
    setBusy(true)
    setError('')
    try {
      const mail = await api.paymentReminder(id)
      setEmailId(mail.id)
    } catch (e) {
      setError(message(e, 'Could not prepare the payment reminder'))
    } finally {
      setBusy(false)
    }
  }

  if (!invoice) {
    return error ? <Alert severity="error">{error}</Alert> : <LinearProgress />
  }
  const money = (cents: number) => formatMoney(cents, invoice.currency)
  const status = invoice.status
  const open = status === 'draft' || status === 'ready'
  const sent = status === 'submitted' || status === 'accepted' || status === 'paid'
  const payable = (status === 'submitted' || status === 'accepted') && invoice.balance_cents > 0
  const overdue = invoice.display_status === 'overdue'
  return (
    <Stack spacing={3}>
      <PageHeader kicker={<>Billing › <Link component={RouterLink} to="/admin/invoices">Invoices</Link> › <b>{invoiceName(invoice)}</b></>}
        title={`${invoiceName(invoice)} · ${invoice.client_name}`} badge={<InvoiceStatusChip invoice={invoice} />}
        subtitle={(sent || invoice.held_cents > 0) && (
          <>
            {sent && <>Paid {money(invoice.paid_cents)} · balance <b>{money(invoice.balance_cents)}</b></>}
            {sent && invoice.held_cents > 0 && ' · '}
            {invoice.held_cents > 0 && `${money(invoice.held_cents)} held above the PO cap`}
          </>
        )}
        actions={<Typography variant="h4" component="p" sx={{ fontFamily: font.mono, fontWeight: 600 }}>{money(invoice.total_cents)}</Typography>} />
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
            {status === 'draft' && (
              <Button variant="contained" disabled={busy || invoice.problems.length > 0}
                onClick={() => void run(() => api.markInvoiceReady(id), 'Marked Ready: every check passed.')}>
                Mark Ready
              </Button>
            )}
            {status === 'ready' && <Button variant="contained" disabled={busy} onClick={() => setDialog('submit')}>Submit…</Button>}
            {status === 'submitted' && (
              <>
                <Button variant="contained" disabled={busy} onClick={() => void run(() => api.acceptInvoice(id), 'Recorded: accepted by the client.')}>
                  Client accepted
                </Button>
                <Button color="error" disabled={busy} onClick={() => setDialog('reject')}>Client rejected…</Button>
              </>
            )}
            {payable && <Button variant="outlined" disabled={busy} onClick={() => setDialog('pay')}>Record payment…</Button>}
            {overdue && (
              <Button variant="outlined" color="warning" disabled={busy || invoice.reminder_block !== ''} onClick={() => void remind()}>
                Payment reminder…
              </Button>
            )}
            {open && <Button disabled={busy} onClick={() => void rebuild()}>Rebuild</Button>}
            {open && <Button color="error" disabled={busy} onClick={() => setDialog('void')}>Void…</Button>}
      </Stack>
      {busy && <LinearProgress />}
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
      {open && invoice.problems.length > 0 && (
        <Alert severity="warning">
          <b>Not ready yet:</b>
          <Box component="ul" sx={{ m: 0, pl: 2.5 }}>{invoice.problems.map((p) => <li key={p}>{p}</li>)}</Box>
        </Alert>
      )}
      {open && invoice.bank_confirmation_needed && (
        <Alert severity="info">Bank details changed on {day(invoice.bank_changed_on)}. Confirm before sending.</Alert>
      )}
      {overdue && invoice.reminder_block && (
        <Alert severity="warning">Payment reminders are paused: {invoice.reminder_block}.</Alert>
      )}
      {sent && invoice.terms_from_receipt && invoice.received_on === null && (
        <Alert severity="info" action={<Button size="small" onClick={() => setDialog('received')}>Record receipt date…</Button>}>
          The due date waits for the day the client received this invoice.
        </Alert>
      )}

      <Grid container spacing={3}>
        <Grid size={{ xs: 12, lg: 8 }}>
          <Stack spacing={3}>
            <Card>
              <CardContent>
                <Grid container spacing={2}>
                  <Grid size={{ xs: 6, sm: 4 }}><Fact label="Bill to">{invoice.client_name}</Fact></Grid>
                  <Grid size={{ xs: 6, sm: 4 }}><Fact label="Period">{period(invoice.period_start, invoice.period_end)}</Fact></Grid>
                  <Grid size={{ xs: 6, sm: 4 }}><Fact label="Purchase order">{invoice.po_number || 'None'}</Fact></Grid>
                  <Grid size={{ xs: 6, sm: 4 }}><Fact label="Invoice date">{day(invoice.invoice_date)}</Fact></Grid>
                  <Grid size={{ xs: 6, sm: 4 }}><Fact label="Due date">{day(invoice.due_date)}</Fact></Grid>
                  {invoice.terms_from_receipt && sent && (
                    <Grid size={{ xs: 6, sm: 4 }}>
                      <Fact label="Client received it">
                        {day(invoice.received_on)}
                        <Button size="small" sx={{ ml: 1, minWidth: 0, p: 0 }} onClick={() => setDialog('received')}>
                          {invoice.received_on ? 'Correct' : 'Record'}
                        </Button>
                      </Fact>
                    </Grid>
                  )}
                  <Grid size={{ xs: 6, sm: 4 }}><Fact label="Submit by">{day(invoice.submission_deadline)}</Fact></Grid>
                  <Grid size={{ xs: 6, sm: 4 }}><Fact label="Built by">{invoice.prepared_by_email || '—'}</Fact></Grid>
                  {invoice.supplements_invoice_id !== null && (
                    <Grid size={{ xs: 6, sm: 4 }}>
                      <Fact label="Supplementary to">
                        <Link component={RouterLink} to={`/admin/invoices/${invoice.supplements_invoice_id}`}>the earlier invoice</Link>
                      </Fact>
                    </Grid>
                  )}
                </Grid>
                {invoice.partial && (
                  <Alert severity="info" sx={{ mt: 2 }}>Built before every day was confirmed: {invoice.partial_reason}</Alert>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardContent>
                <Typography variant="h6" sx={{ mb: 1 }}>Lines</Typography>
                <TableContainer>
                  <Table size="small" sx={HEAD_SX}>
                    <TableHead>
                      <TableRow>
                        <TableCell>Description</TableCell>
                        <TableCell>Kind</TableCell>
                        <TableCell align="right">Hours</TableCell>
                        <TableCell align="right">Rate</TableCell>
                        <TableCell align="right">Amount</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {invoice.lines.map((line) => <LineRow key={line.id} invoice={invoice} line={line} />)}
                      <TableRow>
                        <TableCell colSpan={4} align="right" sx={{ fontWeight: 700 }}>Total</TableCell>
                        <TableCell align="right" sx={{ fontFamily: font.mono, fontWeight: 700, whiteSpace: 'nowrap' }}>{money(invoice.total_cents)}</TableCell>
                      </TableRow>
                    </TableBody>
                  </Table>
                </TableContainer>
              </CardContent>
            </Card>

            <Card>
              <CardContent>
                <Typography variant="h6" sx={{ mb: 1 }}>Rules applied</Typography>
                <Typography color="text.secondary">{invoice.rules.join(' · ')}</Typography>
              </CardContent>
            </Card>

            {invoice.payments.length > 0 && (
              <Card>
                <CardContent>
                  <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1 }}>
                    <Typography variant="h6">Payments</Typography>
                    <Button component={RouterLink} to="/admin/payments" size="small">All payments</Button>
                  </Stack>
                  <TableContainer>
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          <TableCell>Payment</TableCell>
                          <TableCell>Received</TableCell>
                          <TableCell>Method · reference</TableCell>
                          <TableCell align="right">Applied here</TableCell>
                          <TableCell>State</TableCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {invoice.payments.map((p) => (
                          <TableRow key={p.allocation_id}
                            sx={p.state === 'removed' || p.state === 'void' ? { '& td': { color: 'text.disabled' } } : undefined}>
                            <TableCell>#{p.payment_id}</TableCell>
                            <TableCell>{day(p.received_on)}</TableCell>
                            <TableCell>{PAYMENT_METHOD[p.method]}{p.reference ? ` · ${p.reference}` : ''}</TableCell>
                            <TableCell align="right">{money(p.amount_cents)}</TableCell>
                            <TableCell><Chip size="small" color={PAYMENT_STATE[p.state].color} label={PAYMENT_STATE[p.state].label} /></TableCell>
                          </TableRow>
                        ))}
                        <TableRow>
                          <TableCell colSpan={3} align="right" sx={{ fontWeight: 600 }}>Balance</TableCell>
                          <TableCell align="right" sx={{ fontWeight: 600 }}>{money(invoice.balance_cents)}</TableCell>
                          <TableCell />
                        </TableRow>
                      </TableBody>
                    </Table>
                  </TableContainer>
                </CardContent>
              </Card>
            )}

            {invoice.reminders.length > 0 && (
              <Card>
                <CardContent>
                  <Typography variant="h6" sx={{ mb: 1 }}>Payment reminders</Typography>
                  <Stack spacing={1.25}>
                    {invoice.reminders.map((r) => (
                      <Stack key={r.email_id} direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
                        <Chip size="small" label={r.status === 'sent' ? 'Sent' : 'Draft'} color={r.status === 'sent' ? 'success' : 'default'} />
                        <Typography variant="body2" sx={{ flex: 1 }}>
                          {r.sent_at ? `${formatWhen(r.sent_at)} by ${r.sent_by_email}` : `Prepared by ${r.created_by_email}`}
                          {' · to '}{r.to.join(', ') || '—'}{r.cc.length ? ` · cc ${r.cc.join(', ')}` : ''}
                          {r.replied && ' · client replied'}
                          {r.promised_on && `, promised payment by ${day(r.promised_on)}`}
                        </Typography>
                        <Button size="small" onClick={() => setEmailId(r.email_id)}>{r.status === 'sent' ? 'View' : 'Open draft'}</Button>
                        {r.status === 'sent' && !r.replied && (
                          <Button size="small" onClick={() => setDialog({ reply: r.email_id })}>Record reply…</Button>
                        )}
                      </Stack>
                    ))}
                  </Stack>
                </CardContent>
              </Card>
            )}

            {invoice.submissions.length > 0 && (
              <Card>
                <CardContent>
                  <Typography variant="h6" sx={{ mb: 1 }}>Submissions</Typography>
                  <TableContainer>
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          <TableCell>#</TableCell>
                          <TableCell>Number</TableCell>
                          <TableCell>Sent</TableCell>
                          <TableCell align="right">Amount</TableCell>
                          <TableCell>Client’s answer</TableCell>
                          <TableCell />
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {invoice.submissions.map((s) => <SubmissionRow key={s.attempt} invoice={invoice} s={s} onEmail={setEmailId} />)}
                      </TableBody>
                    </Table>
                  </TableContainer>
                </CardContent>
              </Card>
            )}
          </Stack>
        </Grid>

        <Grid size={{ xs: 12, lg: 4 }}>
          <Card sx={{ position: { lg: 'sticky' }, top: { lg: 16 } }}>
            <CardContent>
              <Typography variant="h6" sx={{ mb: 1 }}>Activity on this invoice</Typography>
              {invoice.events.length === 0
                ? <Typography color="text.secondary">Nothing yet.</Typography>
                : invoice.events.map((e, n) => <TimelineEntry key={n} at={e.at} actor={e.actor_email} text={e.text} />)}
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      <SubmitDialog invoice={invoice} open={dialog === 'submit'} onClose={() => setDialog(null)} onSubmitted={(i) => void submitted(i)} />
      <ReasonDialog open={dialog === 'reject'} title="The client rejected this invoice" label="Their reason" action="Record rejection"
        onClose={() => setDialog(null)}
        onConfirm={(reason) => void run(() => api.rejectInvoice(id, reason), 'Rejected: back to Draft. Fix it, then mark it Ready again.')} />
      <ReasonDialog open={dialog === 'void'} title="Void this invoice?" label="Reason" action="Void"
        onClose={() => setDialog(null)}
        onConfirm={(reason) => void run(() => api.voidInvoice(id, reason), 'Voided: its hours and expenses can be billed again.')} />
      <PartialBuildDialog open={partial !== null} missing={partial ?? []} onCancel={() => setPartial(null)}
        onConfirm={(reason) => void rebuild(reason)} />
      <EmailDialog partyId={invoice.party_id} emailId={emailId} onClose={() => { setEmailId(null); load() }} />
      <ReceiptDateDialog invoice={invoice} open={dialog === 'received'} onClose={() => setDialog(null)}
        onSaved={(i) => { setDialog(null); setInvoice(i); setNotice(`Receipt date recorded: due ${day(i.due_date)}.`) }} />
      <RecordPaymentDialog open={dialog === 'pay'} partyId={invoice.party_id} invoiceId={invoice.id} onClose={() => setDialog(null)}
        onSaved={(p) => {
          setDialog(null)
          setNotice(p.status === 'awaiting_check' ? `Payment #${p.id} recorded: it counts once a second admin has checked it.`
            : `Payment #${p.id} recorded.`)
          load()
        }} />
      <ReplyDialog open={typeof dialog === 'object' && dialog !== null} onClose={() => setDialog(null)}
        onConfirm={(note, promisedOn) => typeof dialog === 'object' && dialog !== null
          && void run(() => api.reminderReply(id, dialog.reply, note, promisedOn),
            promisedOn ? `Reply recorded: payment promised by ${day(promisedOn)}.` : 'Reply recorded.')} />
    </Stack>
  )
}
