// Frame for every public Kalven page: header with the original logo, tagline and menus (a drawer
// on phones), the page itself, and the footer. Signed-in visitors see a "Go to app" button.
import { Fragment, Suspense, useEffect, useState } from 'react'
import type { MouseEvent } from 'react'
import {
  AppBar, Box, Button, Card, CardContent, Container, Divider, Drawer, IconButton, LinearProgress, Link, List, ListItemButton, ListItemText,
  ListSubheader, Menu, MenuItem, Stack, Toolbar, Typography,
} from '@mui/material'
import CloseIcon from '@mui/icons-material/Close'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import MenuIcon from '@mui/icons-material/Menu'
import { Link as RouterLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { homeFor } from '../auth/roles'
import { BLUE, EXPLORE, FOOTER_LINKS, NAV, NAVY, isGroup } from './nav'
import type { NavMenu } from './nav'
import { kalvenPath } from './paths'

/** The original Kalven logo image, unchanged. */
export function KalvenLogo({ height = 50 }: { height?: number }) {
  return <Box component="img" src="/kalven/logo.jpg" alt="Kalven Technologies, Inc" sx={{ height, width: 'auto', display: 'block' }} />
}

function DesktopMenu({ menu, active }: { menu: NavMenu; active: boolean }) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null)
  const sx = { color: NAVY, fontWeight: 600, px: 1.25, borderRadius: 1.5, bgcolor: active ? 'rgba(24, 51, 118, 0.07)' : undefined }
  if (!menu.items) return <Button component={RouterLink} to={kalvenPath(menu.to!)} sx={sx}>{menu.label}</Button>
  const close = () => setAnchor(null)
  return (
    <>
      <Button sx={sx} endIcon={<ExpandMoreIcon />} aria-haspopup="true" aria-expanded={Boolean(anchor)}
        onClick={(e: MouseEvent<HTMLElement>) => setAnchor(e.currentTarget)}>
        {menu.label}
      </Button>
      <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={close} slotProps={{ paper: { sx: { minWidth: 230 } } }}>
        {menu.items.map((item) => isGroup(item) ? (
          <Fragment key={item.label}>
            <ListSubheader sx={{ lineHeight: '32px', color: BLUE, fontWeight: 700 }}>{item.label}</ListSubheader>
            {item.links.map((l) => (
              <MenuItem key={l.to} component={RouterLink} to={kalvenPath(l.to)} onClick={close} sx={{ pl: 3.5 }}>{l.label}</MenuItem>
            ))}
            <Divider />
          </Fragment>
        ) : (
          <MenuItem key={item.to} component={RouterLink} to={kalvenPath(item.to)} onClick={close}>{item.label}</MenuItem>
        ))}
      </Menu>
    </>
  )
}

function MobileNav({ open, onClose }: { open: boolean; onClose: () => void }) {
  const link = (to: string, label: string, indent = 2) => (
    <ListItemButton key={to} component={RouterLink} to={kalvenPath(to)} onClick={onClose} sx={{ pl: indent }}>
      <ListItemText primary={label} />
    </ListItemButton>
  )
  return (
    <Drawer anchor="right" open={open} onClose={onClose} slotProps={{ paper: { sx: { width: 300 } } }}>
      <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', p: 1.5 }}>
        <KalvenLogo height={40} />
        <IconButton onClick={onClose} aria-label="Close menu"><CloseIcon /></IconButton>
      </Stack>
      <Divider />
      <List dense>
        {NAV.map((menu) => !menu.items ? link(menu.to!, menu.label) : (
          <Fragment key={menu.label}>
            <ListSubheader sx={{ color: NAVY, fontWeight: 700 }}>{menu.label}</ListSubheader>
            {menu.items.map((item) => isGroup(item)
              ? [<ListSubheader key={item.label} sx={{ pl: 3, color: BLUE, lineHeight: '30px' }}>{item.label}</ListSubheader>,
                ...item.links.map((l) => link(l.to, l.label, 4.5))]
              : link(item.to, item.label, 3))}
          </Fragment>
        ))}
      </List>
    </Drawer>
  )
}

/** The original site's Explore links (sidebar on content pages, a card on the home page). */
export function ExploreCard() {
  return (
    <Card>
      <CardContent>
        <Typography variant="overline" sx={{ color: NAVY }}>Explore</Typography>
        <Stack divider={<Divider />} sx={{ mt: 1 }}>
          {EXPLORE.map((e) => (
            <Link key={e.to} component={RouterLink} to={kalvenPath(e.to)} underline="hover" sx={{ py: 1.1, color: BLUE, fontWeight: 500 }}>
              {e.label}
            </Link>
          ))}
        </Stack>
      </CardContent>
    </Card>
  )
}

export function SiteFooter() {
  return (
    <Box component="footer" sx={{ borderTop: 1, borderColor: 'divider', bgcolor: '#fff' }}>
      <Container maxWidth="lg" sx={{ py: 4 }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'center' }, justifyContent: 'space-between' }}>
          <KalvenLogo height={40} />
          <Stack direction="row" spacing={1.5} divider={<Typography color="text.disabled">|</Typography>}>
            {FOOTER_LINKS.map((l) => (
              <Link key={l.to} component={RouterLink} to={kalvenPath(l.to)} underline="hover" color="text.secondary">{l.label}</Link>
            ))}
          </Stack>
          <Typography variant="body2" color="text.secondary">© Kalven Technologies, Inc. All Rights Reserved.</Typography>
        </Stack>
      </Container>
    </Box>
  )
}

const isUnder = (menu: NavMenu, path: string) =>
  menu.to === path || (menu.items ?? []).some((i) => (isGroup(i) ? i.links.some((l) => l.to === path) : i.to === path))

export function SiteLayout() {
  const { user } = useAuth()
  const { pathname } = useLocation()
  const [drawer, setDrawer] = useState(false)

  useEffect(() => { window.scrollTo(0, 0) }, [pathname])

  return (
    <Box sx={{ minHeight: '100vh', display: 'flex', flexDirection: 'column', bgcolor: '#fff' }}>
      <AppBar position="sticky" elevation={0} color="inherit" sx={{ bgcolor: '#fff', borderBottom: 1, borderColor: 'divider' }}>
        <Container maxWidth="lg">
          <Toolbar disableGutters sx={{ gap: 2, minHeight: { xs: 68, md: 76 } }}>
            <Box component={RouterLink} to={kalvenPath('/')} sx={{ display: 'flex' }} aria-label="Kalven Technologies home">
              <KalvenLogo />
            </Box>
            <Box component="img" src="/kalven/solve.gif" alt="Solve. Innovate. Invent"
              sx={{ width: 125, height: 'auto', display: { xs: 'none', sm: 'block' } }} />
            <Stack direction="row" sx={{ flex: 1, justifyContent: 'center', display: { xs: 'none', lg: 'flex' } }}>
              {NAV.map((menu) => <DesktopMenu key={menu.label} menu={menu} active={isUnder(menu, pathname)} />)}
            </Stack>
            <Box sx={{ flex: { xs: 1, lg: 0 } }} />
            <Button component={RouterLink} to={user ? homeFor(user.role) : '/signin'} variant="contained"
              sx={{ bgcolor: NAVY, whiteSpace: 'nowrap', '&:hover': { bgcolor: BLUE } }}>
              {user ? 'Go to app' : 'Sign in'}
            </Button>
            <IconButton onClick={() => setDrawer(true)} aria-label="Open menu" sx={{ display: { lg: 'none' }, color: NAVY }}>
              <MenuIcon />
            </IconButton>
          </Toolbar>
        </Container>
      </AppBar>
      <MobileNav open={drawer} onClose={() => setDrawer(false)} />

      <Box component="main" sx={{ flex: 1 }}>
        <Suspense fallback={<LinearProgress />}>
          <Outlet />
        </Suspense>
      </Box>
      <SiteFooter />
    </Box>
  )
}
