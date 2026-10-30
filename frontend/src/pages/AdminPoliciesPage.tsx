// Admin › Policies (UI spec 4.10): each scope's billing rules with where every value comes from,
// editing as "current version + your changes" (resetting an override is explicit), a dry run before
// anything is saved, and the version history. The owner edits every level; admins edit clients and
// assignments (the company level is read-only for them). Consultants never reach this page.
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Grid, LinearProgress, MenuItem, Stack, Switch, TextField, Typography,
} from '@mui/material'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type {
  PolicyDetail, PolicyField, PolicyPreview, PolicyScope, PolicyScopes, PolicyScopeSummary, PolicyVersion,
} from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { PolicyDryRunPanel } from '../components/PolicyDryRunPanel'
import {
  choiceLabel, DraftError, formatPolicyValue, fromDraft, longDate, sameValue, shortLabel, SOURCE_LABEL, toDraft,
} from '../utils/policies'
import type { Draft } from '../utils/policies'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

interface Selected { scope: PolicyScope, id: number | null }

function useSelected(): [Selected, (s: Selected) => void] {
  const [params, setParams] = useSearchParams()
  const scope = (params.get('scope') as PolicyScope | null) ?? 'company'
  const id = params.get('id') ? Number(params.get('id')) : null
  const select = (s: Selected) => setParams(s.scope === 'company' ? {} : { scope: s.scope, id: String(s.id) })
  return [{ scope: scope === 'company' || id === null ? 'company' : scope, id: scope === 'company' ? null : id }, select]
}

export function AdminPoliciesPage() {
  const [fields, setFields] = useState<PolicyField[] | null>(null)
  const [scopes, setScopes] = useState<PolicyScopes | null>(null)
  const [error, setError] = useState('')
  const [selected, select] = useSelected()

  const loadScopes = useCallback(() => api.policyScopes().then(setScopes), [])
  useEffect(() => {
    Promise.all([api.policyFields().then(setFields), loadScopes()])
      .catch((e) => setError(message(e, 'Could not load policies')))
  }, [loadScopes])

  const selectedParty = selected.scope === 'party' ? selected.id
    : selected.scope === 'assignment'
      ? scopes?.parties.find((p) => p.assignments.some((a) => a.scope_id === selected.id))?.scope_id ?? null
      : null

  return (
    <Stack spacing={3}>
      <PageHeader title="Client policies"
        subtitle="Each client’s rules, set once and enforced everywhere. Every change is versioned and previewed before it applies." />
      {error && <Alert severity="error">{error}</Alert>}
      {(!fields || !scopes) && !error && <LinearProgress />}
      {fields && scopes && (
        <Grid container spacing={3}>
          <Grid size={{ xs: 12, md: 4, lg: 3 }}>
            <ScopeList scopes={scopes} selected={selected} openParty={selectedParty} onSelect={select} />
          </Grid>
          <Grid size={{ xs: 12, md: 8, lg: 9 }}>
            <ScopeDetail key={`${selected.scope}-${selected.id}`} selected={selected} fields={fields}
              onSaved={() => void loadScopes()} />
          </Grid>
        </Grid>
      )}
    </Stack>
  )
}

// ---------------------------------------------------------------- the scope picker
function ScopeCard({ item, active, indent = false, onClick }: {
  item: PolicyScopeSummary, active: boolean, indent?: boolean, onClick: () => void
}) {
  return (
    <Box component="button" type="button" onClick={onClick} aria-current={active ? 'true' : undefined}
      sx={{
        all: 'unset', boxSizing: 'border-box', cursor: 'pointer', display: 'block', width: '100%', ml: indent ? 2 : 0,
        maxWidth: indent ? 'calc(100% - 16px)' : '100%', p: indent ? 1.5 : 2, borderRadius: 1,
        border: 1, borderColor: active ? 'primary.main' : 'divider', bgcolor: active ? 'success.light' : 'background.paper',
        '&:focus-visible': { outline: '3px solid', outlineColor: 'primary.main', outlineOffset: 2 },
      }}>
      <Typography sx={{ fontWeight: 800, fontSize: indent ? 15 : 17 }}>{item.label}</Typography>
      <Typography variant="body2" color="text.secondary">{item.summary}</Typography>
      {item.scheduled_from && (
        <Typography variant="caption" sx={{ color: 'primary.dark', fontWeight: 700 }}>
          Change scheduled · {longDate(item.scheduled_from)}
        </Typography>
      )}
    </Box>
  )
}

function ScopeList({ scopes, selected, openParty, onSelect }: {
  scopes: PolicyScopes, selected: Selected, openParty: number | null, onSelect: (s: Selected) => void
}) {
  const is = (scope: PolicyScope, id: number | null) => selected.scope === scope && selected.id === id
  return (
    <Stack spacing={1.5} component="nav" aria-label="Policy scopes">
      <ScopeCard item={scopes.company} active={is('company', null)} onClick={() => onSelect({ scope: 'company', id: null })} />
      <Typography variant="caption" sx={{ fontWeight: 800, letterSpacing: '0.08em', color: 'text.secondary', pt: 1 }}>
        CLIENTS
      </Typography>
      {scopes.parties.length === 0 && (
        <Typography variant="body2" color="text.secondary">No clients yet. Add them under Billing › Clients and assignments.</Typography>
      )}
      {scopes.parties.map((p) => (
        <Stack key={p.scope_id} spacing={1}>
          <ScopeCard item={p} active={is('party', p.scope_id)} onClick={() => onSelect({ scope: 'party', id: p.scope_id })} />
          {openParty === p.scope_id && p.assignments.map((a) => (
            <ScopeCard key={a.scope_id} item={a} indent active={is('assignment', a.scope_id)}
              onClick={() => onSelect({ scope: 'assignment', id: a.scope_id })} />
          ))}
        </Stack>
      ))}
      <Typography variant="body2" color="text.secondary" sx={{ pt: 1 }}>
        Company defaults: {scopes.company.summary}
      </Typography>
    </Stack>
  )
}

// ---------------------------------------------------------------- one scope
function versionChips(versions: PolicyVersion[]) {
  const current = versions.find((v) => v.status === 'in_force')
  const scheduled = versions.filter((v) => v.status === 'scheduled').at(-1)  // the soonest
  const chips = []
  if (scheduled) chips.push(<Chip key="s" size="small" sx={{ bgcolor: 'success.light', color: 'success.main' }}
    label={`v${scheduled.version} scheduled · ${longDate(scheduled.effective_from)}`} />)
  if (current) chips.push(<Chip key="c" size="small"
    label={`v${current.version} · since ${longDate(current.effective_from)}`} />)
  if (!current && !scheduled) chips.push(<Chip key="n" size="small" label="No version yet: inherited rules" />)
  return chips
}

function ScopeDetail({ selected, fields, onSaved }: { selected: Selected, fields: PolicyField[], onSaved: () => void }) {
  const [detail, setDetail] = useState<PolicyDetail | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editing, setEditing] = useState(false)

  const load = useCallback(() => api.policy(selected.scope, selected.id).then(setDetail)
    .catch((e) => setError(message(e, 'Could not load this policy'))), [selected.scope, selected.id])
  useEffect(() => { void load() }, [load])

  const byName = useMemo(() => new Map(fields.map((f) => [f.name, f])), [fields])
  if (error) return <Alert severity="error">{error}</Alert>
  if (!detail) return <LinearProgress />

  // A retired field can't be set; old versions still show it in the history (byName).
  const shown = fields.filter((f) => f.levels.includes(selected.scope) && !f.retired)
  const groups = [...new Map(shown.map((f) => [f.group, f.group_label])).entries()]
  const values = new Map(detail.values.map((v) => [v.name, v]))

  return (
    <Stack spacing={3}>
      <Card>
        <CardContent sx={{ p: { xs: 2, sm: 3 } }}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}
            sx={{ justifyContent: 'space-between', alignItems: { sm: 'center' }, mb: 2.5 }}>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', rowGap: 1 }}>
              <Typography variant="h5" component="h2" sx={{ fontWeight: 800 }}>
                {detail.label.replace(/^Client: /, '')}
              </Typography>
              {versionChips(detail.versions)}
            </Stack>
            {detail.can_edit && !editing && (
              <Button variant="outlined" onClick={() => { setNotice(''); setEditing(true) }}>Edit</Button>
            )}
          </Stack>
          {!detail.can_edit && (
            <Alert severity="info" sx={{ mb: 2 }}>Only the owner changes company-level policy. You can read it here.</Alert>
          )}
          {notice && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setNotice('')}>{notice}</Alert>}

          {editing
            ? (
              <PolicyEditor detail={detail} fields={shown} byName={byName}
                onCancel={() => setEditing(false)}
                onSaved={(saved, note) => { setDetail(saved); setEditing(false); setNotice(note); onSaved() }} />
            )
            : (
              <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(270px, 1fr))' }}>
                {groups.map(([group, label]) => (
                  <Box key={group} sx={{ bgcolor: 'background.default', borderRadius: 1, p: 2 }}>
                    <Typography variant="caption" sx={{ fontWeight: 800, letterSpacing: '0.08em', color: 'text.secondary' }}>
                      {label.toUpperCase()}
                    </Typography>
                    <Stack spacing={0.75} sx={{ mt: 1 }}>
                      {shown.filter((f) => f.group === group).map((f) => {
                        const v = values.get(f.name)
                        return (
                          <Stack key={f.name} direction="row" spacing={2} sx={{ justifyContent: 'space-between', alignItems: 'baseline' }}>
                            <Typography variant="body2" color="text.secondary" title={f.label} sx={{ whiteSpace: 'nowrap' }}>
                              {shortLabel(f)}
                            </Typography>
                            {/* The board shows the value alone; the spec adds where it comes from, kept small beside it. */}
                            <Typography variant="body2" sx={{ fontWeight: 700, textAlign: 'right', overflowWrap: 'anywhere' }}>
                              {formatPolicyValue(f, v?.value)}
                              {v && (
                                <Typography component="span" variant="caption" color="text.secondary"
                                  sx={{ fontWeight: 400, ml: 0.75, whiteSpace: 'nowrap' }}>
                                  {SOURCE_LABEL[v.source]}
                                </Typography>
                              )}
                            </Typography>
                          </Stack>
                        )
                      })}
                    </Stack>
                  </Box>
                ))}
              </Box>
            )}
          {selected.scope === 'assignment' && !editing && (
            <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
              Only these rules can differ for one assignment; everything else comes from the client.
            </Typography>
          )}
        </CardContent>
      </Card>
      <VersionHistory versions={detail.versions} byName={byName} />
    </Stack>
  )
}

// ---------------------------------------------------------------- editing and the dry run
function PolicyEditor({ detail, fields, byName, onCancel, onSaved }: {
  detail: PolicyDetail, fields: PolicyField[], byName: Map<string, PolicyField>,
  onCancel: () => void, onSaved: (saved: PolicyDetail, note: string) => void
}) {
  const values = useMemo(() => new Map(detail.values.map((v) => [v.name, v])), [detail])
  const [drafts, setDrafts] = useState<Record<string, Draft>>(
    () => Object.fromEntries(fields.map((f) => [f.name, toDraft(f, values.get(f.name)?.value)])))
  const [reset, setReset] = useState<Set<string>>(new Set())
  const [effectiveFrom, setEffectiveFrom] = useState(detail.today)
  const [preview, setPreview] = useState<PolicyPreview | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const firstVersion = detail.versions.length === 0
  const ownHere = (name: string) => values.get(name)?.source === detail.scope

  const edit = (name: string, draft: Draft) => {
    setPreview(null)
    setDrafts((d) => ({ ...d, [name]: draft }))
  }
  const toggleReset = (name: string) => {
    setPreview(null)
    setReset((r) => { const n = new Set(r); if (n.has(name)) n.delete(name); else n.add(name); return n })
  }

  function change() {
    const changes: Record<string, unknown> = {}
    for (const f of fields) {
      if (reset.has(f.name)) continue
      const value = fromDraft(f, drafts[f.name])
      const current = values.get(f.name)?.value
      const same = f.kind === 'decimal' ? Number(value) === Number(current) && value !== '' : sameValue(value, current)
      if (!same) changes[f.name] = value
    }
    return { effective_from: effectiveFrom, changes, reset: [...reset] }
  }

  async function runPreview() {
    setError('')
    let body
    try {
      body = change()
    } catch (e) {
      setError(e instanceof DraftError ? e.message : 'Check the values')
      return
    }
    setBusy(true)
    try {
      setPreview(await api.previewPolicy(detail.scope, detail.scope_id, body))
    } catch (e) {
      setError(message(e, 'Could not preview the change'))
    } finally {
      setBusy(false)
    }
  }

  async function confirm(reason: string) {
    if (!preview) return
    setBusy(true)
    setError('')
    try {
      const saved = await api.savePolicy(detail.scope, detail.scope_id,
        { ...change(), reason, preview_token: preview.preview_token })
      const v = saved.versions[0]
      onSaved(saved, `Saved v${v.version}. ${v.status === 'scheduled' ? `It starts on ${longDate(v.effective_from)}.` : 'It applies now.'}`)
    } catch (e) {
      setError(message(e, 'Could not save the change'))  // a stale preview: "Preview again before confirming."
      setBusy(false)
    }
  }

  if (preview) {
    return (
      <PolicyDryRunPanel preview={preview} fields={byName} busy={busy} error={error}
        onConfirm={(reason) => void confirm(reason)} onCancel={() => { setPreview(null); setError('') }} />
    )
  }

  return (
    <Stack spacing={2.5}>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'center' } }}>
        <TextField type="date" label="Starts on" value={effectiveFrom} size="small" required
          onChange={(e) => { setPreview(null); setEffectiveFrom(e.target.value) }}
          slotProps={{ inputLabel: { shrink: true }, htmlInput: firstVersion ? {} : { min: detail.today } }}
          helperText={firstVersion ? 'The first version may start in the past (history).' : 'Today or later.'} />
        <Typography variant="body2" color="text.secondary">
          Change what differs for {detail.label.replace(/^Client: /, '')}. Fields you don’t touch stay as they are.
        </Typography>
      </Stack>
      <Grid container spacing={2}>
        {fields.map((f) => (
          <Grid key={f.name} size={{ xs: 12, sm: 6 }}>
            <FieldInput field={f} draft={drafts[f.name]} source={values.get(f.name)?.source ?? 'default'}
              resetting={reset.has(f.name)} canReset={ownHere(f.name)} onChange={(d) => edit(f.name, d)}
              onReset={() => toggleReset(f.name)} />
          </Grid>
        ))}
      </Grid>
      {error && <Alert severity="error">{error}</Alert>}
      <Stack direction="row" spacing={1.5}>
        <Button variant="contained" color="secondary" disabled={busy} onClick={() => void runPreview()}>Preview changes</Button>
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
      </Stack>
    </Stack>
  )
}

function FieldInput({ field, draft, source, resetting, canReset, onChange, onReset }: {
  field: PolicyField, draft: Draft, source: string, resetting: boolean, canReset: boolean,
  onChange: (d: Draft) => void, onReset: () => void,
}) {
  const help = resetting ? 'Will inherit again after this change.' : field.help || `Now from ${SOURCE_LABEL[source as keyof typeof SOURCE_LABEL]}.`
  const control = (() => {
    switch (field.kind) {
      case 'bool':
        return (
          <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
            <Typography variant="body2">{field.label}</Typography>
            <Switch checked={Boolean(draft)} disabled={resetting} onChange={(e) => onChange(e.target.checked)}
              slotProps={{ input: { 'aria-label': field.label } }} />
          </Stack>
        )
      case 'choice':
        return (
          <TextField select fullWidth size="small" label={field.label} value={draft} disabled={resetting}
            onChange={(e) => onChange(e.target.value)}>
            {field.nullable && <MenuItem value="">None</MenuItem>}
            {field.choices.map((c) => <MenuItem key={c} value={c}>{choiceLabel(c)}</MenuItem>)}
          </TextField>
        )
      case 'choice_list':
        return (
          <TextField select fullWidth size="small" label={field.label} value={draft as string[]} disabled={resetting}
            slotProps={{ select: { multiple: true } }}
            onChange={(e) => onChange(typeof e.target.value === 'string' ? e.target.value.split(',') : e.target.value)}>
            {field.choices.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
          </TextField>
        )
      case 'date':
        return (
          <TextField type="date" fullWidth size="small" label={field.label} value={draft} disabled={resetting}
            onChange={(e) => onChange(e.target.value)} slotProps={{ inputLabel: { shrink: true } }} />
        )
      case 'autonomy':
        return (
          <TextField fullWidth multiline minRows={2} size="small" label={field.label} value={draft} disabled={resetting}
            placeholder="send_invoice: draft" onChange={(e) => onChange(e.target.value)} />
        )
      default:
        return (
          <TextField fullWidth size="small" label={field.label} value={draft} disabled={resetting}
            placeholder={field.nullable ? 'None' : ''}
            slotProps={{ htmlInput: { inputMode: ['int', 'money', 'decimal'].includes(field.kind) ? 'decimal' : 'text' } }}
            onChange={(e) => onChange(e.target.value)} />
        )
    }
  })()
  return (
    <Box>
      {control}
      <Stack direction="row" spacing={1} sx={{ justifyContent: 'space-between', alignItems: 'center', mt: 0.25 }}>
        <Typography variant="caption" color="text.secondary">{help}</Typography>
        {canReset && (
          <Button size="small" onClick={onReset} sx={{ minHeight: 0, py: 0, flexShrink: 0 }}>
            {resetting ? 'Keep' : 'Reset to inherited'}
          </Button>
        )}
      </Stack>
    </Box>
  )
}

// ---------------------------------------------------------------- history
function describeVersion(v: PolicyVersion, previous: PolicyVersion | undefined, byName: Map<string, PolicyField>): string {
  const before = previous?.values ?? {}
  const parts: string[] = []
  for (const [name, value] of Object.entries(v.values)) {
    if (!sameValue(before[name], value)) {
      const f = byName.get(name)
      parts.push(f ? (name in before ? `${formatPolicyValue(f, before[name])} → ${formatPolicyValue(f, value)}`
        : `${f.label}: ${formatPolicyValue(f, value)}`) : name)
    }
  }
  for (const name of Object.keys(before)) {
    if (!(name in v.values)) parts.push(`${byName.get(name)?.label ?? name} reset to inherited`)
  }
  return parts.length > 3 ? `${parts.slice(0, 3).join(' · ')} · +${parts.length - 3} more` : parts.join(' · ')
}

const STATUS: Record<PolicyVersion['status'], string> = {
  in_force: 'in force', scheduled: 'scheduled', past: 'past', replaced: 'replaced',
}

function VersionHistory({ versions, byName }: { versions: PolicyVersion[], byName: Map<string, PolicyField> }) {
  return (
    <Card>
      <CardContent sx={{ p: { xs: 2, sm: 3 } }}>
        <Typography variant="h6" sx={{ fontWeight: 800, mb: 1 }}>Version history</Typography>
        {versions.length === 0 && <Typography color="text.secondary">No versions yet: this scope uses inherited rules.</Typography>}
        {versions.map((v, i) => (
          <Stack key={v.id} direction={{ xs: 'column', sm: 'row' }} spacing={{ xs: 0.5, sm: 3 }}
            sx={{ py: 1.5, borderTop: 1, borderColor: 'divider', opacity: v.status === 'replaced' ? 0.7 : 1 }}>
            <Typography variant="mono" sx={{ minWidth: 120, color: 'text.secondary' }}>{longDate(v.effective_from)}</Typography>
            <Box sx={{ flexGrow: 1 }}>
              <Typography sx={{ textDecoration: v.status === 'replaced' ? 'line-through' : undefined }}>
                <strong>v{v.version}</strong> · {describeVersion(v, versions[i + 1], byName) || 'No rule changes'}
                {' '}· by {v.created_by_email} ({STATUS[v.status]}{v.replaced_by_version ? ` by v${v.replaced_by_version}` : ''})
              </Typography>
              <Typography variant="body2" color="text.secondary">{v.reason}</Typography>
            </Box>
          </Stack>
        ))}
      </CardContent>
    </Card>
  )
}
