import { useEffect, useState } from 'react'
import type { ReactElement } from 'react'
import {
  AppBar, Avatar, Badge, Box, Button, Container, Divider, IconButton, ListItemIcon, Menu, MenuItem, Stack, Tab, Tabs, Toolbar,
  Typography, alpha,
} from '@mui/material'
import type { Theme } from '@mui/material'
import AccountCircleOutlinedIcon from '@mui/icons-material/AccountCircleOutlined'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import HistoryOutlinedIcon from '@mui/icons-material/HistoryOutlined'
import HomeOutlinedIcon from '@mui/icons-material/HomeOutlined'
import KeyOutlinedIcon from '@mui/icons-material/KeyOutlined'
import LogoutIcon from '@mui/icons-material/Logout'
import NotificationsOutlinedIcon from '@mui/icons-material/NotificationsOutlined'
import { Link as RouterLink, Navigate, Outlet, useLocation } from 'react-router-dom'
import { api } from '../api/client'
import type { PendingCounts } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { homeFor, isAdminRole } from '../auth/roles'
import { groupLink, isActive, locate, MENU_PAGES, visibleNav } from '../navigation'
import type { Counts, NavGroup, Portal } from '../navigation'
import { CompanyBrand, CompanyTheme } from './CompanyBrand'
import { SentBackDialog } from './SentBackDialog'

/** 'auto': whichever portal fits the signed-in person (used by /home, shared by every role). */
type LayoutRole = Portal | 'auto'

const MENU_ICON: Record<string, ReactElement> = {
  '/notifications': <NotificationsOutlinedIcon fontSize="small" />,
  '/admin/audit': <HistoryOutlinedIcon fontSize="small" />,
  '/admin/notifications': <NotificationsOutlinedIcon fontSize="small" />,
}

const ROLE_BADGE = { user: 'CONSULTANT', admin: 'ADMIN', owner: 'OWNER' } as const

const initials = (name: string) =>
  name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join('')

const groupCount = (g: NavGroup, c: Counts) => g.pages.reduce((sum, p) => sum + (p.badge?.(c) ?? 0), 0)

/** Shell for signed-in pages (UI spec 2.1–2.3): company name and role badge, the top links (a menu per
 *  group for admins), the section tabs of the active group, and the account menu. Redirects to sign-in,
 *  or to the password change screen when required. */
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

  // What waits for an admin, for the Work badges. Refreshed on every page change.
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
  const groups = visibleNav(role, user.role, user.company)
  const found = locate(location.pathname)
  const activeGroup = groups.find((g) => g.key === found?.group.key) ?? null
  // The second row: the active group's pages, for admin groups and consultant groups of several pages.
  const sectionTabs = activeGroup && (activeGroup.menu || activeGroup.pages.length > 1) ? activeGroup.pages : []
  const activeTab = sectionTabs.find((p) => isActive(p, location.pathname)) ?? null
  const menu = MENU_PAGES[role].filter((p) => !p.ownerOnly || user.role === 'owner')
  const counts: Counts = { actions: actionCount, pending }
  const links = groups.map((g) => (
    <GroupLink key={g.key} group={g} active={g.key === activeGroup?.key} count={groupCount(g, counts)}
      counts={counts} path={location.pathname} />
  ))

  return (
    <CompanyTheme color={user.company.primary_color}>
      <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
        <AppBar position="sticky" elevation={0} color="inherit"
          sx={{ bgcolor: (t) => alpha(t.palette.common.white, 0.94), backdropFilter: 'blur(8px)', borderBottom: 1, borderColor: 'divider' }}>
          <Container maxWidth="xl" disableGutters>
            <Toolbar sx={{ gap: 2, minHeight: { xs: 60, sm: 64 } }}>
              <Box component={RouterLink} to="/home" sx={{ textDecoration: 'none', display: 'flex', flexShrink: 0 }}>
                <CompanyBrand company={user.company} />
              </Box>
              <Typography variant="caption" sx={{ px: 1.25, py: 0.25, borderRadius: 999, bgcolor: 'brand.ink', color: 'common.white',
                fontWeight: 700, letterSpacing: '0.04em', whiteSpace: 'nowrap', display: { xs: 'none', sm: 'block' } }}>
                {ROLE_BADGE[user.role]}
              </Typography>
              <Box sx={{ flexGrow: 1 }} />
              <Stack component="nav" aria-label="Main" direction="row" spacing={0.5} sx={{ display: { xs: 'none', md: 'flex' } }}>
                {links}
              </Stack>
              <IconButton onClick={(e) => setMenuAnchor(e.currentTarget)} aria-label="Account menu" sx={{ ml: 1 }}>
                <Badge badgeContent={role === 'user' ? actionCount : 0} color="error" overlap="circular">
                  <Avatar sx={{ width: 34, height: 34, fontSize: '0.85rem', fontWeight: 700, bgcolor: 'primary.dark' }}>
                    {initials(displayName)}
                  </Avatar>
                </Badge>
              </IconButton>
            </Toolbar>
            {/* On narrow screens the top links get their own row, scrolling if needed. */}
            <Stack component="nav" aria-label="Main" direction="row" spacing={0.5}
              sx={{ display: { xs: 'flex', md: 'none' }, px: 1.5, pb: 1, overflowX: 'auto' }}>
              {links}
            </Stack>
          </Container>
          {sectionTabs.length > 0 && (
            <Box sx={{ borderTop: 1, borderColor: 'divider' }}>
              <Container maxWidth="xl">
                <Tabs value={activeTab?.to ?? false} variant="scrollable" allowScrollButtonsMobile aria-label={activeGroup!.label}>
                  {sectionTabs.map((p) => {
                    const count = p.badge?.(counts) ?? 0
                    return (
                      <Tab key={p.to} value={p.to} component={RouterLink} to={p.to}
                        aria-current={activeTab?.to === p.to ? 'page' : undefined}
                        label={count > 0 ? <Badge badgeContent={count} color="error" sx={{ '& .MuiBadge-badge': { right: -12 } }}>{p.label}</Badge> : p.label}
                        sx={{ color: 'text.secondary', '&.Mui-selected': { color: 'text.primary' } }} />
                    )
                  })}
                </Tabs>
              </Container>
            </Box>
          )}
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
          {menu.map((m) => {
            const count = m.badge?.(counts) ?? 0
            return (
              <MenuItem key={m.to} component={RouterLink} to={m.to} onClick={() => setMenuAnchor(null)}
                selected={isActive(m, location.pathname)}>
                <ListItemIcon>{MENU_ICON[m.to]}</ListItemIcon>
                {count > 0 ? <Badge badgeContent={count} color="error" sx={{ '& .MuiBadge-badge': { right: -14 } }}>{m.label}</Badge> : m.label}
              </MenuItem>
            )
          })}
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
    </CompanyTheme>
  )
}

const linkSx = (active: boolean) => ({
  flexShrink: 0,
  px: 1.75,
  color: active ? 'primary.main' : 'text.primary',
  bgcolor: (t: Theme) => (active ? alpha(t.palette.primary.main, 0.1) : 'transparent'),
  '&:hover': { bgcolor: (t: Theme) => (active ? alpha(t.palette.primary.main, 0.16) : alpha(t.palette.brand.ink, 0.05)) },
})

const withCount = (label: string, count: number) => (count > 0
  ? <Badge badgeContent={count} color="error" sx={{ '& .MuiBadge-badge': { right: -10 } }}>{label}</Badge>
  : label)

/** A top link: straight to the page (Home, the consultant's links), or a menu of the group's pages (admin groups). */
function GroupLink({ group, active, count, counts, path }: {
  group: NavGroup, active: boolean, count: number, counts: Counts, path: string
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null)
  if (!group.menu) {
    return (
      <Button component={RouterLink} to={groupLink(group)} aria-current={active ? 'page' : undefined}
        startIcon={group.key === 'home' ? <HomeOutlinedIcon fontSize="small" /> : undefined} sx={linkSx(active)}>
        {withCount(group.label, count)}
      </Button>
    )
  }
  const id = `nav-menu-${group.key}`
  return (
    <>
      <Button onClick={(e) => setAnchor(e.currentTarget)} endIcon={<ExpandMoreIcon fontSize="small" />} sx={linkSx(active)}
        aria-haspopup="true" aria-expanded={anchor ? 'true' : undefined} aria-controls={anchor ? id : undefined}>
        {withCount(group.label, count)}
      </Button>
      <Menu id={id} anchorEl={anchor} open={anchor !== null} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
        slotProps={{ paper: { sx: { mt: 1, minWidth: 320, maxWidth: 380, borderRadius: 2.5 } } }}>
        {group.heading && (
          <Typography variant="caption" component="div"
            sx={{ px: 2, pt: 1, pb: 0.5, fontWeight: 800, letterSpacing: '0.08em', color: 'text.secondary' }}>
            {group.heading.toUpperCase()}
          </Typography>
        )}
        {group.pages.map((p) => {
          const n = p.badge?.(counts) ?? 0
          return (
            <MenuItem key={p.to} component={RouterLink} to={p.to} onClick={() => setAnchor(null)} selected={isActive(p, path)}
              sx={{ display: 'block', whiteSpace: 'normal', py: 1.25 }}>
              <Stack direction="row" spacing={1} sx={{ justifyContent: 'space-between', alignItems: 'center' }}>
                <Typography sx={{ fontWeight: 700 }}>{p.label}</Typography>
                {n > 0 && <Badge badgeContent={n} color="error" sx={{ mr: 1 }} />}
              </Stack>
              {p.description && <Typography variant="body2" color="text.secondary">{p.description}</Typography>}
            </MenuItem>
          )
        })}
      </Menu>
    </>
  )
}
