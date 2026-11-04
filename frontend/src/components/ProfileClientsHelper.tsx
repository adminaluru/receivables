// The one-time helper (Phase 3 Step 3): turns the client name, project, manager and dates on the
// employee profiles into clients, contacts and assignments. Preview first (nothing is saved), then
// an admin confirms; the server audits it. Afterwards the profile client fields are read-only.
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, LinearProgress, Stack, Table, TableBody, TableCell, TableHead, TableRow,
  Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { ProfileClientsPreview } from '../api/types'
import { formatDay } from '../utils/format'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)
const fullDate = (iso: string) => formatDay(iso, { month: 'short', day: 'numeric', year: 'numeric' })

function Section({ title, count, children }: { title: string, count: number, children: ReactNode }) {
  return (
    <Box>
      <Typography variant="subtitle2" gutterBottom>{title} ({count})</Typography>
      {count === 0 ? <Typography variant="body2" color="text.secondary">None.</Typography> : children}
    </Box>
  )
}

export function ProfileClientsHelper({ onConverted }: { onConverted: () => void }) {
  const [preview, setPreview] = useState<ProfileClientsPreview | null>(null)
  const [showing, setShowing] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  async function load() {
    setError('')
    try {
      setPreview(await api.previewProfileClients())
    } catch (e) {
      setError(message(e, 'Could not preview the conversion'))
    }
  }
  useEffect(() => { void load() }, [])

  async function confirm() {
    if (!preview) return
    setBusy(true)
    setError('')
    try {
      const r = await api.confirmProfileClients(preview.preview_token)
      setNotice(`Done: ${r.parties_created} clients, ${r.contacts_created} contacts and ${r.assignments_created} assignments `
        + `created${r.contacts_marked_can_approve ? `; ${r.contacts_marked_can_approve} contacts marked can approve` : ''}. `
        + 'Profile client details now come from the assignments.')
      setShowing(false)
      await load()
      onConverted()
    } catch (e) {
      setError(message(e, 'Could not convert the profiles'))
    } finally {
      setBusy(false)
    }
  }

  if (!preview) return error ? <Alert severity="error">{error}</Alert> : null
  if (preview.converted_at) {
    return notice
      ? <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>
      : null
  }
  const total = preview.parties.filter((p) => p.new).length + preview.contacts.length + preview.assignments.length
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Profile client details</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Employee profiles still hold their client, project and client manager as text. Convert them once into
          clients, contacts and assignments; afterwards those profile fields are read-only and come from the assignment.
        </Typography>
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
        {!showing && (
          <Button variant="outlined" onClick={() => { setShowing(true); void load() }}>Preview the conversion</Button>
        )}
        {showing && (
          <Stack spacing={2}>
            {busy && <LinearProgress />}
            <Alert severity="info">Preview only: nothing has been saved. Check it, then confirm.</Alert>
            <Section title="Clients" count={preview.parties.length}>
              <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
                {preview.parties.map((p) => (
                  <Chip key={p.name} label={`${p.name}${p.new ? ' (new)' : ' (exists)'}`} color={p.new ? 'primary' : 'default'} />
                ))}
              </Stack>
              {preview.parties.filter((p) => p.looks_like.length > 0).map((p) => (
                <Alert key={p.name} severity="warning" sx={{ mt: 1 }}>
                  {p.name} looks like {p.looks_like.join(' or ')}, which already exists. If it is the same client,
                  correct the name on the employee profile first: only an exact name is merged.
                </Alert>
              ))}
            </Section>
            <Section title="Contacts that can approve" count={preview.contacts.length}>
              <Table size="small">
                <TableHead>
                  <TableRow><TableCell>Name</TableCell><TableCell>Email</TableCell><TableCell>Client</TableCell><TableCell /></TableRow>
                </TableHead>
                <TableBody>
                  {preview.contacts.map((c) => (
                    <TableRow key={`${c.party_name}-${c.email ?? c.name}`}>
                      <TableCell>{c.name}</TableCell>
                      <TableCell>{c.email ?? <Chip size="small" color="warning" variant="outlined" label="Needs an email" />}</TableCell>
                      <TableCell>{c.party_name}</TableCell>
                      <TableCell>{c.new ? 'New' : 'Existing: marked can approve'}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Section>
            <Section title="Assignments" count={preview.assignments.length}>
              <Table size="small">
                <TableHead>
                  <TableRow><TableCell>Person</TableCell><TableCell>Client</TableCell><TableCell>Dates</TableCell><TableCell>Project</TableCell></TableRow>
                </TableHead>
                <TableBody>
                  {preview.assignments.map((a) => (
                    <TableRow key={`${a.user_id}-${a.party_name}`}>
                      <TableCell>{a.user_name}</TableCell>
                      <TableCell>{a.party_name}</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        {fullDate(a.start_date)} – {a.end_date ? fullDate(a.end_date) : 'ongoing'}
                      </TableCell>
                      <TableCell>{a.project_name || '—'}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <Typography variant="caption" color="text.secondary">
                Engagement type is left “not set” for you to fill in on each new assignment.
              </Typography>
            </Section>
            {preview.skipped.length > 0 && (
              <Alert severity="warning">
                Not converted: {preview.skipped.map((s) => `${s.user_name} (${s.reason})`).join('; ')}.
              </Alert>
            )}
            <Stack direction="row" spacing={1.5}>
              <Button variant="contained" disabled={busy} onClick={() => void confirm()}>
                {total ? 'Confirm and convert' : 'Confirm (nothing to create)'}
              </Button>
              <Button disabled={busy} onClick={() => setShowing(false)}>Cancel</Button>
            </Stack>
            <Typography variant="caption" color="text.secondary">
              Runs once and is recorded in the audit log.
            </Typography>
          </Stack>
        )}
      </CardContent>
    </Card>
  )
}
