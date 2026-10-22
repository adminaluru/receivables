// Everything the employee has sent or started — timesheets, expenses, advances, pay rates — with
// where it stands and whose move it is, so they can review it all in one place and then act.
// The feed is built on the server from the same records the other pages show.
import { useCallback, useEffect, useState } from 'react'
import type { ReactElement } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, Skeleton, Stack, Tab, Tabs, Typography,
} from '@mui/material'
import AccountBalanceWalletOutlinedIcon from '@mui/icons-material/AccountBalanceWalletOutlined'
import PaidOutlinedIcon from '@mui/icons-material/PaidOutlined'
import ReceiptLongOutlinedIcon from '@mui/icons-material/ReceiptLongOutlined'
import ScheduleOutlinedIcon from '@mui/icons-material/ScheduleOutlined'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { FeedItem } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { formatWhen } from '../utils/format'

type Filter = FeedItem['next_action'] | 'all'

const KIND_ICON: Record<FeedItem['kind'], ReactElement> = {
  timesheet: <ScheduleOutlinedIcon />,
  expenses: <ReceiptLongOutlinedIcon />,
  advance: <AccountBalanceWalletOutlinedIcon />,
  pay_rates: <PaidOutlinedIcon />,
}

const NEXT: Record<FeedItem['next_action'], { label: string; color: 'warning' | 'info' | 'success' }> = {
  you: { label: 'Your move', color: 'warning' },
  admin: { label: "Admin's move", color: 'info' },
  none: { label: 'Done', color: 'success' },
}

export function NotificationsPage() {
  const [items, setItems] = useState<FeedItem[] | null>(null)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<Filter | null>(null) // null until loaded: then pick a sensible tab

  const load = useCallback(async () => {
    setError('')
    try {
      const rows = await api.myFeed()
      setItems(rows)
      setFilter((f) => f ?? (rows.some((r) => r.next_action === 'you') ? 'you' : 'all'))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load notifications')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  const count = (n: FeedItem['next_action']) => items?.filter((i) => i.next_action === n).length ?? 0
  const shown = (items ?? []).filter((i) => filter === 'all' || i.next_action === filter)

  return (
    <Stack spacing={2}>
      <PageHeader title="Notifications"
        subtitle="Everything you've sent or started, where it stands, and what happens next." />
      {error && <Alert severity="error" action={<Button onClick={() => void load()}>Retry</Button>}>{error}</Alert>}

      <Card>
        <Tabs value={filter ?? 'you'} onChange={(_e, v: Filter) => setFilter(v)} variant="scrollable" allowScrollButtonsMobile
          sx={{ px: 1.5, borderBottom: 1, borderColor: 'divider' }}>
          <Tab value="you" label={`Needs your action (${count('you')})`} />
          <Tab value="admin" label={`Waiting for admin (${count('admin')})`} />
          <Tab value="none" label={`Done (${count('none')})`} />
          <Tab value="all" label={`All (${items?.length ?? 0})`} />
        </Tabs>
        {!items ? (!error && <Box sx={{ p: 2 }}><Skeleton variant="rounded" height={160} /></Box>) : shown.length === 0 ? (
          <Typography color="text.secondary" sx={{ p: 2.5 }}>
            {filter === 'you' ? "You're all caught up. Nothing needs your action." : 'Nothing here.'}
          </Typography>
        ) : (
          <Stack spacing={1.5} sx={{ p: { xs: 1.5, sm: 2 } }}>
            {shown.map((item) => <FeedRow key={item.key} item={item} />)}
          </Stack>
        )}
      </Card>
    </Stack>
  )
}

function FeedRow({ item }: { item: FeedItem }) {
  const next = NEXT[item.next_action]
  return (
    <Card variant="outlined" sx={{ borderLeft: 4, borderLeftColor: `${next.color}.main` }}>
      <CardContent sx={{ '&:last-child': { pb: 2 } }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ alignItems: { sm: 'flex-start' } }}>
          <Box sx={{ color: 'text.secondary', display: { xs: 'none', sm: 'flex' }, pt: 0.25 }}>{KIND_ICON[item.kind]}</Box>
          <Box sx={{ flexGrow: 1, minWidth: 0 }}>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', rowGap: 0.5 }}>
              <Typography sx={{ fontWeight: 650 }}>{item.title}</Typography>
              <Chip size="small" label={item.status_label} variant="outlined" />
              <Chip size="small" label={next.label} color={next.color} />
            </Stack>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
              {item.detail}{item.happened_at && ` · updated ${formatWhen(item.happened_at)}`}
            </Typography>
            <Typography variant="body2" sx={{ mt: 1 }}>
              <strong>Next:</strong> {item.action}
            </Typography>
            {item.comment && (
              <Alert severity={item.next_action === 'you' ? 'warning' : 'info'} sx={{ mt: 1 }}>
                <strong>Admin's comment:</strong> {item.comment}
              </Alert>
            )}
          </Box>
          <Button component={RouterLink} to={item.link} variant={item.next_action === 'you' ? 'contained' : 'outlined'}
            size="small" sx={{ flexShrink: 0, alignSelf: { xs: 'flex-start', sm: 'center' } }}>
            {item.next_action === 'you' ? 'Take action' : 'View'}
          </Button>
        </Stack>
      </CardContent>
    </Card>
  )
}
