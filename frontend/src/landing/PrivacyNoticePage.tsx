// Privacy notice for the landing page's Book a demo and Ask us anything forms, at /privacy-notice.
// The wording is the company's own (supplied 2026-10-27); change it here, and the date with it.
import type { ReactNode } from 'react'
import { Box, Container, Link, Typography } from '@mui/material'
import { APP_NAME } from '../brand'
import { Footer, Header } from './LandingPage'

const LAST_UPDATED = 'October 27, 2026'
const CONTACT_EMAIL = 'shankumar9084@gmail.com'

const mail = <Link href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</Link>

interface Section {
  heading: string
  body: ReactNode[]
  bullets?: string[]
  after?: string
}

const SECTIONS: Section[] = [
  {
    heading: 'Who we are',
    body: [<>{APP_NAME} is operated by Shan Kumar, Abilene, TX. Contact: {mail}</>],
  },
  {
    heading: 'What we collect',
    body: [],
    bullets: [
      'Book a demo: your name, work email, company name, number of consultants placed, and anything you '
        + 'choose to write in the optional message.',
      'Ask us anything: your email address and your question.',
      'To prevent spam, we briefly process a scrambled form of your IP address. It is deleted within 24 hours.',
    ],
    after: 'We do not ask for, and you should not send, financial details, passwords or information about your '
      + 'employees or clients through these forms.',
  },
  {
    heading: 'Why we collect it',
    body: ['Only to reply to you: to arrange a demo or answer your question, and to keep a record of our '
      + 'conversation with you. We do not sell your information, and we do not add you to a marketing list '
      + 'without your agreement.'],
  },
  {
    heading: 'Who can see it',
    body: [`The ${APP_NAME} team, and the service providers that host this website and send our emails on our `
      + 'behalf. They may process your information only to provide those services to us.'],
  },
  {
    heading: 'How long we keep it',
    body: ['We keep form submissions for up to 12 months after our last contact with you, unless you become a '
      + 'customer, in which case our customer agreement applies.'],
  },
  {
    heading: 'Your choices',
    body: [<>You can ask us at any time to see, correct or delete the information you sent us. Email {mail} and
      we will respond within 30 days.</>],
  },
  {
    heading: 'Cookies',
    body: ['This site does not use advertising or analytics cookies.'],
  },
  {
    heading: 'Changes',
    body: ['If we change this notice, we will update the date at the top of this page.'],
  },
]

export function PrivacyNoticePage() {
  return (
    <Box sx={{ bgcolor: 'brand.mist', minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
      <Header />
      <Box component="main" sx={{ flexGrow: 1, py: { xs: 6, md: 10 } }}>
        <Container maxWidth="md">
          <Typography variant="h3" component="h1" sx={{ fontSize: { xs: '2rem', md: '2.6rem' } }}>Privacy notice</Typography>
          <Typography color="text.secondary" sx={{ mt: 1 }}>Last updated: {LAST_UPDATED}</Typography>
          <Typography sx={{ mt: 3 }}>
            This notice explains how {APP_NAME} handles the information you share through the "Book a demo" and
            "Ask us anything" forms on this website.
          </Typography>
          {SECTIONS.map((s) => (
            <Box component="section" key={s.heading} sx={{ mt: 4 }}>
              <Typography variant="h5" component="h2" sx={{ mb: 1.5 }}>{s.heading}</Typography>
              {s.body.map((p, i) => <Typography key={i} sx={{ mb: 1.5 }}>{p}</Typography>)}
              {s.bullets && (
                <Box component="ul" sx={{ pl: 3, my: 0 }}>
                  {s.bullets.map((b) => <Typography component="li" key={b} sx={{ mb: 1 }}>{b}</Typography>)}
                </Box>
              )}
              {s.after && <Typography sx={{ mt: 1.5 }}>{s.after}</Typography>}
            </Box>
          ))}
        </Container>
      </Box>
      <Footer />
    </Box>
  )
}
