// Sign in at /signin. Uses the existing sign-in exactly as before (email + password, session ends
// when the tab closes). "Forgot password?" explains that a company admin resets passwords; there
// is no self-service reset yet. In the demo the link is gone: its accounts are shared and keep their
// password, and only the company owner's and the demo employee's accounts sign in.
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Alert, Box, Button, Link, Stack, TextField, Typography } from '@mui/material'
import { Navigate, useNavigate } from 'react-router-dom'
import { useMeta } from '../api/useMeta'
import { useAuth } from '../auth/useAuth'
import { homeFor } from '../auth/roles'
import { APP_NAME } from '../brand'
import { AuthShell } from '../components/AuthShell'

export function SignInPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [forgotOpen, setForgotOpen] = useState(false)
  const demo = useMeta()?.demo ?? false

  if (user) return <Navigate to={homeFor(user.role)} replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const me = await login(email, password)
      navigate(me.must_change_password ? '/change-password' : homeFor(me.role), { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign-in failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell title="Sign in" subtitle={`Welcome back to ${APP_NAME}.`}
      footer={demo ? undefined : (
        <Typography color="text.secondary">
          New to {APP_NAME}? <Link href="/#contact">Book a demo</Link>
        </Typography>
      )}>
      <Stack component="form" spacing={2.25} onSubmit={submit}>
        {error && <Alert severity="error" role="alert">{error}</Alert>}
        <TextField label="Work email" type="email" autoComplete="username" value={email}
          onChange={(e) => setEmail(e.target.value)} required autoFocus />
        <TextField label="Password" type="password" autoComplete="current-password" value={password}
          onChange={(e) => setPassword(e.target.value)} required />
        {demo ? (
          <Alert severity="info">This is the demo: sign in with the owner's or the employee's account you were given.</Alert>
        ) : (
          <Box>
            <Link component="button" type="button" variant="body2" onClick={() => setForgotOpen((o) => !o)}
              sx={{ minHeight: 44 }}
              aria-expanded={forgotOpen} aria-controls="forgot-password-help">
              Forgot password?
            </Link>
            {forgotOpen && (
              <Alert id="forgot-password-help" severity="info" sx={{ mt: 1.25 }}>
                Ask your company admin to reset it. They'll give you a temporary password to sign in with.
              </Alert>
            )}
          </Box>
        )}
        <Button type="submit" variant="contained" size="large" disabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </Button>
      </Stack>
    </AuthShell>
  )
}
