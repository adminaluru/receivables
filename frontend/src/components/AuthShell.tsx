// Two-panel frame for signed-out screens (sign in, set password): brand story on the left
// (hidden on phones), the form card on the right.
import type { ReactNode } from 'react'
import { Box, Card, CardContent, Stack, Typography } from '@mui/material'
import ReceiptLongOutlinedIcon from '@mui/icons-material/ReceiptLongOutlined'
import ScheduleOutlinedIcon from '@mui/icons-material/ScheduleOutlined'
import FactCheckOutlinedIcon from '@mui/icons-material/FactCheckOutlined'
import { Link as RouterLink } from 'react-router-dom'
import { Brand } from './Brand'

const FEATURES = [
  { icon: <ReceiptLongOutlinedIcon />, title: 'Snap receipts', text: 'AI reads the photo; you check it and confirm.' },
  { icon: <ScheduleOutlinedIcon />, title: 'Log hours', text: 'Regular and overtime split automatically, with pay.' },
  { icon: <FactCheckOutlinedIcon />, title: 'Get approved', text: 'Submit each week to your admin in a click.' },
]

/** The Kalven logo (on its own white tile, as the image has a white background); back to the public site. */
function KalvenHomeLink() {
  return (
    <Box component={RouterLink} to="/welcome" aria-label="Kalven Technologies home" title="Back to Kalven Technologies home"
      sx={{
        display: 'inline-flex', p: 1.25, borderRadius: 2, bgcolor: '#fff', boxShadow: '0 4px 14px rgba(22, 33, 58, 0.15)',
        transition: 'transform .15s', '&:hover': { transform: 'translateY(-1px)' },
      }}>
      <Box component="img" src="/kalven/logo.jpg" alt="Kalven Technologies, Inc" sx={{ height: 44, width: 'auto', display: 'block' }} />
    </Box>
  )
}

export function AuthShell({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, bgcolor: 'background.default' }}>
      <Box sx={{
        display: { xs: 'none', md: 'flex' }, flexDirection: 'column', justifyContent: 'space-between', p: 6, color: '#fff',
        background: 'linear-gradient(150deg, #2f5bd3 0%, #1f3f9e 55%, #16213a 100%)',
      }}>
        <Stack spacing={3} sx={{ alignItems: 'flex-start' }}>
          <KalvenHomeLink />
          <Brand size={36} inverse />
        </Stack>
        <Stack spacing={3} sx={{ maxWidth: 420 }}>
          <Typography variant="h4" sx={{ color: '#fff' }}>Expenses and hours, in one place.</Typography>
          {FEATURES.map((f) => (
            <Stack key={f.title} direction="row" spacing={2} sx={{ alignItems: 'flex-start' }}>
              <Box sx={{ p: 1, borderRadius: 2, bgcolor: 'rgba(255,255,255,0.12)', display: 'flex' }}>{f.icon}</Box>
              <div>
                <Typography sx={{ fontWeight: 650 }}>{f.title}</Typography>
                <Typography sx={{ opacity: 0.8 }}>{f.text}</Typography>
              </div>
            </Stack>
          ))}
        </Stack>
        <Typography variant="caption" sx={{ opacity: 0.6 }}>Accounts are created by your administrator.</Typography>
      </Box>

      <Box sx={{ display: 'grid', placeItems: 'center', px: 2, py: 4 }}>
        <Stack spacing={3} sx={{ width: '100%', maxWidth: 400 }}>
          <Stack spacing={2} sx={{ display: { xs: 'flex', md: 'none' }, alignItems: 'center' }}>
            <KalvenHomeLink />
            <Brand size={34} />
          </Stack>
          <Card sx={{ boxShadow: '0 8px 30px rgba(22, 33, 58, 0.08)' }}>
            <CardContent sx={{ p: { xs: 3, sm: 4 } }}>
              <Typography variant="h5" component="h1">{title}</Typography>
              {subtitle && <Typography color="text.secondary" sx={{ mt: 0.5, mb: 1 }}>{subtitle}</Typography>}
              <Box sx={{ mt: 2.5 }}>{children}</Box>
            </CardContent>
          </Card>
        </Stack>
      </Box>
    </Box>
  )
}
