// One page of the public site: banner, breadcrumb, title, the migrated content (pages.ts) and the
// Explore sidebar from the original site. Also used as the frame for the two form pages.
import type { MouseEvent, ReactNode } from 'react'
import { Box, Breadcrumbs, Button, Card, CardContent, Container, Link, Stack, Typography } from '@mui/material'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import { Link as RouterLink, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { BLUE, NAVY, SKY } from './nav'
import { ExploreCard } from './SiteLayout'
import { pageFor } from './pages'
import type { SitePageContent } from './pages'
import { kalvenPath, routeLinksInHtml, sitePathOf } from './paths'

function ContactCard() {
  return (
    <Card sx={{ bgcolor: NAVY, color: '#fff', border: 0 }}>
      <CardContent>
        <Typography variant="overline" sx={{ opacity: 0.8 }}>Talk to us</Typography>
        <Typography sx={{ mt: 0.5, mb: 2, opacity: 0.9 }}>
          Questions about our products, services or careers? We would like to hear from you.
        </Typography>
        <Button component={RouterLink} to={kalvenPath('/contact')} variant="contained" endIcon={<ArrowForwardIcon />}
          sx={{ bgcolor: '#fff', color: NAVY, '&:hover': { bgcolor: '#e8eefb' } }}>
          Contact Us
        </Button>
      </CardContent>
    </Card>
  )
}

/** Styles for the migrated HTML. Class names come from the converter (k-logo-grid, ...). */
const CONTENT_SX = {
  color: 'text.secondary',
  lineHeight: 1.75,
  '& p': { mt: 0, mb: 1.75 },
  '& h1, & h2': { color: NAVY, fontSize: '1.3rem', fontWeight: 700, mt: 3.5, mb: 1.25, lineHeight: 1.35 },
  '& h3': { color: NAVY, fontSize: '1.1rem', fontWeight: 700, mt: 3, mb: 0.75 },
  '& h4': { color: BLUE, fontSize: '0.95rem', fontWeight: 600, mt: 0, mb: 1 },
  '& > :first-child, & > div:first-child > :first-child': { mt: 0 },
  '& ul, & ol': { pl: 2.75, mt: 0, mb: 2 },
  '& li': { mb: 0.9, '&::marker': { color: SKY } },
  '& a': { color: SKY, fontWeight: 500, textDecoration: 'none', '&:hover': { textDecoration: 'underline' } },
  '& img': { maxWidth: '100%', height: 'auto', verticalAlign: 'middle' },
  '& strong, & .k-bold': { color: 'text.primary', fontWeight: 650 },
  '& .k-logo-grid': {
    display: 'grid', gap: 2, mb: 3, gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))',
  },
  '& .k-logo-card': {
    border: 1, borderColor: 'divider', borderRadius: 2, p: 2, textAlign: 'center',
    display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 1,
    transition: 'box-shadow .15s', '&:hover': { boxShadow: '0 8px 20px rgba(24, 51, 118, 0.1)' },
    '& img': { maxHeight: 72, objectFit: 'contain' },
    '& p': { m: 0 },
  },
  '& .k-logo-title': { fontSize: '0.85rem', lineHeight: 1.4 },
  '& .k-testimonial': {
    display: 'grid', gap: 3, py: 3, borderBottom: 1, borderColor: 'divider',
    gridTemplateColumns: { xs: '1fr', sm: '130px 1fr' }, '&:first-of-type': { pt: 0 }, '&:last-of-type': { borderBottom: 0 },
  },
  '& .k-testimonial-logo img': { maxWidth: 130, border: 1, borderColor: 'divider', borderRadius: 1.5, p: 1, bgcolor: '#fff' },
  '& .k-testimonial-body': { '& h3': { mt: 0, mb: 0.25 }, '& p': { fontStyle: 'italic' } },
  '& .k-gallery': {
    display: 'grid', gap: 1.5, my: 2.5, gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))',
    '& img': { width: '100%', borderRadius: 1.5, display: 'block' },
    '& p': { m: 0 },
  },
  '& .k-job': { bgcolor: '#f5f7fb', border: 1, borderColor: 'divider', borderRadius: 2, p: 2.5 },
  '& .k-download, & .k-back': { display: 'inline-block', mr: 1.5 },
  '& .k-download a, & .k-back a': {
    display: 'inline-flex', alignItems: 'center', px: 2, py: 0.9, borderRadius: '8px', fontWeight: 600,
    '&:hover': { textDecoration: 'none' },
  },
  '& .k-download a': { bgcolor: NAVY, color: '#fff', '&:hover': { bgcolor: BLUE } },
  '& .k-back a': { border: 1, borderColor: 'divider', color: NAVY },
  '& .k-doc-list > ul > li': { fontSize: '1.05rem' },
} as const

/** Banner, breadcrumb and title, with the page body and the sidebar. */
export function SiteFrame({ page, children }: { page: SitePageContent; children: ReactNode }) {
  return (
    <>
      {page.banner && (
        <Box sx={{ bgcolor: '#eef2fa', borderBottom: 1, borderColor: 'divider' }}>
          <Container maxWidth="lg" sx={{ py: { xs: 2, md: 3 } }}>
            <Box component="img" src={page.banner} alt={page.title}
              sx={{ width: '100%', maxHeight: 220, objectFit: 'cover', borderRadius: 2, display: 'block' }} />
          </Container>
        </Box>
      )}
      <Container maxWidth="lg" sx={{ py: { xs: 4, md: 5 } }}>
        <Box sx={{ display: 'grid', gap: { xs: 4, md: 5 }, gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: 'minmax(0, 1fr) 300px' } }}>
          <div>
            <Breadcrumbs sx={{ mb: 1, fontSize: '0.85rem' }}>
              <Link component={RouterLink} to={kalvenPath('/')} underline="hover" color="inherit">Home</Link>
              {page.section && <Typography sx={{ fontSize: 'inherit' }} color="text.secondary">{page.section}</Typography>}
              <Typography sx={{ fontSize: 'inherit', color: NAVY, fontWeight: 600 }}>{page.title}</Typography>
            </Breadcrumbs>
            <Typography variant="h4" component="h1" sx={{ color: NAVY, mb: 3, '&::after': {
              content: '""', display: 'block', width: 48, height: 3, mt: 1.25, borderRadius: 2, bgcolor: SKY,
            } }}>
              {page.title}
            </Typography>
            {children}
          </div>
          <Stack spacing={3} component="aside">
            <ExploreCard />
            <ContactCard />
          </Stack>
        </Box>
      </Container>
    </>
  )
}

export default function SitePage() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const page = pageFor(sitePathOf(pathname))
  if (!page) return <Navigate to={kalvenPath('/')} replace />

  // Links inside the migrated HTML are plain <a> tags; keep in-site ones inside the app (no reload).
  const onClick = (e: MouseEvent<HTMLDivElement>) => {
    const a = (e.target as HTMLElement).closest('a')
    const href = a?.getAttribute('href')
    if (!a || !href || a.target || !href.startsWith('/') || href.startsWith('/site/')) return
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
    e.preventDefault()
    navigate(href)
  }

  return (
    <SiteFrame page={page}>
      {/* Trusted, static content shipped with the app (src/site/pages.ts), never user input. */}
      <Box sx={CONTENT_SX} onClick={onClick} dangerouslySetInnerHTML={{ __html: routeLinksInHtml(page.html) }} />
    </SiteFrame>
  )
}
