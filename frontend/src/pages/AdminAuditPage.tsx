// Audit trail of privileged account actions (append-only). What each viewer sees is filtered on
// the SERVER by the target of each action: admins see actions on regular users; the owner
// also sees actions on admins and on the owner account, plus new-admin alerts.
import { useEffect, useState } from 'react'
import {
  Alert, Card, CardContent, Chip, LinearProgress, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  Typography,
} from '@mui/material'
import { api } from '../api/client'
import type { AuditEntry, NewAdminAlert } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { ROLE_LABEL } from '../auth/roles'
import { PageHeader } from '../components/PageHeader'

const ACTION_LABEL: Record<string, string> = {
  created: 'Created',
  edited: 'Edited',
  deactivated: 'Deactivated',
  reactivated: 'Reactivated',
  temporary_password_issued: 'Temporary password issued',
  password_change_forced: 'Password change required',
  deleted: 'Deleted',
  promoted_to_super_admin: 'Made super admin (startup)',  // older entries, before companies had owners
  promoted_to_owner: 'Made owner (startup)',
  recovery_password_reset: 'Password reset by recovery script',
  recovery_reassigned: 'Ownership transferred by recovery script',
  policy_version_created: 'Policy changed',
  time_entry_assigned: 'Hours assigned to a client',
  time_entry_billable_set: 'Billable changed',
  bill_rate_added: 'Bill rate added',
  profile_clients_converted: 'Profile clients converted',
  bulk_import: 'Bulk import',
  reminder_times_set: 'Reminder times changed',
}

const TARGET_LABEL: Record<AuditEntry['target_role'], string> = { ...ROLE_LABEL, policy: 'Policy' }

const show = (value: unknown) => (value === null || value === undefined ? '—'
  : Array.isArray(value) ? value.join(', ') : typeof value === 'object' ? JSON.stringify(value) : String(value))

/** "v2 from 2026-12-01 · payment terms days: 30 → 45 · reset: … · replaces v3 · “MSA signed”" */
function describePolicyChange(c: Record<string, unknown>): string {
  const set = Object.entries((c.set ?? {}) as Record<string, [unknown, unknown]>)
    .map(([field, [from, to]]) => `${field.replace(/_/g, ' ')}: ${show(from)} → ${show(to)}`)
  const reset = (c.reset ?? []) as string[]
  const replaces = (c.replaces ?? []) as number[]
  return [
    `v${String(c.version)} from ${String(c.effective_from)}`, ...set,
    ...(reset.length ? [`reset to inherited: ${reset.map((f) => f.replace(/_/g, ' ')).join(', ')}`] : []),
    ...(replaces.length ? [`replaces ${replaces.map((v) => `v${v}`).join(', ')}`] : []),
    `“${String(c.reason ?? '')}”`,
  ].join(' · ')
}

const formatWhen = (iso: string) => new Date(iso).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })

/** "email: a@x.com → b@x.com · full_name: … → …" — passwords are never recorded, so never shown. */
function describeChanges(changes: Record<string, unknown>): string {
  return Object.entries(changes).map(([field, value]) => {
    if (value && typeof value === 'object' && 'from' in value && 'to' in value) {
      const v = value as { from: unknown; to: unknown }
      return `${field.replace(/_/g, ' ')}: ${String(v.from ?? '—')} → ${String(v.to ?? '—')}`
    }
    return `${field.replace(/_/g, ' ')}: ${String(value)}`
  }).join(' · ')
}

export function AdminAuditPage() {
  const { user } = useAuth()
  const isOwner = user?.role === 'owner'
  const [entries, setEntries] = useState<AuditEntry[] | null>(null)
  const [alerts, setAlerts] = useState<NewAdminAlert[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.auditTrail().then(setEntries).catch((e) => setError(e instanceof Error ? e.message : 'Could not load the audit trail'))
    if (isOwner) api.newAdminAlerts().then(setAlerts).catch(() => setAlerts([]))
  }, [isOwner])

  return (
    <Stack spacing={2}>
      <PageHeader
        title="Audit trail"
        subtitle={isOwner
          ? 'Every privileged account action, newest first. Entries can\'t be edited or deleted.'
          : 'Account actions on regular users, newest first. Actions on admin accounts are visible to the owner only.'}
      />
      {error && <Alert severity="error">{error}</Alert>}

      {isOwner && (
        <Card>
          <CardContent>
            <Typography variant="subtitle1" gutterBottom>New admins</Typography>
            {!alerts ? <LinearProgress /> : alerts.length === 0 ? (
              <Typography color="text.secondary">No admin accounts have been created.</Typography>
            ) : (
              <Stack spacing={1}>
                {alerts.map((a) => (
                  <Alert key={a.audit_id} severity="info" icon={false} sx={{ py: 0.25 }}>
                    <strong>{a.admin_email}</strong> was made an admin by <strong>{a.created_by_email}</strong> · {formatWhen(a.created_at)}
                  </Alert>
                ))}
              </Stack>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        {!entries ? (!error && <LinearProgress />) : entries.length === 0 ? (
          <Typography color="text.secondary" sx={{ p: 2.5 }}>Nothing recorded yet.</Typography>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>When</TableCell>
                  <TableCell>By</TableCell>
                  <TableCell>Action</TableCell>
                  <TableCell>Account</TableCell>
                  <TableCell>Details</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {entries.map((e) => (
                  <TableRow key={e.id}>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{formatWhen(e.created_at)}</TableCell>
                    <TableCell>{e.actor_email || '—'}</TableCell>
                    <TableCell>{ACTION_LABEL[e.action] ?? e.action}</TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                        <span>{e.target_email || '—'}</span>
                        <Chip size="small" variant="outlined" label={TARGET_LABEL[e.target_role] ?? e.target_role} />
                      </Stack>
                    </TableCell>
                    <TableCell sx={{ color: 'text.secondary', maxWidth: 420 }}>{e.action === 'policy_version_created' ? describePolicyChange(e.changes) : describeChanges(e.changes)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Card>
    </Stack>
  )
}
