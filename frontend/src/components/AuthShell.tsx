// Split-screen frame for signed-out screens (sign in, set password): a dark panel with the brand
// and one line on the left, the form card on the right. On phones the panel becomes a short band
// above the form.
import type { ReactNode } from 'react'
import { Box, Card, CardContent, Stack, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { APP_NAME } from '../brand'
import { Brand } from './Brand'

const PANEL_LINE = 'Your agents kept watch while you were away.'

function HomeLink({ size }: { size: number }) {
  return (
    <Box component={RouterLink} to="/" aria-label={`${APP_NAME} home`} sx={{ display: 'inline-flex', textDecoration: 'none' }}>
      <Brand inverse size={size} />
    </Box>
  )
}

export function AuthShell({ title, subtitle, children, footer }: {
  title: string; subtitle?: ReactNode; children: ReactNode
  /** Shown under the card (e.g. "New to the product? Book a demo"). */
  footer?: ReactNode
}) {
  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', gridTemplateColumns: { xs: '1fr', md: '5fr 6fr' },
      // Phones: the band takes only the height it needs; the form gets the rest.
      gridTemplateRows: { xs: 'auto 1fr', md: '1fr' }, bgcolor: 'brand.mist' }}>
      {/* Dark panel: full height beside the form on wide screens, a short band above it on phones. */}
      <Box component="aside" sx={{
        bgcolor: 'brand.ink', color: 'common.white', display: 'flex', flexDirection: 'column', justifyContent: 'space-between',
        gap: { xs: 3, md: 0 }, px: { xs: 2.5, md: 7 }, py: { xs: 3, md: 7 },
        backgroundImage: (t) => `radial-gradient(circle at 85% 85%, ${t.palette.brand.panel} 0%, ${t.palette.brand.ink} 55%)`,
      }}>
        <HomeLink size={30} />
        <Typography component="p" variant="h3" sx={{ fontSize: { xs: '1.5rem', md: '2.6rem' }, maxWidth: 460, lineHeight: 1.15 }}>
          {PANEL_LINE}
        </Typography>
        <Typography variant="body2" sx={{ color: 'brand.mutedOnDark', display: { xs: 'none', md: 'block' } }}>
          Accounts are created by your company admin.
        </Typography>
      </Box>

      <Box component="main" sx={{ display: 'grid', placeItems: { xs: 'start center', md: 'center' }, px: 2, py: { xs: 3, md: 6 } }}>
        <Stack spacing={2.5} sx={{ width: '100%', maxWidth: 420 }}>
          <Card sx={{ boxShadow: '0 12px 40px rgba(11, 29, 38, 0.08)' }}>
            <CardContent sx={{ p: { xs: 3, sm: 4.5 }, '&:last-child': { pb: { xs: 3, sm: 4.5 } } }}>
              <Typography variant="h4" component="h1" sx={{ fontSize: '1.8rem' }}>{title}</Typography>
              {subtitle && <Typography color="text.secondary" sx={{ mt: 0.75 }}>{subtitle}</Typography>}
              <Box sx={{ mt: 3 }}>{children}</Box>
            </CardContent>
          </Card>
          {footer && <Box sx={{ textAlign: 'center' }}>{footer}</Box>}
        </Stack>
      </Box>
    </Box>
  )
}
