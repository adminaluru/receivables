// Home after sign-in (/home), for every role. Real data only. Consultants get the "This week" home
// (UI spec 4.1) with this month's overview under it; admins and the owner see what is waiting for them
// and recent activity (4.2, until the agent inbox), "At a glance" (Phase 3 Step 9: unbilled work at
// risk, overdue receivables, client approvals waiting, invoices lost to missed deadlines this year,
// the pilot's key metric P5-03), plus payments awaiting their second-person
// check by someone other than whoever recorded them (Phase 3 Step 8). Panels for features that don't exist
// yet are left out rather than shown with made-up numbers.
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, LinearProgress, Skeleton, Stack, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type {
  ActivityEvent, AdvanceSummary, AgingOut, FeedItem, PaymentOut, PendingCounts, ReceiptOut, TimesheetDay, TimesheetStatus, TimesheetWeek,
  UserOut,
} from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { isAdminRole } from '../auth/roles'
import { StatusChip, SubmittedChip, TimesheetStatusChip } from '../components/common'
import { MonthlyOverviewView } from '../components/MonthlyOverviewView'
import { activityLabel } from '../utils/activity'
import {
  addDays, ENTRY_TYPE_LABEL, formatCents, formatDay, formatMoney, formatMoneyShort, formatWhen, parseDay, toIsoDay, weekdayShort,
} from '../utils/format'
import { font } from '../tokens'

const RECENT = 6

function firstName(user: UserOut): string {
  return user.full_name.trim().split(/\s+/)[0] || user.email.split('@')[0]
}

function greeting(now: Date): string {
  const h = now.getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

function Panel({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <Card component="section" aria-label={title} sx={{ height: '100%' }}>
      <CardContent>
        <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between', mb: 2, gap: 1 }}>
          <Typography variant="h6" component="h2">{title}</Typography>
          {action}
        </Stack>
        {children}
      </CardContent>
    </Card>
  )
}

/** A number with its label; numbers use the mono font. */
function Figure({ label, value, to }: { label: string; value: string; to?: string }) {
  const body = (
    <>
      <Typography variant="mono" sx={{ display: 'block', fontSize: '1.75rem', lineHeight: 1.2, color: 'text.primary' }}>{value}</Typography>
      <Typography variant="body2" sx={{ mt: 0.5, color: 'text.secondary' }}>{label}</Typography>
    </>
  )
  // color: tiles that are links must not take the browser's link blue.
  const sx = { p: 2, borderRadius: 3, bgcolor: 'brand.mist', color: 'text.primary', display: 'block', textDecoration: 'none', minHeight: 44 }
  return to
    ? <Box component={RouterLink} to={to} sx={{ ...sx, '&:hover': { bgcolor: 'brand.success.bg' } }}>{body}</Box>
    : <Box sx={sx}>{body}</Box>
}

function Loading() {
  return <Stack spacing={1}><Skeleton height={28} /><Skeleton height={28} /><Skeleton height={28} /></Stack>
}

// ---------------------------------------------------------------- employees (UI spec 4.1, "This week")
const hours = (minutes: number) => (minutes / 60).toFixed(1)
const loadMonth = (day: string) => api.myMonthlyOverview(day)

/** "Oct 25–31", or "Oct 25 – Nov 1" across months. */
function weekRange(start: string, end: string): string {
  const a = parseDay(start)
  const b = parseDay(end)
  return a.getMonth() === b.getMonth() ? `${formatDay(start)}–${b.getDate()}` : `${formatDay(start)} – ${formatDay(end)}`
}

/** Where the week stands: sent back wins, then days not submitted, then the latest submission. */
function weekStatus(week: TimesheetWeek): TimesheetStatus | null {
  if (week.submissions.some((s) => s.status === 'returned')) return 'returned'
  if (week.pending_minutes > 0) return 'draft'
  return week.submissions.at(-1)?.status ?? null
}

const COUNT_WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine']

/** The one line under the greeting. */
function statusLine(waiting: number): string {
  if (waiting === 0) return 'Nothing needs you right now. Everything is on track.'
  const n = COUNT_WORDS[waiting] ?? String(waiting)
  return `${n} thing${waiting === 1 ? ' needs' : 's need'} a moment from you. Everything else is on track.`
}

function DayTile({ day, today }: { day: TimesheetDay, today: boolean }) {
  // A day with no work (only a holiday or time off) shows its type; any other day its total hours.
  const other = day.logged && day.entries.every((e) => e.entry_type !== 'work')
  const value = !day.logged ? '–' : other ? ENTRY_TYPE_LABEL[day.entry_type] : hours(day.minutes)
  return (
    <Box sx={{ p: 1.5, borderRadius: 1, textAlign: 'center', bgcolor: day.logged ? 'brand.success.bg' : 'background.default',
      outline: today ? '2px solid' : 'none', outlineColor: 'primary.main' }}>
      <Typography variant="body2" color="text.secondary">{weekdayShort(day.work_date)}</Typography>
      <Typography variant="mono" sx={{ display: 'block', fontSize: other ? '0.8rem' : '1.1rem' }}>{value}</Typography>
    </Box>
  )
}

function ThisWeek({ week, client }: { week: TimesheetWeek, client: string }) {
  const [today] = useState(() => toIsoDay(new Date()))
  const target = week.weekly_regular_minutes
  const status = weekStatus(week)
  // Monday to Friday, plus a weekend day only when something was logged on it.
  const days = week.days.filter((d) => {
    const wd = parseDay(d.work_date).getDay()
    return (wd >= 1 && wd <= 5) || d.logged
  })
  return (
    <Card component="section" aria-label="This week">
      <CardContent sx={{ p: { xs: 2, sm: 3 } }}>
        <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', gap: 1, mb: 1.5 }}>
          <Typography variant="h6" component="h2">This week · {weekRange(week.week_start, week.week_end)}</Typography>
          {status && <TimesheetStatusChip status={status} />}
        </Stack>
        <Typography color="text.secondary">
          <Typography component="span" variant="mono" sx={{ fontSize: '2.25rem', color: 'text.primary', mr: 1 }}>
            {hours(week.total_minutes)}
          </Typography>
          of {hours(target)} hours logged{client ? ` · ${client}` : ''}
        </Typography>
        <LinearProgress variant="determinate" value={target ? Math.min(100, (week.total_minutes / target) * 100) : 0}
          aria-label="Hours logged of the week’s target" sx={{ height: 8, borderRadius: 999, my: 2 }} />
        <Box sx={{ display: 'grid', gap: 1, gridTemplateColumns: `repeat(${days.length}, minmax(0, 1fr))`, mb: 2.5 }}>
          {days.map((d) => <DayTile key={d.work_date} day={d} today={d.work_date === today} />)}
        </Box>
        <Stack direction="row" spacing={1.5} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
          <Button component={RouterLink} to="/timesheets" variant="contained" color="secondary">Log today’s hours</Button>
          <Button component={RouterLink} to="/upload" variant="outlined">Snap a receipt</Button>
        </Stack>
      </CardContent>
    </Card>
  )
}

function EmployeeHome({ onWaiting }: { onWaiting: (n: number) => void }) {
  const [feed, setFeed] = useState<FeedItem[] | null>(null)
  const [week, setWeek] = useState<TimesheetWeek | null>(null)
  const [lastWeek, setLastWeek] = useState<TimesheetWeek | null>(null)
  const [receipts, setReceipts] = useState<ReceiptOut[] | null>(null)
  const [client, setClient] = useState('')
  const [advances, setAdvances] = useState<AdvanceSummary | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const today = toIsoDay(new Date())
    Promise.all([api.myFeed(), api.myTimesheet(today), api.myTimesheet(addDays(today, -7)), api.listReceipts()])
      .then(([f, w, l, r]) => {
        setFeed(f); setWeek(w); setLastWeek(l); setReceipts(r)
        onWaiting(f.filter((i) => i.next_action === 'you').length)
      })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load your home page'))
    // Extras: the page works without them.
    api.myProfile().then((p) => setClient(p.client_name)).catch(() => {})
    api.myAdvances().then(setAdvances).catch(() => {})
  }, [onWaiting])

  if (error) return <Alert severity="error">{error}</Alert>
  const waiting = feed?.filter((i) => i.next_action === 'you') ?? []
  const latest = [...(receipts ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 4)
  const lastStatus = lastWeek ? weekStatus(lastWeek) : null

  return (
    <Stack spacing={3}>
      <Box sx={{ display: 'grid', gap: 3, gridTemplateColumns: { xs: '1fr', md: '3fr 2fr' }, alignItems: 'start' }}>
        <Stack spacing={3}>
          {week ? <ThisWeek week={week} client={client} /> : <Card><CardContent><Loading /></CardContent></Card>}
          {waiting.length > 0 && (
            <Panel title="Waiting for you" action={<Button component={RouterLink} to="/notifications" size="small">See all</Button>}>
              <Stack component="ul" spacing={1.5} sx={{ listStyle: 'none', m: 0, p: 0 }}>
                {waiting.slice(0, RECENT).map((item) => (
                  <Stack component="li" key={item.key} direction={{ xs: 'column', sm: 'row' }} spacing={1.5}
                    sx={{ p: 2, borderRadius: 1, bgcolor: 'brand.warning.bg', alignItems: { sm: 'center' } }}>
                    <Box sx={{ flexGrow: 1, minWidth: 0 }}>
                      <Typography sx={{ fontWeight: 700 }}>{item.title}</Typography>
                      <Typography variant="body2" sx={{ color: 'brand.warning.text' }}>{item.action}</Typography>
                    </Box>
                    <Button component={RouterLink} to={item.link} variant="contained" size="small"
                      sx={{ flexShrink: 0, alignSelf: { xs: 'flex-start', sm: 'center' } }}>
                      Take action
                    </Button>
                  </Stack>
                ))}
              </Stack>
            </Panel>
          )}
        </Stack>

        <Stack spacing={3}>
          <Panel title="My expenses" action={<Button component={RouterLink} to="/receipts" size="small">See all</Button>}>
            {!receipts ? <Loading /> : latest.length === 0 ? (
              <Typography color="text.secondary">No receipts yet. Snap one and Hourwisely reads it for you.</Typography>
            ) : (
              <Stack component="ul" divider={<Box sx={{ borderTop: 1, borderColor: 'divider' }} />} sx={{ listStyle: 'none', m: 0, p: 0 }}>
                {latest.map((r) => {
                  const total = r.status === 'confirmed' ? r.total_cents : r.draft?.total_cents ?? 0
                  return (
                    <Stack component="li" key={r.id} direction="row" spacing={1.5} sx={{ py: 1.25, alignItems: 'center' }}>
                      <Typography component={RouterLink} to={`/receipts/${r.id}`}
                        sx={{ flexGrow: 1, minWidth: 0, color: 'text.primary', textDecoration: 'none', '&:hover': { textDecoration: 'underline' } }}>
                        {r.merchant || r.draft?.merchant || r.original_filename || 'Receipt'}{total ? ` · ${formatCents(total)}` : ''}
                      </Typography>
                      {r.submitted_at ? <SubmittedChip /> : <StatusChip status={r.status} />}
                    </Stack>
                  )
                })}
              </Stack>
            )}
          </Panel>
          <Panel title="Last week">
            {!lastWeek ? <Loading /> : (
              <Stack spacing={1} sx={{ alignItems: 'flex-start' }}>
                <Typography color="text.secondary">
                  {weekRange(lastWeek.week_start, lastWeek.week_end)} · {hours(lastWeek.total_minutes)} h
                </Typography>
                {lastStatus ? <TimesheetStatusChip status={lastStatus} />
                  : <Typography variant="body2" color="text.secondary">Nothing logged.</Typography>}
              </Stack>
            )}
          </Panel>
        </Stack>
      </Box>

      {/* What Overview showed: the month's hours next to expenses, and the advance paid. */}
      <MonthlyOverviewView load={loadMonth} advances={advances} />
    </Stack>
  )
}

// ---------------------------------------------------------------- admins
/** Sum of the aging cells from bucket `from` on, per currency, rounded ("$22,800 + €1,200"). */
function agingFrom(aging: AgingOut, from: number): { text: string, any: boolean } {
  const parts = aging.totals.map((t) => ({ c: t.cents.slice(from).reduce((s, x) => s + x, 0), currency: t.currency })).filter((x) => x.c > 0)
  return { text: parts.length ? parts.map((x) => formatMoneyShort(x.c, x.currency)).join(' + ') : formatMoneyShort(0), any: parts.length > 0 }
}

/** "At a glance" (UI spec 4.2): a few company figures, each linking to its page. */
function AtAGlance() {
  const [rows, setRows] = useState<{ label: string, value: string, tone: 'error' | 'warning' | 'default', to: string }[] | null>(null)
  useEffect(() => {
    Promise.all([api.unbilledAging(), api.receivablesAging(), api.clientApprovals(), api.invoices()])
      .then(([unbilled, receivables, approvals, invoices]) => {
      // At risk: unbilled past the first aging threshold. Overdue: past the due date (after "No due date yet" and "Not yet due").
      const risk = agingFrom(unbilled, 1)
      const overdue = agingFrom(receivables, 2)
      const waiting = approvals.filter((a) => !['confirmed', 'withdrawn'].includes(a.status)).length
      // Only invoices that reached Expired (the client's window closed before submission), this
      // calendar year in the company's time zone; voids for corrections or resubmission don't count.
      const year = unbilled.as_of.slice(0, 4)
      const lost = invoices.filter((i) => i.expired_on?.startsWith(year)).length
      setRows([
        { label: 'Unbilled work at risk', value: risk.text, tone: risk.any ? 'error' : 'default', to: '/admin/deadlines' },
        { label: 'Overdue receivables', value: overdue.text, tone: overdue.any ? 'warning' : 'default', to: '/admin/payments' },
        { label: 'Client approvals waiting', value: String(waiting), tone: 'default', to: '/admin/approvals' },
        { label: 'Invoices lost to missed deadlines this year', value: String(lost), tone: lost ? 'error' : 'default', to: '/admin/invoices' },
      ])
      }).catch(() => setRows([]))
  }, [])
  if (rows !== null && rows.length === 0) return null
  return (
    <Panel title="At a glance">
      {!rows ? <Loading /> : (
        <Stack spacing={1.25}>
          {rows.map((r) => (
            <Stack key={r.label} component={RouterLink} to={r.to} direction="row"
              sx={{ justifyContent: 'space-between', textDecoration: 'none', color: 'text.secondary', '&:hover': { color: 'text.primary' } }}>
              <Typography>{r.label}</Typography>
              <Typography sx={{ fontFamily: font.mono, fontWeight: 600, color: r.tone === 'default' ? 'text.primary' : `${r.tone}.main` }}>
                {r.value}
              </Typography>
            </Stack>
          ))}
        </Stack>
      )}
    </Panel>
  )
}

function AdminHome() {
  const [pending, setPending] = useState<PendingCounts | null>(null)
  const [recent, setRecent] = useState<ActivityEvent[] | null>(null)
  const [toCheck, setToCheck] = useState<PaymentOut[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([api.adminPending(), api.activity(7)])
      .then(([p, a]) => { setPending(p); setRecent(a.recent) })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load your home page'))
    // Second-person check: payments someone else recorded (or changed) wait for this admin.
    api.payments().then((all) => setToCheck(all.filter((p) => p.can_check))).catch(() => {})
  }, [])

  if (error) return <Alert severity="error">{error}</Alert>
  const total = pending ? pending.timesheets + pending.rate_requests + pending.advances_to_approve + pending.advances_to_pay : 0

  return (
    <Box sx={{ display: 'grid', gap: 3, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, alignItems: 'start' }}>
      {toCheck.length > 0 && (
        <Box sx={{ gridColumn: { md: '1 / -1' } }}>
          <Panel title="Payments awaiting your check"
            action={<Button component={RouterLink} to="/admin/payments" size="small">Open Payments</Button>}>
            <Stack component="ul" spacing={1} sx={{ listStyle: 'none', m: 0, p: 0 }}>
              {toCheck.map((p) => (
                <Box component="li" key={p.id}>
                  <Typography sx={{ fontWeight: 600 }}>
                    Payment #{p.id} · {p.client_name} · {formatMoney(p.amount_cents, p.currency)}
                  </Typography>
                  {p.waiting_for_check.map((w) => <Typography key={w} variant="body2" color="text.secondary">{w}</Typography>)}
                </Box>
              ))}
            </Stack>
          </Panel>
        </Box>
      )}
      <AtAGlance />
      <Panel title="Waiting for you">
        {!pending ? <Loading /> : (
          <>
            {total === 0 && <Typography color="text.secondary" sx={{ mb: 2 }}>Nothing is waiting for approval.</Typography>}
            <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: '1fr 1fr' }}>
              <Figure label="Timesheets to approve" value={String(pending.timesheets)} to="/admin/approvals" />
              <Figure label="Pay-rate requests" value={String(pending.rate_requests)} to="/admin/approvals" />
              <Figure label="Advances to decide" value={String(pending.advances_to_approve)} to="/admin/advances" />
              <Figure label="Advances to pay out" value={String(pending.advances_to_pay)} to="/admin/advances" />
            </Box>
          </>
        )}
      </Panel>

      <Panel title="Recent activity" action={<Button component={RouterLink} to="/admin/activity" size="small">See all</Button>}>
        {!recent ? <Loading /> : recent.length === 0 ? (
          <Typography color="text.secondary">No activity in the last 7 days.</Typography>
        ) : (
          <Stack component="ul" divider={<Box sx={{ borderTop: 1, borderColor: 'divider' }} />} sx={{ listStyle: 'none', m: 0, p: 0 }}>
            {recent.slice(0, RECENT + 2).map((e) => (
              <Box component="li" key={e.id} sx={{ py: 1.25 }}>
                <Stack direction="row" spacing={1} sx={{ justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap' }}>
                  <Typography sx={{ fontWeight: 600 }}>{activityLabel(e.event)}</Typography>
                  <Typography variant="mono" sx={{ fontSize: '0.8rem', color: 'text.secondary' }}>{formatWhen(e.created_at)}</Typography>
                </Stack>
                {e.user_email && <Typography variant="body2" color="text.secondary">{e.user_email}</Typography>}
              </Box>
            ))}
          </Stack>
        )}
      </Panel>
    </Box>
  )
}

export function HomePage() {
  const { user } = useAuth()
  const [now] = useState(() => new Date())  // the moment the page opened, for the greeting and date
  const [waiting, setWaiting] = useState<number | null>(null)
  if (!user) return null
  const admin = isAdminRole(user.role)
  return (
    <Stack spacing={3}>
      <div>
        <Typography variant="body2" color="text.secondary">
          {now.toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' })}
        </Typography>
        <Typography variant="h4" component="h1">{greeting(now)}, {firstName(user)}.</Typography>
        {!admin && waiting !== null && <Typography color="text.secondary" sx={{ mt: 0.5 }}>{statusLine(waiting)}</Typography>}
      </div>
      {admin ? <AdminHome /> : <EmployeeHome onWaiting={setWaiting} />}
    </Stack>
  )
}
