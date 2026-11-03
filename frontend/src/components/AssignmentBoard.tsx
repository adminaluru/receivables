// Billing › Assignments and POs as the board shows it (UI spec 4.5, Phase 3 Step 9): summary tiles,
// filter chips and one card per assignment with its PO usage ring. The PO is the assignment's open
// PO covering today; usage is that PO's, shared by every assignment on it. Ring: green under 80 %,
// amber at 80 % or within 14 days of the PO's end, red over the cap.
import { useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Card, CardContent, Chip, Divider, Grid, Stack, Typography } from '@mui/material'
import type { Assignment, EngagementType, Party, PoOut } from '../api/types'
import { addDays, formatDay, formatPay } from '../utils/format'
import { font } from '../tokens'
import { FilterChips, SummaryTile, UsageRing } from './BoardParts'
import type { Tone } from './BoardParts'

const ENGAGEMENT_LINE: Record<EngagementType, string> = {
  w2: 'W2 employee', c2c: 'C2C, paid through a sub-vendor', 1099: '1099 independent contractor',
}
const SOON_DAYS = 14

type Health = 'over' | 'attention' | 'healthy' | 'none'
type Filter = 'all' | 'attention' | 'over' | 'healthy' | 'ended'

interface Row {
  a: Assignment
  po: PoOut | null
  percent: number
  health: Health
  chip: { label: string, tone: Tone }
  ended: boolean
}

const hours = (minutes: number) => (minutes / 60).toFixed(1)
const short = (iso: string) => formatDay(iso)

/** The open PO on this assignment that covers today; failing that, the open one starting soonest. */
function currentPo(a: Assignment, pos: PoOut[], today: string): PoOut | null {
  const mine = pos.filter((p) => p.status === 'open' && p.assignment_ids.includes(a.id) && p.end_date >= today)
  return mine.find((p) => p.start_date <= today) ?? mine.sort((x, y) => x.start_date.localeCompare(y.start_date))[0] ?? null
}

/** Worked against the cap, counting what is held above it (so an overrun reads 162 / 160 h, 101 %). */
function usage(po: PoOut): { percent: number, text: string } {
  if (po.cap_type !== 'amount' && po.cap_minutes) {
    const used = po.used_minutes + po.over_minutes
    return { percent: (used / po.cap_minutes) * 100, text: `${hours(used)} / ${hours(po.cap_minutes)} h` }
  }
  if (po.cap_cents) {
    const used = po.used_cents + po.over_cents
    return { percent: (used / po.cap_cents) * 100, text: `${formatPay(used)} / ${formatPay(po.cap_cents)}` }
  }
  return { percent: 0, text: '—' }
}

function row(a: Assignment, pos: PoOut[], today: string): Row {
  const ended = a.end_date !== null && a.end_date < today
  const po = currentPo(a, pos, today)
  if (!po) return { a, po, percent: 0, health: 'none', chip: { label: 'No current PO', tone: 'default' }, ended }
  const { percent } = usage(po)
  if (po.over_minutes > 0 || po.over_cents > 0) {
    const over = po.over_minutes > 0 ? `${hours(po.over_minutes)} h` : formatPay(po.over_cents)
    return { a, po, percent, health: 'over', chip: { label: `Over cap · ${over} ${po.over_label}`, tone: 'error' }, ended }
  }
  if (po.end_date <= addDays(today, SOON_DAYS)) {
    return { a, po, percent, health: 'attention', chip: { label: `Expires ${short(po.end_date)}`, tone: 'warning' }, ended }
  }
  if (percent >= 80) return { a, po, percent, health: 'attention', chip: { label: 'Near cap', tone: 'warning' }, ended }
  return { a, po, percent, health: 'healthy', chip: { label: 'Healthy', tone: 'success' }, ended }
}

const marginPct = (a: Assignment) =>
  a.spread_status === 'ok' && a.bill_rate_cents ? Math.round(((a.spread_cents ?? 0) / a.bill_rate_cents) * 100) : null

const MARGIN_WHY: Record<Assignment['spread_status'], string> = {
  ok: '', c2c: 'C2C', no_bill_rate: 'No bill rate', no_pay_rate: 'No pay rate',
}

function chipSx(tone: Tone) {
  if (tone === 'default') return undefined
  const key = tone === 'success' ? 'success' : tone
  return { bgcolor: `${key}.light`, color: `${key}.main`, fontWeight: 700 }
}

function Fact({ label, children }: { label: string, children: ReactNode }) {
  return (
    <Box>
      <Typography variant="body2" color="text.secondary">{label}</Typography>
      <Typography sx={{ fontFamily: font.mono, fontWeight: 600 }}>{children}</Typography>
    </Box>
  )
}

function AssignmentCard({ r, parties, today, onRates, onEdit }: {
  r: Row, parties: Map<number, Party>, today: string, onRates: (a: Assignment) => void, onEdit: (a: Assignment) => void
}) {
  const { a, po } = r
  const client = parties.get(a.party_id)
  const via = client?.parent_party_id != null ? parties.get(client.parent_party_id)?.name : null
  const margin = marginPct(a)
  const pay = a.spread_status === 'ok' && a.bill_rate_cents !== null ? a.bill_rate_cents - (a.spread_cents ?? 0) : null
  const tone: Tone = r.health === 'over' ? 'error' : r.health === 'attention' ? 'warning' : 'success'
  return (
    <Card sx={{ height: '100%', opacity: r.ended ? 0.7 : 1 }}>
      <CardContent>
        <Stack direction="row" spacing={2} sx={{ justifyContent: 'space-between' }}>
          <Box sx={{ minWidth: 0 }}>
            <Typography variant="h6" noWrap>{a.user_name}</Typography>
            <Typography color="text.secondary" noWrap>
              {a.project_name || (a.engagement_type ? ENGAGEMENT_LINE[a.engagement_type] : 'Engagement type not set')}
            </Typography>
            <Typography color="text.secondary" variant="body2" noWrap>
              {via ? `${a.party_name} ← via ${via}` : `${a.party_name} (direct client)`}
            </Typography>
          </Box>
          {po && <UsageRing percent={r.percent} tone={tone} />}
        </Stack>
        <Grid container spacing={1} sx={{ mt: 2 }}>
          <Grid size={4}><Fact label="Bill / pay">{formatPay(a.bill_rate_cents)} / {formatPay(pay)}</Fact></Grid>
          <Grid size={4}>
            <Box>
              <Typography variant="body2" color="text.secondary">Margin</Typography>
              <Typography sx={{ fontFamily: margin === null ? undefined : font.mono, fontWeight: 600,
                color: margin === null ? 'text.secondary' : 'primary.main' }}>
                {margin === null ? MARGIN_WHY[a.spread_status] : `${margin}%`}
              </Typography>
            </Box>
          </Grid>
          <Grid size={4}><Fact label="PO used">{po ? usage(po).text : '—'}</Fact></Grid>
        </Grid>
        <Divider sx={{ my: 1.5 }} />
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <Typography variant="body2" color="text.secondary">
            {r.ended ? `Ended ${short(a.end_date as string)}`
              : po ? `PO ${po.number} · ends ${short(po.end_date)}` : a.start_date > today ? `Starts ${short(a.start_date)}` : 'No PO covers today'}
          </Typography>
          {!r.ended && <Chip size="small" label={r.chip.label} sx={chipSx(r.chip.tone)} />}
        </Stack>
        <Stack direction="row" spacing={0.5} sx={{ mt: 1, justifyContent: 'flex-end' }}>
          <Button size="small" onClick={() => onRates(a)}>Rates</Button>
          <Button size="small" onClick={() => onEdit(a)}>Edit</Button>
        </Stack>
      </CardContent>
    </Card>
  )
}

/** The tiles, chips and cards. `summary` false (the client page): cards only. */
export function AssignmentBoard({ assignments, pos, parties, today, summary = true, onRates, onEdit }: {
  assignments: Assignment[], pos: PoOut[], parties: Party[], today: string, summary?: boolean,
  onRates: (a: Assignment) => void, onEdit: (a: Assignment) => void
}) {
  const [filter, setFilter] = useState<Filter>('all')
  const rows = useMemo(() => assignments.map((a) => row(a, pos, today)), [assignments, pos, today])
  const byId = useMemo(() => new Map(parties.map((p) => [p.id, p])), [parties])
  const live = rows.filter((r) => !r.ended)
  const active = live.filter((r) => r.a.start_date <= today)
  const margins = active.map((r) => marginPct(r.a)).filter((m): m is number => m !== null)
  const avg = margins.length ? Math.round(margins.reduce((s, m) => s + m, 0) / margins.length) : null
  const openPos = pos.filter((p) => p.status === 'open' && p.end_date >= today)
  const nearPos = openPos.filter((p) => !(p.over_minutes > 0 || p.over_cents > 0)
    && (usage(p).percent >= 80 || p.end_date <= addDays(today, SOON_DAYS)))
  const overPos = openPos.filter((p) => p.over_minutes > 0 || p.over_cents > 0)
  const count = (h: Health) => live.filter((r) => r.health === h).length
  const shown = filter === 'all' ? live : filter === 'ended' ? rows.filter((r) => r.ended) : live.filter((r) => r.health === filter)

  return (
    <Stack spacing={2.5}>
      {summary && (
        <Grid container spacing={2}>
          <Grid size={{ xs: 6, md: 3 }}><SummaryTile label="Active assignments" value={active.length} /></Grid>
          <Grid size={{ xs: 6, md: 3 }}>
            <SummaryTile label="Average margin" value={avg === null ? '—' : `${avg}%`} mono tone={avg === null ? 'default' : 'success'}
              detail="Bill rate minus pay rate, before employer costs" />
          </Grid>
          <Grid size={{ xs: 6, md: 3 }}>
            <SummaryTile label="POs near their cap" value={nearPos.length} tone={nearPos.length ? 'warning' : 'default'}
              detail={`80 % used, or ending within ${SOON_DAYS} days`} />
          </Grid>
          <Grid size={{ xs: 6, md: 3 }}>
            <SummaryTile label="Over cap, held" value={overPos.length} tone={overPos.length ? 'error' : 'default'}
              detail="Hours above the cap wait for an amendment" />
          </Grid>
        </Grid>
      )}
      {summary && (
        <FilterChips value={filter} onChange={setFilter} options={[
          { key: 'all', label: 'All', count: live.length },
          { key: 'attention', label: 'Needs attention soon', count: count('attention') },
          { key: 'over', label: 'Over cap', count: count('over') },
          { key: 'healthy', label: 'Healthy', count: count('healthy') },
          { key: 'ended', label: 'Ended', count: rows.length - live.length },
        ]} />
      )}
      {(summary ? shown : rows).length === 0
        ? <Typography color="text.secondary">{assignments.length === 0 ? 'No one is placed with a client yet.' : 'Nothing here.'}</Typography>
        : (
          <Grid container spacing={2}>
            {(summary ? shown : rows).map((r) => (
              <Grid key={r.a.id} size={{ xs: 12, md: 6, lg: 4 }}>
                <AssignmentCard r={r} parties={byId} today={today} onRates={onRates} onEdit={onEdit} />
              </Grid>
            ))}
          </Grid>
        )}
    </Stack>
  )
}
