// Super admin: choose which admins are emailed when an employee submits a timesheet or expenses,
// or requests an advance.
// Each switch saves at once; changes are recorded in the audit trail.
import { useEffect, useState } from 'react'
import {
  Alert, Card, Chip, LinearProgress, Stack, Switch, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  Typography,
} from '@mui/material'
import { Navigate } from 'react-router-dom'
import { api } from '../api/client'
import type { NotificationSettingOut, NotificationSettings } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { ROLE_LABEL } from '../auth/roles'
import { PageHeader } from '../components/PageHeader'

type Kind = 'notify_timesheets' | 'notify_expenses' | 'notify_advances'

export function AdminNotificationsPage() {
  const { user } = useAuth()
  const [settings, setSettings] = useState<NotificationSettings | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState<string | null>(null)

  useEffect(() => {
    if (user?.role !== 'super_admin') return
    api.notificationSettings().then(setSettings).catch((e) => setError(e instanceof Error ? e.message : 'Could not load settings'))
  }, [user?.role])

  if (user && user.role !== 'super_admin') return <Navigate to="/admin" replace />

  async function toggle(admin: NotificationSettingOut, kind: Kind) {
    const next = { ...admin, [kind]: !admin[kind] }
    setSaving(`${admin.id}-${kind}`)
    setError('')
    try {
      const saved = await api.setNotifications(admin.id, {
        notify_timesheets: next.notify_timesheets, notify_expenses: next.notify_expenses, notify_advances: next.notify_advances,
      })
      setSettings((s) => s && { ...s, admins: s.admins.map((a) => (a.id === saved.id ? saved : a)) })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the setting')
    } finally {
      setSaving(null)
    }
  }

  const sw = (a: NotificationSettingOut, kind: Kind, label: string) => (
    <Switch checked={a[kind]} disabled={saving !== null} onChange={() => toggle(a, kind)}
      slotProps={{ input: { 'aria-label': `${label} emails for ${a.email}` } }} />
  )

  return (
    <Stack spacing={2}>
      <PageHeader title="Notifications"
        subtitle="Choose which admins get an email when an employee submits a timesheet or expenses, or requests an advance." />
      {error && <Alert severity="error">{error}</Alert>}
      {settings && !settings.email_configured && (
        <Alert severity="warning">
          Email isn't set up yet, so no notifications are sent. Add the SMTP settings (SMTP_HOST, SMTP_USERNAME,
          SMTP_PASSWORD, SMTP_FROM) to backend/.env and restart the backend. Your choices here are saved either way.
        </Alert>
      )}

      <Card>
        {!settings ? (!error && <LinearProgress />) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Admin</TableCell>
                  <TableCell>Role</TableCell>
                  <TableCell align="center">Timesheet submissions</TableCell>
                  <TableCell align="center">Expense submissions</TableCell>
                  <TableCell align="center">Advance requests</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {settings.admins.map((a) => (
                  <TableRow key={a.id} sx={{ opacity: a.is_active ? 1 : 0.55 }}>
                    <TableCell>
                      <Typography variant="body2" sx={{ fontWeight: 600 }}>{a.full_name || a.email}</Typography>
                      <Typography variant="caption" color="text.secondary">{a.email}</Typography>
                    </TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={1}>
                        <Chip size="small" label={ROLE_LABEL[a.role]} color={a.role === 'super_admin' ? 'primary' : 'default'}
                          variant={a.role === 'super_admin' ? 'filled' : 'outlined'} />
                        {!a.is_active && <Chip size="small" label="Deactivated" variant="outlined" />}
                      </Stack>
                    </TableCell>
                    <TableCell align="center">{sw(a, 'notify_timesheets', 'Timesheet')}</TableCell>
                    <TableCell align="center">{sw(a, 'notify_expenses', 'Expense')}</TableCell>
                    <TableCell align="center">{sw(a, 'notify_advances', 'Advance')}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Card>
      <Typography variant="caption" color="text.secondary">
        Deactivated admins never receive emails. Each email names the employee, the dates and the totals, and links to the
        page where it can be reviewed.
      </Typography>
    </Stack>
  )
}
