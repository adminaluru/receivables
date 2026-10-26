// Home after sign-in (/home), for every role. Real data only: what is waiting for this person,
// this week's totals, and recent activity they're allowed to see. Panels for features that don't
// exist yet are left out rather than shown with made-up numbers.
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, Chip, Skeleton, Stack, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { ActivityEvent, FeedItem, PendingCounts, TimesheetWeek, UserOut, WeeklyReport } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { isAdminRole } from '../auth/roles'
import { activityLabel } from '../utils/activity'
import { formatCents, formatMinutes, formatPay, formatWhen, toIsoDay } from '../utils/format'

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

// ---------------------------------------------------------------- employees
function EmployeeHome() {
  const [feed, setFeed] = useState<FeedItem[] | null>(null)
  const [week, setWeek] = useState<TimesheetWeek | null>(null)
  const [report, setReport] = useState<WeeklyReport | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const today = toIsoDay(new Date())
    Promise.all([api.myFeed(), api.myTimesheet(today), api.myWeeklyReport(today)])
      .then(([f, w, r]) => { setFeed(f); setWeek(w); setReport(r) })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load your home page'))
  }, [])

  if (error) return <Alert severity="error">{error}</Alert>
  const waiting = feed?.filter((i) => i.next_action === 'you') ?? []

  return (
    <Box sx={{ display: 'grid', gap: 3, gridTemplateColumns: { xs: '1fr', md: '3fr 2fr' }, alignItems: 'start' }}>
      <Panel title="Waiting for you" action={<Button component={RouterLink} to="/notifications" size="small">See all</Button>}>
        {!feed ? <Loading /> : waiting.length === 0 ? (
          <Typography color="text.secondary">You're all caught up. Nothing needs your action.</Typography>
        ) : (
          <Stack component="ul" spacing={1.5} sx={{ listStyle: 'none', m: 0, p: 0 }}>
            {waiting.slice(0, RECENT).map((item) => (
              <Stack component="li" key={item.key} direction={{ xs: 'column', sm: 'row' }} spacing={1.5}
                sx={{ p: 2, borderRadius: 3, bgcolor: 'brand.warning.bg', alignItems: { sm: 'center' } }}>
                <Box sx={{ flexGrow: 1, minWidth: 0 }}>
                  <Typography sx={{ fontWeight: 700 }}>{item.title}</Typography>
                  <Typography variant="body2" sx={{ color: 'brand.warning.text' }}>{item.action}</Typography>
                </Box>
                <Button component={RouterLink} to={item.link} variant="contained" size="small" sx={{ flexShrink: 0, alignSelf: { xs: 'flex-start', sm: 'center' } }}>
                  Take action
                </Button>
              </Stack>
            ))}
          </Stack>
        )}
      </Panel>

      <Panel title="This week">
        {!week || !report ? <Loading /> : (
          <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: '1fr 1fr' }}>
            <Figure label="Hours logged" value={formatMinutes(week.total_minutes)} to="/timesheets" />
            <Figure label="Pay this week" value={formatPay(week.total_pay_cents)} to="/timesheets" />
            <Figure label={`Confirmed receipts (${report.receipt_count})`} value={formatCents(report.total_cents)} to="/receipts" />
            <Figure label="Receipts to review" value={String(report.pending_review_count)} to="/receipts" />
          </Box>
        )}
      </Panel>

      <Box sx={{ gridColumn: { md: '1 / -1' } }}>
        <Panel title="Recent activity">
          {!feed ? <Loading /> : feed.length === 0 ? (
            <Typography color="text.secondary">Nothing yet. Log your hours or upload a receipt to get started.</Typography>
          ) : (
            <Stack component="ul" divider={<Box sx={{ borderTop: 1, borderColor: 'divider' }} />} sx={{ listStyle: 'none', m: 0, p: 0 }}>
              {feed.slice(0, RECENT).map((item) => (
                <Stack component="li" key={item.key} direction="row" spacing={1.5} sx={{ py: 1.25, alignItems: 'center', flexWrap: 'wrap', rowGap: 0.5 }}>
                  <Typography sx={{ fontWeight: 600, flexGrow: 1, minWidth: 0 }}>{item.title}</Typography>
                  <Chip size="small" variant="outlined" label={item.status_label} />
                  {item.happened_at && (
                    <Typography variant="mono" sx={{ fontSize: '0.8rem', color: 'text.secondary' }}>{formatWhen(item.happened_at)}</Typography>
                  )}
                </Stack>
              ))}
            </Stack>
          )}
        </Panel>
      </Box>
    </Box>
  )
}

// ---------------------------------------------------------------- admins
function AdminHome() {
  const [pending, setPending] = useState<PendingCounts | null>(null)
  const [recent, setRecent] = useState<ActivityEvent[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([api.adminPending(), api.activity(7)])
      .then(([p, a]) => { setPending(p); setRecent(a.recent) })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load your home page'))
  }, [])

  if (error) return <Alert severity="error">{error}</Alert>
  const total = pending ? pending.timesheets + pending.rate_requests + pending.advances_to_approve + pending.advances_to_pay : 0

  return (
    <Box sx={{ display: 'grid', gap: 3, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, alignItems: 'start' }}>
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
  if (!user) return null
  return (
    <Stack spacing={3}>
      <div>
        <Typography variant="h4" component="h1">{greeting(now)}, {firstName(user)}</Typography>
        <Typography variant="mono" sx={{ display: 'block', mt: 0.75, color: 'text.secondary' }}>
          {now.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })}
        </Typography>
      </div>
      {isAdminRole(user.role) ? <AdminHome /> : <EmployeeHome />}
    </Stack>
  )
}
