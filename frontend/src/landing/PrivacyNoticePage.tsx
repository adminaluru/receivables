// Privacy notice for the landing page's Book a demo and Ask us anything forms, at /privacy-notice.
// The wording is supplied by the company; until it is, the page says so plainly (nothing invented).
import { Box, Container, Typography } from '@mui/material'
import { Footer, Header } from './LandingPage'

/** The notice's paragraphs. PLACEHOLDER: replace with the supplied wording before launch, and set
 *  IS_DRAFT to false. */
const IS_DRAFT = true
const NOTICE: string[] = [
  'When you fill in the Book a demo or Ask us anything form, we collect what you type: your name, '
    + 'work email, company, the number of consultants you have placed, and your question.',
  'We use these details only to reply to you and to arrange a demo. We do not sell them, and we do '
    + 'not add you to a mailing list without asking.',
  'We also record the network address your message came from, to stop automated spam.',
  'Your details are kept only as long as we need them to follow up with you. To see, correct or '
    + 'delete what we hold about you, reply to any email from us and ask.',
]

export function PrivacyNoticePage() {
  return (
    <Box sx={{ bgcolor: 'brand.mist', minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
      <Header />
      <Box component="main" sx={{ flexGrow: 1, py: { xs: 6, md: 10 } }}>
        <Container maxWidth="md">
          <Typography variant="h3" component="h1" sx={{ fontSize: { xs: '2rem', md: '2.6rem' } }}>Privacy notice</Typography>
          <Typography color="text.secondary" sx={{ mt: 1 }}>For the Book a demo and Ask us anything forms.</Typography>
          <Box sx={{ mt: 4 }}>
            {IS_DRAFT && (
              <Typography component="p" sx={{ p: 2, mb: 3, bgcolor: 'brand.warning.bg', color: 'brand.warning.text', borderRadius: 3 }}>
                Draft: placeholder text, to be replaced with the final privacy notice.
              </Typography>
            )}
            {NOTICE.length
              ? NOTICE.map((p) => <Typography key={p} sx={{ mb: 2 }}>{p}</Typography>)
              : <Typography component="p" sx={{ p: 2, bgcolor: 'brand.warning.bg', color: 'brand.warning.text', borderRadius: 3 }}>
                  [Privacy notice text needed]
                </Typography>}
          </Box>
        </Container>
      </Box>
      <Footer />
    </Box>
  )
}
