import { useEffect, useState } from 'react'
import type { ReactElement } from 'react'
import {
  AppBar, Avatar, Badge, Box, Button, Container, Divider, IconButton, ListItemIcon, Menu, MenuItem, Stack, Toolbar, Typography, alpha,
} from '@mui/material'
import AccountBalanceWalletOutlinedIcon from '@mui/icons-material/AccountBalanceWalletOutlined'
import AccountCircleOutlinedIcon from '@mui/icons-material/AccountCircleOutlined'
import AssessmentOutlinedIcon from '@mui/icons-material/AssessmentOutlined'
import BusinessOutlinedIcon from '@mui/icons-material/BusinessOutlined'
import CloudUploadOutlinedIcon from '@mui/icons-material/CloudUploadOutlined'
import DashboardOutlinedIcon from '@mui/icons-material/DashboardOutlined'
import HomeOutlinedIcon from '@mui/icons-material/HomeOutlined'
import ReceiptLongOutlinedIcon from '@mui/icons-material/ReceiptLongOutlined'
import ScheduleOutlinedIcon from '@mui/icons-material/ScheduleOutlined'
import PeopleOutlineIcon from '@mui/icons-material/PeopleOutlined'
import FactCheckOutlinedIcon from '@mui/icons-material/FactCheckOutlined'
import InsightsOutlinedIcon from '@mui/icons-material/InsightsOutlined'
import HistoryOutlinedIcon from '@mui/icons-material/HistoryOutlined'
import KeyOutlinedIcon from '@mui/icons-material/KeyOutlined'
import LogoutIcon from '@mui/icons-material/Logout'
import MailOutlinedIcon from '@mui/icons-material/MailOutlined'
import NotificationsOutlinedIcon from '@mui/icons-material/NotificationsOutlined'
import { Link as RouterLink, Navigate, Outlet, useLocation } from 'react-router-dom'
import { api } from '../api/client'
import type { PendingCounts } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { homeFor, isAdminRole } from '../auth/roles'
import { CompanyBrand, CompanyTheme } from './CompanyBrand'
import { SentBackDialog } from './SentBackDialog'

/** Which side of the app a layout serves. The admin portal is open to admins and the owner. */
type Portal = 'user' | 'admin'
/** 'auto': whichever portal fits the signed-in person (used by /home, shared by every role). */
type LayoutRole = Portal | 'auto'

interface NavItem {
  to: string
  label: string
  icon: ReactElement
  /** Other paths that belong to this section (for the active highlight). */
  match?: string[]
  /** Shown to the owner only. */
  ownerOnly?: boolean
  /** Shown only when the company receives the website's forms (website_inquiries_enabled). */
  needsInquiries?: boolean
  /** A count shown on the tab (0 = none): items waiting on whoever is signed in. */
  badge?: (c: Counts) => number
}

/** Counts behind the tab badges: the employee's own action items, or what waits for an admin. */
interface Counts {
  actions: number
  pending: PendingCounts | null
}

const NAV: Record<Portal, NavItem[]> = {
  user: [
    { to: '/home', label: 'Home', icon: <HomeOutlinedIcon fontSize="small" /> },
    { to: '/overview', label: 'Overview', icon: <DashboardOutlinedIcon fontSize="small" /> },
    { to: '/timesheets', label: 'Timesheets', icon: <ScheduleOutlinedIcon fontSize="small" /> },
    { to: '/receipts', label: 'Expenses', icon: <ReceiptLongOutlinedIcon fontSize="small" />, match: ['/receipts/'] },
    { to: '/upload', label: 'Upload', icon: <CloudUploadOutlinedIcon fontSize="small" /> },
    { to: '/report', label: 'Weekly report', icon: <AssessmentOutlinedIcon fontSize="small" /> },
    { to: '/notifications', label: 'Notifications', icon: <NotificationsOutlinedIcon fontSize="small" />, badge: (c) => c.actions },
  ],
  admin: [
    { to: '/home', label: 'Home', icon: <HomeOutlinedIcon fontSize="small" /> },
    { to: '/admin', label: 'Users', icon: <PeopleOutlineIcon fontSize="small" />, match: ['/admin/users/'] },
    { to: '/admin/approvals', label: 'Approvals', icon: <FactCheckOutlinedIcon fontSize="small" />, match: ['/admin/timesheets/'],
      badge: (c) => (c.pending ? c.pending.timesheets + c.pending.rate_requests : 0) },
    { to: '/admin/advances', label: 'Advances', icon: <AccountBalanceWalletOutlinedIcon fontSize="small" />,
      badge: (c) => (c.pending ? c.pending.advances_to_approve + c.pending.advances_to_pay : 0) },
    { to: '/admin/inquiries', label: 'Inquiries', icon: <MailOutlinedIcon fontSize="small" />, needsInquiries: true },
    { to: '/admin/activity', label: 'Activity', icon: <InsightsOutlinedIcon fontSize="small" /> },
    { to: '/admin/company', label: 'Company', icon: <BusinessOutlinedIcon fontSize="small" />, ownerOnly: true },
  ],
}

/** Admin pages reached from the account menu rather than the tab bar. */
const MENU: Record<Portal, NavItem[]> = {
  user: [],
  admin: [
    { to: '/admin/audit', label: 'Audit', icon: <HistoryOutlinedIcon fontSize="small" /> },
    { to: '/admin/notifications', label: 'Notifications', icon: <NotificationsOutlinedIcon fontSize="small" />, ownerOnly: true },
  ],
}

const isActive = (item: NavItem, path: string) =>
  path === item.to || (item.match ?? []).some((prefix) => path.startsWith(prefix))

const initials = (name: string) =>
  name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join('')

/** Shell for signed-in pages. Redirects to login, or to the password change screen when required. */
export function Layout({ role: requested }: { role: LayoutRole }) {
  const { user, loading, logout } = useAuth()
  const location = useLocation()
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null)
  const [actionCount, setActionCount] = useState(0)
  const [pending, setPending] = useState<PendingCounts | null>(null)
  const role: Portal = requested !== 'auto' ? requested : user && isAdminRole(user.role) ? 'admin' : 'user'
  const isEmployee = role === 'user' && user?.role === 'user' && !user.must_change_password
  const isAdmin = role === 'admin' && user !== null && isAdminRole(user.role) && !user.must_change_password

  // Items waiting on the employee, for the Notifications badge. Refreshed on every page change.
  useEffect(() => {
    if (!isEmployee) return
    let cancelled = false
    api.myFeed()
      .then((items) => !cancelled && setActionCount(items.filter((i) => i.next_action === 'you').length))
      .catch(() => {}) // the badge is a hint; the page itself shows any error
    return () => { cancelled = true }
  }, [isEmployee, location.pathname])

  // What waits for an admin, for the Approvals and Advances badges. Refreshed on every page change.
  useEffect(() => {
    if (!isAdmin) return
    let cancelled = false
    api.adminPending().then((c) => !cancelled && setPending(c)).catch(() => {})
    return () => { cancelled = true }
  }, [isAdmin, location.pathname])

  if (loading) return null
  // Signed-out visitors to the home page see the public landing page; deep links go to sign-in.
  if (!user) return <Navigate to="/signin" replace state={{ from: location.pathname }} />
  if (user.must_change_password) return <Navigate to="/change-password" replace />
  const allowed = role === 'admin' ? isAdminRole(user.role) : user.role === 'user'
  if (!allowed) return <Navigate to={homeFor(user.role)} replace />

  const displayName = user.full_name || user.email
  const visible = (n: NavItem) => (!n.ownerOnly || user.role === 'owner')
    && (!n.needsInquiries || user.company.website_inquiries_enabled)
  const nav = NAV[role].filter(visible)
  const menu = MENU[role].filter(visible)
  const counts: Counts = { actions: actionCount, pending }

  return (
    <CompanyTheme color={user.company.primary_color}>
      <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
        <AppBar position="sticky" elevation={0} color="inherit"
          sx={{ bgcolor: (t) => alpha(t.palette.common.white, 0.94), backdropFilter: 'blur(8px)', borderBottom: 1, borderColor: 'divider' }}>
          <Container maxWidth="xl" disableGutters>
            <Toolbar sx={{ gap: 2, minHeight: { xs: 60, sm: 64 } }}>
              {/* Never squeezed: the tabs move to their own row below when there isn't room (see below). */}
              <Box component={RouterLink} to="/home" sx={{ textDecoration: 'none', display: 'flex', flexShrink: 0 }}>
                <CompanyBrand company={user.company} />
              </Box>
              {role === 'admin' && (
                <Typography variant="caption" sx={{ px: 1.25, py: 0.25, borderRadius: 999, bgcolor: 'brand.ink', color: 'common.white', fontWeight: 700, letterSpacing: '0.04em', whiteSpace: 'nowrap' }}>
                  {user.role === 'owner' ? 'OWNER' : 'ADMIN'}
                </Typography>
              )}
              <Box sx={{ flexGrow: 1 }} />
              <Stack direction="row" spacing={0.5} sx={{ display: { xs: 'none', xl: 'flex' } }}>
                {nav.map((n) => <NavButton key={n.to} item={n} active={isActive(n, location.pathname)} count={n.badge?.(counts) ?? 0} />)}
              </Stack>
              <IconButton onClick={(e) => setMenuAnchor(e.currentTarget)} aria-label="Account menu" sx={{ ml: 1 }}>
                <Avatar sx={{ width: 34, height: 34, fontSize: '0.85rem', fontWeight: 700, bgcolor: 'primary.dark' }}>
                  {initials(displayName)}
                </Avatar>
              </IconButton>
            </Toolbar>
            {/* The tabs in their own row, scrolling if needed, below extra-wide screens: beside the company's
                logo, "Powered by" and up to 9 tabs they wouldn't fit on one line. */}
            <Stack direction="row" spacing={0.5} sx={{ display: { xs: 'flex', xl: 'none' }, px: 1.5, pb: 1, overflowX: 'auto' }}>
              {nav.map((n) => <NavButton key={n.to} item={n} active={isActive(n, location.pathname)} count={n.badge?.(counts) ?? 0} />)}
            </Stack>
          </Container>
        </AppBar>

        <Menu anchorEl={menuAnchor} open={menuAnchor !== null} onClose={() => setMenuAnchor(null)}
          anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
          <Box sx={{ px: 2, py: 1, minWidth: 220 }}>
            <Typography sx={{ fontWeight: 650 }}>{displayName}</Typography>
            <Typography variant="body2" color="text.secondary">{user.email}</Typography>
          </Box>
          <Divider />
          {role === 'user' && (
            <MenuItem component={RouterLink} to="/profile" onClick={() => setMenuAnchor(null)}>
              <ListItemIcon><AccountCircleOutlinedIcon fontSize="small" /></ListItemIcon>
              My profile
            </MenuItem>
          )}
          <MenuItem component={RouterLink} to="/change-password" onClick={() => setMenuAnchor(null)}>
            <ListItemIcon><KeyOutlinedIcon fontSize="small" /></ListItemIcon>
            Change password
          </MenuItem>
          {menu.map((m) => (
            <MenuItem key={m.to} component={RouterLink} to={m.to} onClick={() => setMenuAnchor(null)}
              selected={isActive(m, location.pathname)}>
              <ListItemIcon>{m.icon}</ListItemIcon>
              {m.label}
            </MenuItem>
          ))}
          <MenuItem onClick={() => { setMenuAnchor(null); logout() }}>
            <ListItemIcon><LogoutIcon fontSize="small" /></ListItemIcon>
            Sign out
          </MenuItem>
        </Menu>

        <Container maxWidth="lg" sx={{ py: { xs: 2.5, sm: 4 } }}>
          <Outlet />
        </Container>
        {role === 'user' && <SentBackDialog />}
      </Box>
    </CompanyTheme>
  )
}

function NavButton({ item, active, count }: { item: NavItem; active: boolean; count: number }) {
  return (
    <Button
      component={RouterLink}
      to={item.to}
      startIcon={item.icon}
      sx={{
        flexShrink: 0,
        px: 1.5,
        color: active ? 'primary.main' : 'text.secondary',
        bgcolor: (t) => (active ? alpha(t.palette.primary.main, 0.1) : 'transparent'),
        '&:hover': { bgcolor: (t) => (active ? alpha(t.palette.primary.main, 0.16) : alpha(t.palette.brand.ink, 0.05)) },
      }}
    >
      {count > 0
        ? <Badge badgeContent={count} color="error" sx={{ '& .MuiBadge-badge': { right: -10 } }}>{item.label}</Badge>
        : item.label}
    </Button>
  )
}
