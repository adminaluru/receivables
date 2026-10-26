// Home page of the Kalven Technologies public site, rebuilt from kalventech.com: vision, service
// pillars, company profile, Explore links and Customer Speak, plus the way into the product (APP_NAME).
// Rendered inside SiteLayout (header and footer); every link stays inside this app.
import { Box, Button, Card, CardContent, Container, Stack, Typography } from '@mui/material'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import ComputerOutlinedIcon from '@mui/icons-material/ComputerOutlined'
import LocalShippingOutlinedIcon from '@mui/icons-material/LocalShippingOutlined'
import AccountTreeOutlinedIcon from '@mui/icons-material/AccountTreeOutlined'
import PrecisionManufacturingOutlinedIcon from '@mui/icons-material/PrecisionManufacturingOutlined'
import ReceiptLongOutlinedIcon from '@mui/icons-material/ReceiptLongOutlined'
import ScheduleOutlinedIcon from '@mui/icons-material/ScheduleOutlined'
import FactCheckOutlinedIcon from '@mui/icons-material/FactCheckOutlined'
import FormatQuoteIcon from '@mui/icons-material/FormatQuote'
import { Link as RouterLink } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { homeFor } from '../auth/roles'
import { APP_NAME } from '../brand'
import { BLUE, NAVY, SKY } from './nav'
import { kalvenPath } from './paths'
import { ExploreCard } from './SiteLayout'

const PILLARS = [
  { icon: <ComputerOutlinedIcon />, title: 'Technology', to: '/services/technology',
    text: 'Object-oriented n-tier, component based, Adaptive Distributed Computing (ADC) solutions.' },
  { icon: <LocalShippingOutlinedIcon />, title: 'Supply Chain', to: '/services/supply-chain',
    text: 'Supply chain solutions that strengthen the business value chain.' },
  { icon: <AccountTreeOutlinedIcon />, title: 'BPM', to: '/services/bpm',
    text: 'Business Process Management solutions for various industries.' },
  { icon: <PrecisionManufacturingOutlinedIcon />, title: 'Operations', to: '/services/operations/business',
    text: 'Business, Industrial and Quality operations management.' },
]

const APP_FEATURES = [
  { icon: <ReceiptLongOutlinedIcon />, title: 'Snap receipts', text: 'AI reads the photo; you check it and confirm.' },
  { icon: <ScheduleOutlinedIcon />, title: 'Log hours', text: 'Regular and overtime split automatically, with pay.' },
  { icon: <FactCheckOutlinedIcon />, title: 'Get approved', text: 'Submit each week to your admin in a click.' },
]

function SectionTitle({ children }: { children: string }) {
  return (
    <Typography variant="h5" component="h2" sx={{ color: NAVY, mb: 2.5, '&::after': {
      content: '""', display: 'block', width: 48, height: 3, mt: 1, borderRadius: 2, bgcolor: SKY,
    } }}>
      {children}
    </Typography>
  )
}

export function KalvenHomePage() {
  const { user } = useAuth()

  return (
    <>
      {/* Hero: Kalven's vision statement and the way into the app */}
      <Box sx={{ color: '#fff', background: `linear-gradient(135deg, ${NAVY} 0%, ${BLUE} 55%, ${SKY} 100%)` }}>
        <Container maxWidth="lg" sx={{ py: { xs: 6, md: 9 } }}>
          <Box sx={{ display: 'grid', gap: { xs: 4, md: 6 }, gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: '1.2fr 1fr' }, alignItems: 'center' }}>
            <Stack spacing={3}>
              <Typography variant="overline" sx={{ opacity: 0.85 }}>Solve. Innovate. Invent</Typography>
              <Typography variant="h3" component="h1" sx={{ color: '#fff', fontSize: { xs: '2.2rem', md: '3.2rem' }, lineHeight: 1.15 }}>
                Talent, Teamwork, Technology (T3)
              </Typography>
              <Typography sx={{ opacity: 0.9, maxWidth: 560 }}>
                {APP_NAME} by Kalven Technologies, Inc: expenses and hours, in one place.
              </Typography>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
                <Button component={RouterLink} to={user ? homeFor(user.role) : '/signin'} size="large" variant="contained"
                  endIcon={<ArrowForwardIcon />} sx={{ bgcolor: '#fff', color: NAVY, '&:hover': { bgcolor: '#e8eefb' } }}>
                  {user ? `Go to ${APP_NAME}` : `Sign in to ${APP_NAME}`}
                </Button>
                <Button component={RouterLink} to={kalvenPath('/company/profile')} size="large" variant="outlined"
                  sx={{ color: '#fff', borderColor: 'rgba(255,255,255,0.6)', '&:hover': { borderColor: '#fff', bgcolor: 'rgba(255,255,255,0.08)' } }}>
                  About Kalven
                </Button>
              </Stack>
            </Stack>
            <Stack spacing={1.5}>
              {APP_FEATURES.map((f) => (
                <Stack key={f.title} direction="row" spacing={2} sx={{
                  alignItems: 'center', p: 2, borderRadius: 2, bgcolor: 'rgba(255,255,255,0.1)', border: '1px solid rgba(255,255,255,0.18)',
                }}>
                  <Box sx={{ p: 1, borderRadius: 2, bgcolor: 'rgba(255,255,255,0.15)', display: 'flex' }}>{f.icon}</Box>
                  <div>
                    <Typography sx={{ fontWeight: 650 }}>{f.title}</Typography>
                    <Typography variant="body2" sx={{ opacity: 0.85 }}>{f.text}</Typography>
                  </div>
                </Stack>
              ))}
            </Stack>
          </Box>
        </Container>
      </Box>

      {/* Industry solutions: the four service shortcuts from the Kalven home page */}
      <Container maxWidth="lg" sx={{ py: { xs: 6, md: 8 } }}>
        <SectionTitle>Industry Solutions</SectionTitle>
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: 'repeat(4, 1fr)' } }}>
          {PILLARS.map((p) => (
            <Card key={p.title} component={RouterLink} to={kalvenPath(p.to)} sx={{
              textDecoration: 'none', transition: 'transform .15s, box-shadow .15s',
              '&:hover': { transform: 'translateY(-2px)', boxShadow: '0 10px 24px rgba(24, 51, 118, 0.12)' },
            }}>
              <CardContent>
                <Box sx={{ display: 'inline-flex', p: 1.25, borderRadius: 2, bgcolor: 'rgba(0, 114, 188, 0.1)', color: SKY, mb: 1.5 }}>{p.icon}</Box>
                <Typography variant="h6" sx={{ color: NAVY }}>{p.title}</Typography>
                <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{p.text}</Typography>
              </CardContent>
            </Card>
          ))}
        </Box>
      </Container>

      {/* Company profile, Explore and Customer Speak */}
      <Box sx={{ bgcolor: '#f5f7fb', borderTop: 1, borderColor: 'divider' }}>
        <Container maxWidth="lg" sx={{ py: { xs: 6, md: 8 } }}>
          <Box sx={{ display: 'grid', gap: { xs: 4, md: 5 }, gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: '2fr 1fr' } }}>
            <div>
              <SectionTitle>Company Profile</SectionTitle>
              <Box component="img" src="/kalven/banner.png" alt="Kalven vision: Talent, Teamwork and Technology (T3)"
                sx={{ width: '100%', height: 'auto', borderRadius: 2, display: 'block', mb: 3 }} />
              <Stack spacing={2} sx={{ color: 'text.secondary', lineHeight: 1.7 }}>
                <Typography>
                  Kalven Technologies, Inc is a leading provider of object-oriented n-tier Component based, Adaptive Distributed
                  Computing (ADC) solutions, Supply Chain, Operations and Business Process Management Solutions to various industries.
                </Typography>
                <Typography>
                  Kalven was started with an objective of assisting clients in achieving mission critical business objectives with
                  state-of-the-art technologies and maximize their ability to deliver value to their customers, business value chain
                  partners. As a diversification strategy, Kalven diversified its Business Units by including Supply Chain, Operations
                  Management, Business Process Management in its product portfolio.
                </Typography>
              </Stack>
              <Button component={RouterLink} to={kalvenPath('/company/profile')} endIcon={<ArrowForwardIcon />} sx={{ mt: 2, color: SKY, px: 0 }}>
                Read more
              </Button>
            </div>

            <Stack spacing={3}>
              <ExploreCard />
              <Card sx={{ bgcolor: NAVY, color: '#fff', border: 0 }}>
                <CardContent>
                  <Typography variant="overline" sx={{ opacity: 0.8 }}>Customer Speak</Typography>
                  <FormatQuoteIcon sx={{ display: 'block', fontSize: 36, opacity: 0.4, mt: 0.5 }} />
                  <Typography sx={{ fontSize: '1.05rem', lineHeight: 1.6 }}>
                    I have been extremely pleased. These projects result in millions of dollars of annual savings.
                  </Typography>
                  <Typography sx={{ mt: 2, fontWeight: 650 }}>Alexander Lach</Typography>
                  <Typography variant="body2" sx={{ opacity: 0.75 }}>Motorola</Typography>
                  <Button component={RouterLink} to={kalvenPath('/customers/testimonials')} size="small" endIcon={<ArrowForwardIcon />}
                    sx={{ mt: 1.5, color: '#fff', px: 0 }}>Read more</Button>
                </CardContent>
              </Card>
            </Stack>
          </Box>
        </Container>
      </Box>
    </>
  )
}
