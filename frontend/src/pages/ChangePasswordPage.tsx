import { useState } from 'react'
import type { FormEvent } from 'react'
import { Alert, Button, Stack, TextField, Typography } from '@mui/material'
import { Navigate, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { homeFor } from '../auth/roles'
import { AuthShell } from '../components/AuthShell'

export function ChangePasswordPage() {
  const { user, loading, refresh, logout } = useAuth()
  const navigate = useNavigate()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  if (loading) return null
  if (!user) return <Navigate to="/signin" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (next !== confirm) return setError('New passwords do not match')
    if (next.length < 8) return setError('Use at least 8 characters')
    setBusy(true)
    setError('')
    try {
      await api.changePassword(current, next)
      await refresh()
      navigate(homeFor(user!.role), { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not change password')
    } finally {
      setBusy(false)
    }
  }

  const temporary = user.temp_password_expires_at !== null
  const forced = user.must_change_password
  const subtitle = temporary
    ? 'You signed in with a temporary password. Choose your own to continue.'
    : forced
      ? 'An administrator has asked you to choose a new password before continuing.'
      : undefined

  return (
    <AuthShell title={forced ? 'Set a new password' : 'Change your password'} subtitle={subtitle}>
      <Stack component="form" spacing={2} onSubmit={submit}>
        {error && <Alert severity="error">{error}</Alert>}
        <Typography variant="caption" color="text.secondary">
          Changing your password signs you out on your other devices; this one stays signed in.
        </Typography>
        <TextField label={temporary ? 'Temporary password' : 'Current password'} type="password" autoComplete="current-password"
          value={current} onChange={(e) => setCurrent(e.target.value)} required />
        <TextField label="New password" type="password" autoComplete="new-password" helperText="At least 8 characters"
          value={next} onChange={(e) => setNext(e.target.value)} required />
        <TextField label="Confirm new password" type="password" autoComplete="new-password"
          value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
        <Button type="submit" variant="contained" size="large" disabled={busy}>Save password</Button>
        {forced
          ? <Button onClick={logout}>Sign out</Button>
          : <Button onClick={() => navigate(-1)}>Cancel</Button>}
      </Stack>
    </AuthShell>
  )
}
