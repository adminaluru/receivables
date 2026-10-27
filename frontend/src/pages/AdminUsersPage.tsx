// Account management for admins and the owner. Only actions the signed-in role may perform
// are shown (auth/roles.ts mirrors backend/app/permissions.py); the server enforces every rule.
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, LinearProgress,
  Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography,
} from '@mui/material'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { AccountWithPassword, AccountListItem } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { can, ROLE_LABEL } from '../auth/roles'
import { PageHeader } from '../components/PageHeader'

type Kind = 'user' | 'admin'
const formatWhen = (iso: string) => new Date(iso).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })

/** A plain confirmation (deactivate, reactivate…). */
interface Pending {
  title: string
  body: string
  confirm: string
  danger?: boolean
  run: () => Promise<unknown>
  done: string
}

export function AdminUsersPage() {
  const { user: me } = useAuth()
  const [users, setUsers] = useState<AccountListItem[] | null>(null)
  const [admins, setAdmins] = useState<AccountListItem[] | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [createKind, setCreateKind] = useState<Kind | null>(null)
  const [editing, setEditing] = useState<AccountListItem | null>(null)
  const [deleting, setDeleting] = useState<AccountListItem | null>(null)
  const [issued, setIssued] = useState<{ title: string; result: AccountWithPassword } | null>(null)
  const [pending, setPending] = useState<Pending | null>(null)

  const load = useCallback(async () => {
    try {
      const [u, a] = await Promise.all([api.listUsers(), api.listAdmins()])
      setUsers(u)
      setAdmins(a)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load accounts')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  if (!me) return null
  const isOwner = me.role === 'owner'

  /** Reset password and deactivate / reactivate, for whichever the signed-in admin may do. */
  function accountActions(target: AccountListItem, size: 'small' | 'medium') {
    const name = target.full_name || target.email
    const ask = (p: Pending) => { setEditing(null); setPending(p) }
    return (
      <>
        {can(me!, 'reset_password', target) && (
          <Button size={size} onClick={() => ask({
            title: `Reset password for ${name}?`,
            body: `A new temporary password is generated and ${target.role === 'user' ? 'shown to you once' : 'emailed to them (admins\' passwords are never shown)'}. Their current password and sessions stop working; they must choose a new password at sign-in.`,
            confirm: 'Generate temporary password', run: () => resetPassword(target), done: '',
          })}>Reset password</Button>
        )}
        {can(me!, 'set_active', target) && (target.is_active ? (
          <Button size={size} color="error" onClick={() => ask({
            title: `Deactivate ${name}?`,
            body: 'They are signed out at once and can\'t sign in. Their history stays in reports, and you can reactivate them later.',
            confirm: 'Deactivate', danger: true, run: () => api.setUserActive(target.id, false), done: `${target.email} was deactivated.`,
          })}>Deactivate</Button>
        ) : (
          <Button size={size} onClick={() => ask({
            title: `Reactivate ${name}?`, body: 'They will be able to sign in again.',
            confirm: 'Reactivate', run: () => api.setUserActive(target.id, true), done: `${target.email} was reactivated.`,
          })}>Reactivate</Button>
        ))}
      </>
    )
  }

  async function resetPassword(target: AccountListItem) {
    setError('')
    try {
      const result = await api.resetUserPassword(target.id)
      setIssued({ title: `New temporary password for ${target.email}`, result })
      void load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not reset the password')
    }
  }

  function actionsFor(target: AccountListItem) {
    if (target.role === 'owner') {
      return <Typography variant="caption" color="text.secondary">Managed on the server only</Typography>
    }
    if (target.id === me!.id) return <Typography variant="caption" color="text.secondary">You</Typography>
    // A regular admin can't edit another admin's name or email: their Edit opens the account
    // actions (reset password, deactivate) instead of showing them on the row.
    const inDialog = target.role === 'admin' && !can(me!, 'edit', target)
    return (
      <Stack direction="row" spacing={0.5} sx={{ justifyContent: 'flex-end', flexWrap: 'wrap', rowGap: 0.5 }}>
        {target.role === 'user' && (
          <Button size="small" variant="outlined" component={RouterLink} to={`/admin/users/${target.id}`}>Open</Button>
        )}
        {(can(me!, 'edit', target) || inDialog) && <Button size="small" onClick={() => setEditing(target)}>Edit</Button>}
        {!inDialog && accountActions(target, 'small')}
        {can(me!, 'delete', target) && !target.is_active && (
          <Button size="small" color="error" variant="outlined" onClick={() => setDeleting(target)}>
            {target.role === 'admin' ? 'Remove' : 'Delete'}
          </Button>
        )}
      </Stack>
    )
  }

  return (
    <Stack spacing={2}>
      <PageHeader
        title="Accounts"
        subtitle={isOwner
          ? 'Users and admins. As owner you can also deactivate or remove admins and delete deactivated accounts.'
          : 'Create users and admins, edit details, reset passwords, and deactivate users.'}
        actions={<>
          <Button variant="outlined" onClick={() => setCreateKind('admin')}>Create admin</Button>
          <Button variant="contained" onClick={() => setCreateKind('user')}>Create user</Button>
        </>}
      />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}

      <AccountTable title="Users" accounts={users} empty="No users yet. Create the first one." actionsFor={actionsFor} />
      <AccountTable title="Admins" accounts={admins} empty="No admins." actionsFor={actionsFor} showRole />

      <CreateAccountDialog kind={createKind} onClose={() => setCreateKind(null)}
        onCreated={(result) => {
          const kind = createKind
          setCreateKind(null)
          setIssued({ title: `${kind === 'admin' ? 'Admin' : 'User'} ${result.user.email} created`, result })
          void load()
        }} />
      <EditAccountDialog account={editing} onClose={() => setEditing(null)}
        canEditName={editing !== null && can(me, 'edit_name', editing)}
        canEditEmail={editing !== null && can(me, 'edit', editing)}
        actions={editing && editing.role === 'admin' && !can(me, 'edit', editing) ? accountActions(editing, 'medium') : null}
        onSaved={(u) => { setEditing(null); setNotice(`Saved ${u.email}.`); void load() }} />
      <DeleteAccountDialog account={deleting} onClose={() => setDeleting(null)}
        onDeleted={(email) => { setDeleting(null); setNotice(`${email} and all their data were permanently deleted.`); void load() }} />
      <TemporaryPasswordDialog issued={issued} onClose={() => setIssued(null)} />
      <ConfirmDialog pending={pending} onClose={() => setPending(null)}
        onDone={(msg) => { setPending(null); if (msg) setNotice(msg); void load() }} />
    </Stack>
  )
}

function AccountTable({ title, accounts, empty, actionsFor, showRole = false }: {
  title: string; accounts: AccountListItem[] | null; empty: string; actionsFor: (u: AccountListItem) => ReactNode; showRole?: boolean
}) {
  return (
    <Card>
      <CardContent sx={{ pb: 0 }}>
        <Typography variant="subtitle1">{title}</Typography>
      </CardContent>
      {!accounts ? <LinearProgress /> : accounts.length === 0 ? (
        <Typography color="text.secondary" sx={{ p: 2.5 }}>{empty}</Typography>
      ) : (
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Name</TableCell>
                <TableCell>Email</TableCell>
                {showRole && <TableCell>Role</TableCell>}
                <TableCell>Status</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {accounts.map((u) => (
                <TableRow key={u.id} hover>
                  <TableCell>{u.full_name || '—'}</TableCell>
                  <TableCell>{u.email}</TableCell>
                  {showRole && (
                    <TableCell>
                      <Chip size="small" label={ROLE_LABEL[u.role]} color={u.role === 'owner' ? 'primary' : 'default'}
                        variant={u.role === 'owner' ? 'filled' : 'outlined'} />
                    </TableCell>
                  )}
                  <TableCell>
                    <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', rowGap: 0.5 }}>
                      {/* null = not shown to you (the owner's status, for regular admins) */}
                      {u.is_active !== null && (
                        <Chip size="small" variant="outlined" label={u.is_active ? 'Active' : 'Deactivated'}
                          color={u.is_active ? 'success' : 'default'} />
                      )}
                      {u.temp_password_expires_at ? (
                        <Chip size="small" variant="outlined" color="warning"
                          label={`Temp password · expires ${formatWhen(u.temp_password_expires_at)}`} />
                      ) : u.must_change_password && <Chip size="small" variant="outlined" label="Must change password" />}
                    </Stack>
                  </TableCell>
                  <TableCell align="right">{actionsFor(u)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
    </Card>
  )
}

function CreateAccountDialog({ kind, onClose, onCreated }: {
  kind: Kind | null; onClose: () => void; onCreated: (result: AccountWithPassword) => void
}) {
  const [email, setEmail] = useState('')
  const [firstName, setFirstName] = useState('')
  const [lastName, setLastName] = useState('')
  const [employeeCode, setEmployeeCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const body = { email, first_name: firstName, last_name: lastName, employee_code: employeeCode }
      const result = kind === 'admin' ? await api.createAdmin(body) : await api.createUser(body)
      setEmail(''); setFirstName(''); setLastName(''); setEmployeeCode('')
      onCreated(result)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create the account')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={kind !== null} onClose={onClose} fullWidth maxWidth="xs">
      <form onSubmit={submit}>
        <DialogTitle>Create {kind === 'admin' ? 'admin' : 'user'}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            {kind === 'admin' && (
              <Alert severity="info">Admins can manage users and approve timesheets. The owner is notified of every new admin.</Alert>
            )}
            <Stack direction="row" spacing={2}>
              <TextField label="First name" required fullWidth value={firstName} onChange={(e) => setFirstName(e.target.value)}
                slotProps={{ htmlInput: { maxLength: 120 } }} />
              <TextField label="Last name" required fullWidth value={lastName} onChange={(e) => setLastName(e.target.value)}
                slotProps={{ htmlInput: { maxLength: 120 } }} />
            </Stack>
            <TextField label="Employee ID" required={kind === 'user'} value={employeeCode}
              onChange={(e) => setEmployeeCode(e.target.value)} slotProps={{ htmlInput: { maxLength: 50 } }}
              helperText={kind === 'user' ? 'Must be unique.' : 'Optional for admins.'} />
            <TextField label="Email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            <Typography variant="caption" color="text.secondary">
              A temporary password is generated for you and shown once. It expires, and they must replace it at first sign-in.
            </Typography>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={busy}>Create</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

/** Shows a system-generated temporary password ONCE. It can't be retrieved after closing.
 *  An admin's password is emailed to them instead; then this only says where it went. */
function TemporaryPasswordDialog({ issued, onClose }: { issued: { title: string; result: AccountWithPassword } | null; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  const password = issued?.result.temporary_password ?? ''
  const emailedTo = issued?.result.emailed_to ?? null

  async function copy() {
    try {
      await navigator.clipboard.writeText(password)
      setCopied(true)
    } catch {
      setCopied(false) // clipboard blocked: the password is still on screen to copy by hand
    }
  }

  return (
    <Dialog open={issued !== null} onClose={() => { setCopied(false); onClose() }} fullWidth maxWidth="sm">
      <DialogTitle>{issued?.title}</DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          {emailedTo ? (
            <Alert severity="success">
              A temporary password was emailed to <strong>{emailedTo}</strong>. Admins' passwords are never shown on screen.
            </Alert>
          ) : (
            <>
              <Alert severity="warning">
                This temporary password is shown <strong>only now</strong>. Share it securely; it can't be shown again.
              </Alert>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, p: 1.5, borderRadius: 2, bgcolor: 'grey.100' }}>
                <Typography sx={{ fontFamily: 'ui-monospace, Consolas, monospace', fontSize: '1.3rem', letterSpacing: '0.05em', flexGrow: 1 }}>
                  {password}
                </Typography>
                <Tooltip title={copied ? 'Copied' : 'Copy'}>
                  <IconButton onClick={copy} aria-label="Copy temporary password"><ContentCopyIcon /></IconButton>
                </Tooltip>
              </Box>
            </>
          )}
          {issued && (
            <Typography variant="body2" color="text.secondary">
              For {issued.result.user.email}. Expires {formatWhen(issued.result.expires_at)}. They must choose their own
              password when they first sign in with it.
            </Typography>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button variant="contained" onClick={() => { setCopied(false); onClose() }}>Done</Button>
      </DialogActions>
    </Dialog>
  )
}

function EditAccountDialog({ account, canEditName, canEditEmail, actions, onClose, onSaved }: {
  account: AccountListItem | null
  /** A regular admin may rename another admin but not change their email (owner only). */
  canEditName: boolean
  canEditEmail: boolean
  /** Account actions (reset password, deactivate) shown in the dialog. */
  actions: ReactNode
  onClose: () => void
  onSaved: (u: AccountListItem) => void
}) {
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loadedFor, setLoadedFor] = useState<number | null>(null)

  if (account && loadedFor !== account.id) {  // reset the form when a different account is opened
    setLoadedFor(account.id)
    setEmail(account.email)
    setName(account.full_name)
    setError('')
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!account) return
    setError('')
    setBusy(true)
    try {
      const changes: { email?: string; full_name?: string } = {}
      if (email.trim().toLowerCase() !== account.email) changes.email = email
      if (name.trim() !== account.full_name) changes.full_name = name
      onSaved(await api.updateAccount(account.id, changes))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={account !== null} onClose={() => { setLoadedFor(null); onClose() }} fullWidth maxWidth="xs">
      <form onSubmit={submit}>
        <DialogTitle>Edit {account?.role === 'admin' ? 'admin' : 'user'}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <TextField label="Full name" value={name} onChange={(e) => setName(e.target.value)}
              disabled={!canEditName}
              helperText={canEditName && !canEditEmail ? "The owner is emailed when you change an admin's name." : undefined} />
            <TextField label="Email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
              disabled={!canEditEmail}
              helperText={canEditEmail
                ? 'They sign in with this email. Stored in lowercase.'
                : "Only the owner can change an admin's email."} />
            {actions && (
              <div>
                <Typography variant="subtitle2" gutterBottom>Account</Typography>
                <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', rowGap: 1 }}>{actions}</Stack>
              </div>
            )}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => { setLoadedFor(null); onClose() }}>{canEditName ? 'Cancel' : 'Close'}</Button>
          {canEditName && <Button type="submit" variant="contained" disabled={busy}>Save</Button>}
        </DialogActions>
      </form>
    </Dialog>
  )
}

/** Permanent deletion: owner only, deactivated accounts only, email typed to confirm. */
function DeleteAccountDialog({ account, onClose, onDeleted }: { account: AccountListItem | null; onClose: () => void; onDeleted: (email: string) => void }) {
  const [typed, setTyped] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const matches = account !== null && typed.trim().toLowerCase() === account.email

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!account || !matches) return
    setError('')
    setBusy(true)
    try {
      await api.deleteAccount(account.id, typed)
      setTyped('')
      onDeleted(account.email)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete')
    } finally {
      setBusy(false)
    }
  }

  const close = () => { setTyped(''); setError(''); onClose() }
  return (
    <Dialog open={account !== null} onClose={close} fullWidth maxWidth="sm">
      <form onSubmit={submit}>
        <DialogTitle>Permanently delete {account?.email}?</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <Alert severity="error">
              This removes the account and <strong>all of its data</strong>: receipts, timesheets, attached files and uploaded
              photos. It can't be undone. The audit trail keeps a record that it happened.
            </Alert>
            <TextField label={`Type ${account?.email ?? ''} to confirm`} value={typed} autoFocus
              onChange={(e) => setTyped(e.target.value)} />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>Cancel</Button>
          <Button type="submit" variant="contained" color="error" disabled={!matches || busy}>Delete permanently</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

function ConfirmDialog({ pending, onClose, onDone }: { pending: Pending | null; onClose: () => void; onDone: (msg: string) => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function run() {
    if (!pending) return
    setError('')
    setBusy(true)
    try {
      await pending.run()
      onDone(pending.done)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={pending !== null} onClose={() => { setError(''); onClose() }} fullWidth maxWidth="xs">
      <DialogTitle>{pending?.title}</DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          {error && <Alert severity="error">{error}</Alert>}
          <Typography>{pending?.body}</Typography>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={() => { setError(''); onClose() }}>Cancel</Button>
        <Button variant="contained" color={pending?.danger ? 'error' : 'primary'} disabled={busy} onClick={() => void run()}>
          {pending?.confirm}
        </Button>
      </DialogActions>
    </Dialog>
  )
}
