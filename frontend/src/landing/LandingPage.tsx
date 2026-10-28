// The product's public home page at "/". Sections, in order: header, hero, the line, one invoice's
// journey, your team, contracts to rules, promises, let's begin (forms), footer. All words live in
// content.ts. Signed-in visitors see "Open app" in place of "Sign in".
import { useEffect } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Card, CardContent, Chip, Container, GlobalStyles, Link, Stack, Typography } from '@mui/material'
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutlineOutlined'
import { Link as RouterLink, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { homeFor } from '../auth/roles'
import { APP_NAME, COPYRIGHT_YEAR, LEGAL_NAME } from '../brand'
import { Brand } from '../components/Brand'
import { HERO, JOURNEY, KEEP_DOING, NAV_LINKS, PROMISES, RULE_CARDS, STOP_DOING } from './content'
import { LeadForms } from './LeadForms'
import { RouteLine } from './RouteLine'

const HEADER_HEIGHT = 72

/** Buttons on dark backgrounds: teal accent with ink text (9:1), and a white outline. */
const ON_DARK_PRIMARY = { bgcolor: 'brand.accent', color: 'brand.ink', '&:hover': { bgcolor: 'common.white' } } as const
const ON_DARK_OUTLINE = { color: 'common.white', borderColor: 'brand.mutedOnDark', '&:hover': { borderColor: 'common.white', bgcolor: 'rgba(255,255,255,0.06)' } } as const

function Section({ id, tone = 'light', title, eyebrow, intro, children }: {
  id: string; tone?: 'light' | 'mist' | 'dark'; title: string; eyebrow?: string; intro?: ReactNode; children: ReactNode
}) {
  const dark = tone === 'dark'
  return (
    <Box component="section" id={id} aria-labelledby={`${id}-title`}
      sx={{ scrollMarginTop: HEADER_HEIGHT, py: { xs: 8, md: 12 },
        bgcolor: dark ? 'brand.ink' : tone === 'mist' ? 'brand.mist' : 'common.white',
        color: dark ? 'common.white' : 'text.primary' }}>
      <Container maxWidth="lg">
        {eyebrow && (
          <Typography variant="overline" component="p" sx={{ color: dark ? 'brand.accent' : 'brand.tealDark' }}>{eyebrow}</Typography>
        )}
        <Typography id={`${id}-title`} variant="h3" component="h2" sx={{ fontSize: { xs: '1.9rem', md: '2.6rem' }, maxWidth: 820 }}>
          {title}
        </Typography>
        {intro && (
          <Typography sx={{ mt: 2, maxWidth: 680, fontSize: '1.1rem', color: dark ? 'brand.mutedOnDark' : 'text.secondary' }}>
            {intro}
          </Typography>
        )}
        <Box sx={{ mt: { xs: 5, md: 7 } }}>{children}</Box>
      </Container>
    </Box>
  )
}

function SignInButton({ variant }: { variant: 'header' | 'footer' }) {
  const { user } = useAuth()
  const to = user ? homeFor(user.role) : '/signin'
  const label = user ? 'Open app' : 'Sign in'
  if (variant === 'footer') return <Link component={RouterLink} to={to} sx={{ color: 'brand.mutedOnDark' }}>{label}</Link>
  return <Button component={RouterLink} to={to} variant="outlined" sx={ON_DARK_OUTLINE}>{label}</Button>
}

/** Section links glide to their target, unless the visitor asked for reduced motion. */
export function SmoothScroll() {
  return <GlobalStyles styles={{ '@media (prefers-reduced-motion: no-preference)': { html: { scrollBehavior: 'smooth' } } }} />
}

export function Header() {
  return (
    <Box component="header" sx={{ position: 'sticky', top: 0, zIndex: 10, bgcolor: 'brand.ink', borderBottom: 1, borderColor: 'brand.panel' }}>
      <Container maxWidth="lg">
        <Stack direction="row" spacing={2} sx={{ height: HEADER_HEIGHT, alignItems: 'center' }}>
          <Box component={RouterLink} to="/" aria-label={`${APP_NAME} home`} sx={{ display: 'flex', textDecoration: 'none' }}>
            <Brand inverse size={30} />
          </Box>
          <Box component="nav" aria-label="Page sections" sx={{ flexGrow: 1, display: { xs: 'none', md: 'flex' }, justifyContent: 'center', gap: 3 }}>
            {NAV_LINKS.map((l) => (
              <Link key={l.href} href={l.href} sx={{ color: 'brand.mutedOnDark', fontWeight: 600, '&:hover': { color: 'common.white' } }}>
                {l.label}
              </Link>
            ))}
          </Box>
          <Box sx={{ flexGrow: { xs: 1, md: 0 } }} />
          <SignInButton variant="header" />
          <Button href="/#contact" variant="contained" sx={{ ...ON_DARK_PRIMARY, display: { xs: 'none', sm: 'inline-flex' } }}>
            Book a demo
          </Button>
        </Stack>
      </Container>
    </Box>
  )
}

function Hero() {
  return (
    <Box component="section" aria-labelledby="hero-title" sx={{ bgcolor: 'brand.ink', color: 'common.white', pt: { xs: 8, md: 14 }, pb: { xs: 10, md: 16 } }}>
      <Container maxWidth="lg">
        <Typography variant="overline" component="p" sx={{ color: 'brand.accent' }}>{HERO.eyebrow}</Typography>
        <Typography id="hero-title" variant="h1" sx={{ mt: 2, maxWidth: 900, fontSize: { xs: '2.6rem', sm: '3.4rem', md: '4.4rem' }, lineHeight: 1.05 }}>
          {HERO.title}
        </Typography>
        <Typography sx={{ mt: 3, maxWidth: 680, fontSize: { xs: '1.1rem', md: '1.25rem' }, color: 'brand.mutedOnDark' }}>
          {APP_NAME} {HERO.sub}
        </Typography>
        <Typography sx={{ mt: 2.5, fontWeight: 700, fontSize: '1.15rem' }}>{HERO.tagline}</Typography>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ mt: 5, alignItems: { xs: 'stretch', sm: 'center' } }}>
          <Button href="/#contact" variant="contained" size="large" sx={ON_DARK_PRIMARY}>Book a demo</Button>
          <Button href="/#journey" variant="outlined" size="large" sx={ON_DARK_OUTLINE}>Follow one invoice</Button>
        </Stack>
      </Container>
    </Box>
  )
}

function Journey() {
  return (
    <Box component="ol" sx={{ listStyle: 'none', m: 0, p: 0, display: 'grid', gap: 3,
      gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: 'repeat(3, 1fr)' } }}>
      {JOURNEY.map((step, i) => (
        <Card component="li" key={step.title}>
          <CardContent>
            <Typography variant="mono" sx={{ color: 'brand.tealDark', fontSize: '0.9rem' }}>{String(i + 1).padStart(2, '0')}</Typography>
            <Typography component="h3" sx={{ fontWeight: 800, fontSize: '1.2rem', mt: 1 }}>{step.title}</Typography>
            <Typography color="text.secondary" sx={{ mt: 1, mb: 2 }}>{step.text}</Typography>
            <Chip label={step.who} variant="outlined" sx={{ borderColor: 'brand.teal', color: 'brand.tealDark' }} />
          </CardContent>
        </Card>
      ))}
    </Box>
  )
}

function YourTeam() {
  return (
    <Box sx={{ display: 'grid', gap: 3, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, alignItems: 'stretch' }}>
      <Card>
        <CardContent>
          <Typography component="h3" variant="overline" sx={{ color: 'text.secondary' }}>Stop doing</Typography>
          <Box component="ul" sx={{ listStyle: 'none', p: 0, m: 0, mt: 1 }}>
            {STOP_DOING.map((item) => (
              <Typography component="li" key={item} sx={{ py: 1.25, borderBottom: 1, borderColor: 'divider',
                color: 'text.secondary', textDecoration: 'line-through', textDecorationColor: (t) => t.palette.brand.critical.text,
                textDecorationThickness: 2, '&:last-of-type': { borderBottom: 0 } }}>
                {item}
              </Typography>
            ))}
          </Box>
        </CardContent>
      </Card>
      <Card sx={{ bgcolor: 'brand.ink', color: 'common.white', border: 0 }}>
        <CardContent>
          <Typography component="h3" variant="overline" sx={{ color: 'brand.accent' }}>Keep doing</Typography>
          <Box component="ul" sx={{ listStyle: 'none', p: 0, m: 0, mt: 1 }}>
            {KEEP_DOING.map((item) => (
              <Stack component="li" key={item} direction="row" spacing={1.5} sx={{ py: 1.25, alignItems: 'center' }}>
                <CheckCircleOutlineIcon sx={{ color: 'brand.accent' }} aria-hidden />
                <Typography sx={{ fontWeight: 700, fontSize: '1.1rem' }}>{item}</Typography>
              </Stack>
            ))}
          </Box>
        </CardContent>
      </Card>
    </Box>
  )
}

function ContractsToRules() {
  return (
    <Box component="ol" sx={{ listStyle: 'none', m: 0, p: 0, display: 'grid', gap: 2.5,
      gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: 'repeat(4, 1fr)' } }}>
      {RULE_CARDS.map((c, i) => (
        <Card component="li" key={c.title}
          sx={c.highlight ? { bgcolor: 'brand.tealDark', color: 'common.white', border: 0 } : undefined}>
          <CardContent>
            <Typography variant="mono" sx={{ fontSize: '0.85rem', color: c.highlight ? 'brand.accent' : 'brand.tealDark' }}>
              {String(i + 1).padStart(2, '0')}
            </Typography>
            <Typography component="h3" sx={{ fontWeight: 800, fontSize: '1.2rem', mt: 1 }}>{c.title}</Typography>
            <Typography sx={{ mt: 1, color: c.highlight ? 'common.white' : 'text.secondary' }}>{c.text}</Typography>
          </CardContent>
        </Card>
      ))}
    </Box>
  )
}

function Promises() {
  return (
    <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0, display: 'grid', gap: { xs: 3, md: 4 },
      gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: 'repeat(3, 1fr)' } }}>
      {PROMISES.map((p) => (
        <Box component="li" key={p.title} sx={{ borderTop: 2, borderColor: 'brand.accent', pt: 2 }}>
          <Typography component="h3" sx={{ fontWeight: 800, fontSize: '1.15rem' }}>{p.title}</Typography>
          <Typography sx={{ mt: 1, color: 'brand.mutedOnDark' }}>{p.text}</Typography>
        </Box>
      ))}
    </Box>
  )
}

export function Footer() {
  return (
    <Box component="footer" sx={{ bgcolor: 'brand.ink', color: 'brand.mutedOnDark', py: 5, borderTop: 1, borderColor: 'brand.panel' }}>
      <Container maxWidth="lg">
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2.5} sx={{ alignItems: { md: 'center' }, justifyContent: 'space-between' }}>
          <Brand inverse size={26} />
          <Typography variant="body2">
            © {COPYRIGHT_YEAR} {LEGAL_NAME || <Box component="mark" sx={{ px: 0.5 }}>[legal name needed]</Box>}
          </Typography>
          <Stack component="nav" aria-label="Footer" direction="row" spacing={3}>
            <Link component={RouterLink} to="/privacy-notice" sx={{ color: 'brand.mutedOnDark' }}>Privacy</Link>
            <SignInButton variant="footer" />
          </Stack>
        </Stack>
      </Container>
    </Box>
  )
}

/** Opened as /#contact (e.g. from the privacy notice page): the browser looks for the anchor before
 *  the page has rendered, so scroll to it once it exists. */
function useScrollToHash() {
  const { hash } = useLocation()
  useEffect(() => {
    if (hash) document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView({ behavior: 'instant' })
  }, [hash])
}

export function LandingPage() {
  useScrollToHash()
  return (
    <Box sx={{ bgcolor: 'common.white' }}>
      <SmoothScroll />
      <Header />
      <main>
        <Hero />
        <Section id="the-line" tone="mist" title={`The ${APP_NAME} line`}
          intro="Six stations between an hour worked and the money in your account. Here is one example month.">
          <RouteLine />
        </Section>
        <Section id="journey" title="One invoice's journey, and who carries it"
          intro="Each step has an owner. Most of the time, it's an agent.">
          <Journey />
        </Section>
        <Section id="your-team" tone="mist" title="Your team stops chasing. They start deciding.">
          <YourTeam />
        </Section>
        <Section id="rules" title="Your contracts become rules. Rules guide the agents.">
          <ContractsToRules />
        </Section>
        <Section id="promises" tone="dark" title="What we promise your firm">
          <Promises />
        </Section>
        <Section id="contact" tone="mist" title="Let's begin">
          <LeadForms />
        </Section>
      </main>
      <Footer />
    </Box>
  )
}
