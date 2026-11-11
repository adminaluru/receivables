// The platform admin page (P7-06a, D-26): sign-in (password AND authenticator code), the Companies
// list with each company's monthly AI limit, Add a company, and health tiles. Nothing here opens a
// company's records: the server sends only names, owners, counts and totals.
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, AppBar, Box, Button, Chip, CircularProgress, Container, Dialog, DialogActions, DialogContent,
  DialogTitle, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField,
  Toolbar, Typography,
} from '@mui/material'
import { Brand } from '../components/Brand'
import { APP_NAME } from '../brand'
import { PlatformError, platformApi, whenSignedOut } from './api'
import type { Added, CompanyRow, Health, PlatformAdmin } from './api'

const REFRESH_MS = 60_000

function money(cents: number | null): string {
  if (cents === null) return 'no limit'
  return `$${(cents / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function message(err: unknown): string {
  return err instanceof PlatformError ? err.message : 'Something went wrong. Try again.'
}

// ---------------------------------------------------------------- sign-in
function SignIn({ ended, onSignedIn }: { ended: boolean; onSignedIn: (admin: PlatformAdmin) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSignedIn(await platformApi.signIn(email, password, code))
    } catch (err) {
      setError(message(err))
      setCode('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', placeItems: 'center', bgcolor: '#0B1D26', px: 2 }}>
      <Paper component="form" onSubmit={submit} sx={{ p: 4, width: '100%', maxWidth: 400 }}>
        <Stack spacing={2.5}>
          <Box>
            <Brand size={26} />
            <Typography variant="h6" sx={{ mt: 2 }}>Platform sign-in</Typography>
            <Typography variant="body2" color="text.secondary">
              For the {APP_NAME} platform team only. You need your password and the code from your
              authenticator app.
            </Typography>
          </Box>
          {ended && !error && <Alert severity="info">Your session has ended. Sign in again.</Alert>}
          {error && <Alert severity="error">{error}</Alert>}
          <TextField label="Email" type="email" autoComplete="username" value={email} required autoFocus
            onChange={(e) => setEmail(e.target.value)} />
          <TextField label="Password" type="password" autoComplete="current-password" value={password} required
            onChange={(e) => setPassword(e.target.value)} />
          <TextField label="Authenticator code" value={code} required autoComplete="one-time-code"
            slotProps={{ htmlInput: { inputMode: 'numeric', pattern: '[0-9 ]{6,7}', maxLength: 7 } }}
            helperText="The 6-digit code your authenticator app shows now"
            onChange={(e) => setCode(e.target.value)} />
          <Button type="submit" variant="contained" size="large" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </Button>
          <Typography variant="caption" color="text.secondary">
            Lost your phone or locked out? There is no reset by email: the platform owner restores access from the
            server.
          </Typography>
        </Stack>
      </Paper>
    </Box>
  )
}

// ---------------------------------------------------------------- health tiles
function Tile({ label, value, warn = false }: { label: string; value: string | number; warn?: boolean }) {
  return (
    <Paper variant="outlined" sx={{ p: 2, flex: '1 1 160px', borderColor: warn ? 'warning.main' : undefined }}>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography variant="h5" sx={{ fontFamily: '"JetBrains Mono", monospace' }}>{value}</Typography>
    </Paper>
  )
}

function HealthTiles({ health }: { health: Health | null }) {
  if (!health) return null
  return (
    <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 2 }}>
      <Tile label="Companies active" value={health.companies_active} />
      <Tile label="Companies suspended" value={health.companies_suspended} />
      <Tile label="Agent runs, last 24 h" value={health.runs_24h} />
      <Tile label="Failed runs, last 24 h" value={health.runs_failed_24h} warn={health.runs_failed_24h > 0} />
      <Tile label="Agent jobs waiting" value={health.jobs_waiting} />
      <Tile label="Emails waiting" value={health.emails_waiting} />
      <Tile label="Emails given up, 7 days" value={health.emails_given_up_7d} warn={health.emails_given_up_7d > 0} />
      <Tile label="Agents switch" value={health.agents_off ? 'OFF' : 'on'} warn={health.agents_off} />
      <Tile label="Runner" value={health.runner_paused ? 'paused' : 'running'} warn={health.runner_paused} />
    </Stack>
  )
}

// ---------------------------------------------------------------- dialogs
function slugFrom(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60)
}

function AddCompanyDialog({ open, onClose, onAdded }: {
  open: boolean; onClose: () => void; onAdded: (added: Added, name: string) => void
}) {
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      {open && <AddCompanyForm onClose={onClose} onAdded={onAdded} />}
    </Dialog>
  )
}

/** Mounted afresh each time the dialog opens, so it always starts empty. */
function AddCompanyForm({ onClose, onAdded }: { onClose: () => void; onAdded: (added: Added, name: string) => void }) {
  const [name, setName] = useState('')
  const [slug, setSlug] = useState('')
  const [slugTouched, setSlugTouched] = useState(false)
  const [ownerEmail, setOwnerEmail] = useState('')
  const [ownerName, setOwnerName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onAdded(await platformApi.addCompany({ name, slug, owner_email: ownerEmail, owner_name: ownerName }), name)
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit}>
        <DialogTitle>Add a company</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <TextField label="Company name" value={name} required autoFocus
              onChange={(e) => { setName(e.target.value); if (!slugTouched) setSlug(slugFrom(e.target.value)) }} />
            <TextField label="Short name" value={slug} required helperText="Lowercase letters, digits and hyphens, e.g. acme-inc"
              onChange={(e) => { setSlug(e.target.value); setSlugTouched(true) }} />
            <TextField label="Owner's email" type="email" value={ownerEmail} required
              onChange={(e) => setOwnerEmail(e.target.value)} />
            <TextField label="Owner's name" value={ownerName} onChange={(e) => setOwnerName(e.target.value)} />
            <Typography variant="body2" color="text.secondary">
              The owner gets an email with a temporary password and chooses their own at first sign-in. You never see
              the password.
            </Typography>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Creating…' : 'Create company'}</Button>
        </DialogActions>
    </form>
  )
}

function AiLimitDialog({ company, onClose, onSaved }: {
  company: CompanyRow | null; onClose: () => void; onSaved: (row: CompanyRow) => void
}) {
  return (
    <Dialog open={company !== null} onClose={onClose} fullWidth maxWidth="xs">
      {company && <AiLimitForm key={company.id} company={company} onClose={onClose} onSaved={onSaved} />}
    </Dialog>
  )
}

function AiLimitForm({ company, onClose, onSaved }: {
  company: CompanyRow; onClose: () => void; onSaved: (row: CompanyRow) => void
}) {
  const [dollars, setDollars] = useState(
    company.ai_limit_is_default || company.ai_limit_cents === null ? '' : String(company.ai_limit_cents / 100))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSaved(await platformApi.setAiLimit(company.id, dollars))
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save}>
        <DialogTitle>Monthly AI limit: {company.name}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <TextField label="Limit in US dollars" value={dollars} autoFocus
              helperText="Leave blank for this environment's default"
              onChange={(e) => setDollars(e.target.value)} />
            <Typography variant="body2" color="text.secondary">
              At the limit the company's agents stop until next month; the owner is emailed at 80% and 100%.
            </Typography>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={busy}>Save</Button>
        </DialogActions>
    </form>
  )
}

// ---------------------------------------------------------------- the signed-in page
function Dashboard({ admin, onSignOut }: { admin: PlatformAdmin; onSignOut: () => void }) {
  const [companies, setCompanies] = useState<CompanyRow[] | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [adding, setAdding] = useState(false)
  const [limitFor, setLimitFor] = useState<CompanyRow | null>(null)

  const loadCompanies = useCallback(() => {
    platformApi.companies().then(setCompanies).catch((err: unknown) => setError(message(err)))
  }, [])

  useEffect(() => {
    loadCompanies()
    void platformApi.health(false).then(setHealth).catch(() => {})
    // Automatic refresh: marked as background, so it never keeps an idle session alive.
    const timer = window.setInterval(() => { void platformApi.health(true).then(setHealth).catch(() => {}) }, REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [loadCompanies])

  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
      <AppBar position="static" elevation={0} sx={{ bgcolor: '#0B1D26' }}>
        <Toolbar sx={{ gap: 2 }}>
          <Brand size={22} inverse />
          <Typography variant="subtitle1" sx={{ flexGrow: 1, opacity: 0.8 }}>Platform</Typography>
          <Typography variant="body2" sx={{ display: { xs: 'none', sm: 'block' } }}>{admin.email}</Typography>
          <Button color="inherit" onClick={onSignOut}>Sign out</Button>
        </Toolbar>
      </AppBar>
      <Container maxWidth="lg" sx={{ py: 4 }}>
        <Stack spacing={4}>
          <HealthTiles health={health} />
          {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
          {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
          <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
            <Typography variant="h5">Companies</Typography>
            <Button variant="contained" onClick={() => setAdding(true)}>Add a company</Button>
          </Stack>
          {companies === null ? <CircularProgress /> : (
            <TableContainer component={Paper} variant="outlined">
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Company</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Owner</TableCell>
                    <TableCell align="right">Admins</TableCell>
                    <TableCell align="right">Employees</TableCell>
                    <TableCell align="right">AI this month</TableCell>
                    <TableCell>Agents</TableCell>
                    <TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {companies.map((c) => (
                    <TableRow key={c.id}>
                      <TableCell>
                        <Typography variant="body2" sx={{ fontWeight: 600 }}>{c.name}</Typography>
                        <Typography variant="caption" color="text.secondary">{c.slug}</Typography>
                      </TableCell>
                      <TableCell>
                        <Chip size="small" label={c.status} color={c.status === 'active' ? 'success' : 'default'} />
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2">{c.owner_name || '—'}</Typography>
                        <Typography variant="caption" color="text.secondary">{c.owner_email || 'no owner'}</Typography>
                      </TableCell>
                      <TableCell align="right">{c.admins}</TableCell>
                      <TableCell align="right">{c.employees}</TableCell>
                      <TableCell align="right">
                        <Typography variant="body2">{money(c.ai_spent_cents)} of {money(c.ai_limit_cents)}</Typography>
                        {c.ai_limit_is_default && <Typography variant="caption" color="text.secondary">default limit</Typography>}
                      </TableCell>
                      <TableCell>
                        {c.agents_stopped ? <Chip size="small" color="warning" label="all stopped" />
                          : c.agents_stopped_count > 0 ? <Chip size="small" color="warning" label={`${c.agents_stopped_count} stopped`} />
                            : <Typography variant="body2" color="text.secondary">running</Typography>}
                      </TableCell>
                      <TableCell align="right">
                        <Button size="small" onClick={() => setLimitFor(c)}>AI limit</Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Stack>
      </Container>
      <AddCompanyDialog open={adding} onClose={() => setAdding(false)}
        onAdded={(added, name) => {
          setAdding(false)
          setNotice(`${name} is created. ${added.email_queued
            ? `The owner's temporary password is being emailed to ${added.owner_email} (within a minute).`
            : 'The email could not be queued: check the email settings.'}`)
          loadCompanies()
        }} />
      <AiLimitDialog company={limitFor} onClose={() => setLimitFor(null)}
        onSaved={(row) => {
          setLimitFor(null)
          setCompanies((rows) => rows?.map((r) => (r.id === row.id ? row : r)) ?? null)
          setNotice(`${row.name}'s monthly AI limit is now ${money(row.ai_limit_cents)}${row.ai_limit_is_default ? ' (the default)' : ''}.`)
        }} />
    </Box>
  )
}

export function PlatformApp() {
  const [admin, setAdmin] = useState<PlatformAdmin | null | undefined>(undefined)
  const [ended, setEnded] = useState(false)

  useEffect(() => {
    // Only after the first check: arriving signed out is not "your session has ended".
    platformApi.me().then(setAdmin).catch(() => setAdmin(null))
      .finally(() => whenSignedOut(() => { setAdmin(null); setEnded(true) }))
  }, [])

  if (admin === undefined) {
    return <Box sx={{ minHeight: '100vh', display: 'grid', placeItems: 'center' }}><CircularProgress /></Box>
  }
  if (admin === null) {
    return <SignIn ended={ended} onSignedIn={(a) => { setEnded(false); setAdmin(a) }} />
  }
  return (
    <Dashboard admin={admin} onSignOut={() => {
      void platformApi.signOut().finally(() => { setEnded(false); setAdmin(null) })
    }} />
  )
}
