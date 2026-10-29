// The dry run of a policy change (UI spec 4.10): the change field by field, its effect on open
// items (before → after), and Confirm, which needs a reason. Nothing is saved until Confirm.
import { useState } from 'react'
import {
  Alert, Box, Button, Chip, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import type { BillableHours, PolicyField, PolicyItemChange, PolicyPreview } from '../api/types'
import { formatMinutes } from '../utils/format'
import { formatPolicyValue, longDate, SOURCE_LABEL } from '../utils/policies'

interface Props {
  preview: PolicyPreview
  fields: Map<string, PolicyField>
  busy: boolean
  error: string
  onConfirm: (reason: string) => void
  onCancel: () => void
}

function itemValue(change: PolicyItemChange, value: PolicyItemChange['before']): string {
  if (value === null) return change.kind === 'days' ? 'none' : change.kind === 'date' ? 'no deadline' : '—'
  switch (change.kind) {
    case 'date': return longDate(String(value))
    case 'due': return /^\d{4}-\d{2}-\d{2}$/.test(String(value)) ? longDate(String(value)) : String(value)
    case 'days': return `${String(value)} days`
    case 'minutes': return formatMinutes(Number(value))
    case 'bool': return value ? 'Yes' : 'No'
  }
}

const period = (range: string) => {
  const [start, end] = range.split('..')
  return `${longDate(start)} – ${longDate(end)}`
}

function HoursLine({ label, before, after }: { label: string, before: BillableHours, after: BillableHours }) {
  const kinds: [keyof BillableHours, string][] = [
    ['regular_minutes', 'regular'], ['overtime_minutes', 'overtime'], ['holiday_minutes', 'holiday'], ['time_off_minutes', 'time off'],
  ]
  const shown = kinds.filter(([k]) => before[k] || after[k])
  if (!shown.length) return null
  return (
    <Typography variant="body2" color="text.secondary">
      {label}: {shown.map(([k, word]) => (before[k] === after[k]
        ? `${formatMinutes(before[k])} ${word}`
        : `${formatMinutes(before[k])} → ${formatMinutes(after[k])} ${word}`)).join(' · ')}
    </Typography>
  )
}

export function PolicyDryRunPanel({ preview, fields, busy, error, onConfirm, onCancel }: Props) {
  const [reason, setReason] = useState('')
  const listed = preview.items.length
  const value = (name: string, v: unknown) => {
    const field = fields.get(name)
    return field ? formatPolicyValue(field, v) : String(v)
  }

  return (
    <Box sx={{ border: 2, borderColor: 'brand.ink', borderRadius: 4, p: { xs: 2, sm: 3 }, bgcolor: 'background.paper' }}
      role="region" aria-label="Dry run">
      <Typography variant="caption" sx={{ fontWeight: 800, letterSpacing: '0.08em', display: 'block', mb: 1.5 }}>
        DRY RUN · NOTHING CHANGES UNTIL YOU CONFIRM
      </Typography>

      <Stack spacing={0.5} sx={{ mb: 2 }}>
        {preview.changes.map((c) => (
          <Typography key={c.name}>
            <strong>{c.label}:</strong> {value(c.name, c.before)} → {value(c.name, c.after)}
            {c.after_source !== preview.scope && (
              <Typography component="span" variant="body2" color="text.secondary">
                {' '}(reset to inherited, from {SOURCE_LABEL[c.after_source]})
              </Typography>
            )}
          </Typography>
        ))}
        {preview.changes.length === 0 && <Typography>No rule changes; this only replaces a scheduled version.</Typography>}
        <Typography variant="body2" color="text.secondary">
          From {longDate(preview.effective_from)}
          {preview.replaces.length > 0 && ` · replaces ${preview.replaces.map((v) => `v${v}`).join(', ')} (scheduled)`}
        </Typography>
      </Stack>

      {preview.notes.map((n) => <Alert key={n} severity="info" sx={{ mb: 1.5 }}>{n}</Alert>)}

      <Typography sx={{ fontWeight: 800, mb: 0.5 }}>Effect on open items</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
        {preview.open_items === 0
          ? 'No open items: no billing period with approved hours ended in the last 120 days.'
          : `${preview.affected_items} of ${preview.open_items} open item${preview.open_items === 1 ? '' : 's'} change`
            + (listed < preview.affected_items ? ` (the ${listed} largest changes are listed)` : '') + '.'}
      </Typography>

      {listed > 0 && (
        <TableContainer sx={{ mb: 2 }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Person and client</TableCell>
                <TableCell>Period</TableCell>
                <TableCell>What changes</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {preview.items.map((item) => (
                <TableRow key={`${item.assignment_id}-${item.period_start}`}>
                  <TableCell>
                    <Typography sx={{ fontWeight: 700 }}>{item.person}</Typography>
                    <Typography variant="caption" color="text.secondary">{item.client}</Typography>
                    {item.approximate && <Chip size="small" label="Approximate" sx={{ ml: 1 }} />}
                  </TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>
                    <Typography variant="mono">{longDate(item.period_start)} – {longDate(item.period_end)}</Typography>
                  </TableCell>
                  <TableCell>
                    {item.changes.map((c) => (
                      <Typography key={c.field} variant="body2">
                        {c.label}: <Typography variant="mono" component="span">{itemValue(c, c.before)} → {itemValue(c, c.after)}</Typography>
                      </Typography>
                    ))}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}

      {preview.period_changes.length > 0 && (
        <Stack spacing={1} sx={{ mb: 2 }}>
          <Typography sx={{ fontWeight: 700 }}>Billing periods change</Typography>
          {preview.period_changes.map((p) => (
            <Typography key={p.assignment_id} variant="body2">
              {p.person} at {p.client}{p.approximate ? ' (approximate)' : ''}: {p.before.map(period).join(', ') || 'none'}
              {' → '}{p.after.map(period).join(', ') || 'none'}
            </Typography>
          ))}
        </Stack>
      )}

      <HoursLine label="Billable hours of open items" before={preview.hours_before} after={preview.hours_after} />

      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ mt: 2, alignItems: { sm: 'flex-start' } }}>
        <TextField label="Reason for the change" value={reason} required size="small" sx={{ flexGrow: 1 }}
          onChange={(e) => setReason(e.target.value)} slotProps={{ htmlInput: { maxLength: 500 } }}
          helperText="Shown in the version history and the audit trail." />
        <Button variant="contained" color="secondary" disabled={busy || !reason.trim()} onClick={() => onConfirm(reason.trim())}>
          Confirm
        </Button>
        <Button onClick={onCancel} disabled={busy}>Back to editing</Button>
      </Stack>
    </Box>
  )
}
