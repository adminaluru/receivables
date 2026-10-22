import { useState } from 'react'
import type { ReactElement } from 'react'
import {
  AppBar, Avatar, Box, Button, Container, Divider, IconButton, ListItemIcon, Menu, MenuItem, Stack, Toolbar, Typography,
} from '@mui/material'
import AccountBalanceWalletOutlinedIcon from '@mui/icons-material/AccountBalanceWalletOutlined'
import AccountCircleOutlinedIcon from '@mui/icons-material/AccountCircleOutlined'
import AssessmentOutlinedIcon from '@mui/icons-material/AssessmentOutlined'
import CloudUploadOutlinedIcon from '@mui/icons-material/CloudUploadOutlined'
import DashboardOutlinedIcon from '@mui/icons-material/DashboardOutlined'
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
import { useAuth } from '../auth/AuthContext'
import { homeFor, isAdminRole } from '../auth/roles'
import { Brand } from './Brand'
import { SentBackDialog } from './SentBackDialog'

/** Which side of the app a layout serves. The admin portal is open to admins and the super admin. */
type Portal = 'user' | 'admin'

interface NavItem {
  to: string
  label: string
  icon: ReactElement
  /** Other paths that belong to this section (for the active highlight). */
  match?: string[]
  /** Shown to the super admin only. */
  superOnly?: boolean
}

const NAV: Record<Portal, NavItem[]> = {
  user: [
    { to: '/profile', label: 'My profile', icon: <AccountCircleOutlinedIcon fontSize="small" /> },
    { to: '/overview', label: 'Overview', icon: <DashboardOutlinedIcon fontSize="small" /> },
    { to: '/report', label: 'Weekly report', icon: <AssessmentOutlinedIcon fontSize="small" /> },
    { to: '/upload', label: 'Upload', icon: <CloudUploadOutlinedIcon fontSize="small" /> },
    { to: '/receipts', label: 'Expenses', icon: <ReceiptLongOutlinedIcon fontSize="small" />, match: ['/receipts/'] },
    { to: '/timesheets', label: 'Timesheets', icon: <ScheduleOutlinedIcon fontSize="small" /> },
  ],
  admin: [
    { to: '/admin', label: 'Users', icon: <PeopleOutlineIcon fontSize="small" />, match: ['/admin/users/'] },
    { to: '/admin/approvals', label: 'Approvals', icon: <FactCheckOutlinedIcon fontSize="small" />, match: ['/admin/timesheets/'] },
    { to: '/admin/advances', label: 'Advances', icon: <AccountBalanceWalletOutlinedIcon fontSize="small" /> },
    { to: '/admin/inquiries', label: 'Inquiries', icon: <MailOutlinedIcon fontSize="small" /> },
    { to: '/admin/activity', label: 'Activity', icon: <InsightsOutlinedIcon fontSize="small" /> },
    { to: '/admin/audit', label: 'Audit', icon: <HistoryOutlinedIcon fontSize="small" /> },
    { to: '/admin/notifications', label: 'Notifications', icon: <NotificationsOutlinedIcon fontSize="small" />, superOnly: true },
  ],
}

const isActive = (item: NavItem, path: string) =>
  path === item.to || (item.match ?? []).some((prefix) => path.startsWith(prefix))

const initials = (name: string) =>
  name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join('')

/** Shell for signed-in pages. Redirects to login, or to the password change screen when required. */
export function Layout({ role }: { role: Portal }) {
  const { user, loading, logout } = useAuth()
  const location = useLocation()
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null)

  if (loading) return null
  // Signed-out visitors to the home page see the public landing page; deep links go to sign-in.
  if (!user) return location.pathname === '/'
    ? <Navigate to="/welcome" replace />
    : <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (user.must_change_password) return <Navigate to="/change-password" replace />
  const allowed = role === 'admin' ? isAdminRole(user.role) : user.role === 'user'
  if (!allowed) return <Navigate to={homeFor(user.role)} replace />

  const displayName = user.full_name || user.email
  const nav = NAV[role].filter((n) => !n.superOnly || user.role === 'super_admin')

  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
      <AppBar position="sticky" elevation={0} color="inherit"
        sx={{ bgcolor: 'rgba(255,255,255,0.92)', backdropFilter: 'blur(8px)', borderBottom: 1, borderColor: 'divider' }}>
        <Container maxWidth="lg" disableGutters>
          <Toolbar sx={{ gap: 2, minHeight: { xs: 60, sm: 64 } }}>
            <Box component={RouterLink} to={role === 'admin' ? '/admin' : '/profile'} sx={{ textDecoration: 'none', display: 'flex' }}>
              <Brand size={30} />
            </Box>
            {role === 'admin' && (
              <Typography variant="caption" sx={{ px: 1, py: 0.25, borderRadius: 1, bgcolor: 'primary.main', color: '#fff', fontWeight: 700 }}>
                {user.role === 'super_admin' ? 'SUPER ADMIN' : 'ADMIN'}
              </Typography>
            )}
            <Box sx={{ flexGrow: 1 }} />
            <Stack direction="row" spacing={0.5} sx={{ display: { xs: 'none', md: 'flex' } }}>
              {nav.map((n) => <NavButton key={n.to} item={n} active={isActive(n, location.pathname)} />)}
            </Stack>
            <IconButton onClick={(e) => setMenuAnchor(e.currentTarget)} aria-label="Account menu" sx={{ ml: 1 }}>
              <Avatar sx={{ width: 34, height: 34, fontSize: '0.85rem', fontWeight: 700, bgcolor: 'primary.dark' }}>
                {initials(displayName)}
              </Avatar>
            </IconButton>
          </Toolbar>
          {/* Compact nav row on phones and small tablets */}
          <Stack direction="row" spacing={0.5} sx={{ display: { xs: 'flex', md: 'none' }, px: 1.5, pb: 1, overflowX: 'auto' }}>
            {nav.map((n) => <NavButton key={n.to} item={n} active={isActive(n, location.pathname)} />)}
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
        <MenuItem component={RouterLink} to="/change-password" onClick={() => setMenuAnchor(null)}>
          <ListItemIcon><KeyOutlinedIcon fontSize="small" /></ListItemIcon>
          Change password
        </MenuItem>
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
  )
}

function NavButton({ item, active }: { item: NavItem; active: boolean }) {
  return (
    <Button
      component={RouterLink}
      to={item.to}
      startIcon={item.icon}
      sx={{
        flexShrink: 0,
        px: 1.5,
        color: active ? 'primary.main' : 'text.secondary',
        bgcolor: active ? 'rgba(47, 91, 211, 0.08)' : 'transparent',
        '&:hover': { bgcolor: active ? 'rgba(47, 91, 211, 0.12)' : 'rgba(22, 33, 58, 0.04)' },
      }}
    >
      {item.label}
    </Button>
  )
}
