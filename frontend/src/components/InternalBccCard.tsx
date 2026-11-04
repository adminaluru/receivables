// The company's internal BCC list (Phase 3 Step 3): staff copied on every client-facing email.
// Only the company's own active accounts can be picked; the server refuses anything else,
// including a client contact.
import { useEffect, useState } from 'react'
import { Alert, Autocomplete, Button, Card, CardContent, Stack, TextField, Typography } from '@mui/material'
import { api } from '../api/client'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

export function InternalBccCard() {
  const [emails, setEmails] = useState<string[] | null>(null)
  const [saved, setSaved] = useState<string[]>([])
  const [staff, setStaff] = useState<string[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    Promise.all([api.internalBcc(), api.listUsers(), api.listAdmins()])
      .then(([bcc, users, admins]) => {
        setEmails(bcc.emails)
        setSaved(bcc.emails)
        const active = [...admins.filter((a) => a.is_active !== false), ...users.filter((u) => u.is_active)]
        setStaff([...new Set(active.map((a) => a.email))])
      })
      .catch((e) => setError(message(e, 'Could not load the BCC list')))
  }, [])

  async function save() {
    if (!emails) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const out = await api.setInternalBcc({ emails })
      setEmails(out.emails)
      setSaved(out.emails)
      setNotice('Saved.')
    } catch (e) {
      setError(message(e, 'Could not save the BCC list'))
    } finally {
      setBusy(false)
    }
  }

  if (emails === null) return error ? <Alert severity="error">{error}</Alert> : null
  const dirty = JSON.stringify(emails) !== JSON.stringify(saved)
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Internal BCC</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Your staff copied in BCC on every client-facing email. Client contacts are never copied in BCC.
        </Typography>
        <Stack spacing={1.5}>
          {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
          {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
          <Autocomplete multiple options={staff.filter((s) => !emails.includes(s))} value={emails}
            onChange={(_e, next) => { setNotice(''); setEmails(next) }}
            renderInput={(params) => <TextField {...params} label="Staff" size="small" placeholder="Pick a colleague" />} />
          <div>
            <Button variant="contained" disabled={busy || !dirty} onClick={() => void save()}>Save BCC list</Button>
          </div>
        </Stack>
      </CardContent>
    </Card>
  )
}
