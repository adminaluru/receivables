import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Button, Card, Chip, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress, Stack,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { UserOut } from '../api/types'
import { PageHeader } from '../components/PageHeader'

export function AdminUsersPage() {
  const [users, setUsers] = useState<UserOut[] | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const [resetFor, setResetFor] = useState<UserOut | null>(null)

  const load = useCallback(async () => {
    try {
      setUsers(await api.listUsers())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load users')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  async function toggleActive(u: UserOut) {
    try {
      await api.setUserActive(u.id, !u.is_active)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Update failed')
    }
  }

  return (
    <Stack spacing={2}>
      <PageHeader
        title="Users"
        subtitle="Create accounts, reset passwords, and open a user's spend and timesheets."
        actions={<Button variant="contained" onClick={() => setCreateOpen(true)}>Create user</Button>}
      />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
      <Card variant="outlined">
        {!users ? <LinearProgress /> : users.length === 0 ? (
          <Typography color="text.secondary" sx={{ p: 2 }}>No users yet. Create the first one.</Typography>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Name</TableCell>
                  <TableCell>Email</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {users.map((u) => (
                  <TableRow key={u.id} hover>
                    <TableCell>{u.full_name || '—'}</TableCell>
                    <TableCell>{u.email}</TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={0.5}>
                        <Chip size="small" variant="outlined" label={u.is_active ? 'Active' : 'Disabled'}
                          color={u.is_active ? 'success' : 'default'} />
                        {u.must_change_password && <Chip size="small" variant="outlined" label="Temp password" />}
                      </Stack>
                    </TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                      <Button size="small" variant="outlined" component={RouterLink} to={`/admin/users/${u.id}`}>
                        Open
                      </Button>
                      <Button size="small" onClick={() => setResetFor(u)}>Reset password</Button>
                      <Button size="small" color={u.is_active ? 'error' : 'primary'} onClick={() => toggleActive(u)}>
                        {u.is_active ? 'Disable' : 'Enable'}
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Card>

      <CreateUserDialog open={createOpen} onClose={() => setCreateOpen(false)}
        onCreated={(u) => { setCreateOpen(false); setNotice(`Created ${u.email}. Share the temporary password with them securely.`); void load() }} />
      <ResetPasswordDialog user={resetFor} onClose={() => setResetFor(null)}
        onDone={(u) => { setResetFor(null); setNotice(`Password reset for ${u.email}. They must change it at next sign-in.`); void load() }} />
    </Stack>
  )
}

function CreateUserDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (u: UserOut) => void }) {
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    try {
      const u = await api.createUser(email, name, password)
      setEmail(''); setName(''); setPassword('')
      onCreated(u)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create user')
    }
  }

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs">
      <form onSubmit={submit}>
        <DialogTitle>Create user</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <TextField label="Full name" value={name} onChange={(e) => setName(e.target.value)} />
            <TextField label="Email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            <TextField label="Temporary password" required value={password} helperText="At least 8 characters; the user must change it"
              onChange={(e) => setPassword(e.target.value)} />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained">Create</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

function ResetPasswordDialog({ user, onClose, onDone }: { user: UserOut | null; onClose: () => void; onDone: (u: UserOut) => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!user) return
    setError('')
    try {
      const u = await api.resetUserPassword(user.id, password)
      setPassword('')
      onDone(u)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reset password')
    }
  }

  return (
    <Dialog open={user !== null} onClose={onClose} fullWidth maxWidth="xs">
      <form onSubmit={submit}>
        <DialogTitle>Reset password — {user?.email}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <TextField label="New temporary password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained">Reset</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}
