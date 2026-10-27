// Inbox for the public website's forms (Contact Us, Free Business Assessment), newest first.
// Admins open a message, reply by email, and close it.
import { Fragment, useEffect, useState } from 'react'
import {
  Alert, Box, Button, Card, Chip, Collapse, IconButton, LinearProgress, Stack, Tab, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, Tabs, Tooltip, Typography,
} from '@mui/material'
import KeyboardArrowDownIcon from '@mui/icons-material/KeyboardArrowDown'
import KeyboardArrowUpIcon from '@mui/icons-material/KeyboardArrowUp'
import ReplyIcon from '@mui/icons-material/Reply'
import { api } from '../api/client'
import type { InquiryEmailStatus, InquiryOut } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { PageHeader } from '../components/PageHeader'

type Filter = 'open' | 'handled' | 'all'

const KIND_LABEL = { contact: 'Contact Us', assessment: 'Business Assessment' } as const

const EMAIL_CHIP: Record<InquiryEmailStatus, { label: string; color: 'success' | 'warning' | 'error' | 'default'; tip: string }> = {
  sent: { label: 'Emailed', color: 'success', tip: 'The alert email was sent.' },
  pending: { label: 'Sending', color: 'default', tip: 'The alert email is being sent.' },
  failed: { label: 'Email failed', color: 'error', tip: 'The alert email could not be sent. Check the SMTP settings in backend/.env.' },
  not_configured: { label: 'Not emailed', color: 'warning', tip: 'Email alerts are off: set SMTP_HOST and INQUIRY_NOTIFY_TO in backend/.env.' },
}

const DETAIL_FIELDS: [keyof InquiryOut, string][] = [
  ['topic', 'Send to / Category'], ['email', 'E-mail'], ['phone', 'Phone'], ['company', 'Company'],
  ['job_title', 'Title'], ['industry', 'Industry'], ['best_day', 'Best day to reach'], ['best_time', 'Best time to reach'],
]

const formatWhen = (iso: string) => new Date(iso).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })

function replyLink(i: InquiryOut): string {
  const subject = `Re: ${i.subject || (i.kind === 'assessment' ? 'Free Business Assessment' : 'Your message to Kalven Technologies')}`
  return `mailto:${i.email}?subject=${encodeURIComponent(subject)}`
}

/** Only a company that receives the website's forms has this inbox (the API answers 404 for others). */
export function AdminInquiriesPage() {
  const { user } = useAuth()
  if (!user?.company.website_inquiries_enabled) {
    return <Alert severity="info">Website inquiries aren't available for your company.</Alert>
  }
  return <InquiriesInbox />
}

function InquiriesInbox() {
  const [rows, setRows] = useState<InquiryOut[] | null>(null)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<Filter>('open')
  const [openId, setOpenId] = useState<number | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)

  useEffect(() => {
    api.inquiries().then(setRows).catch((e) => setError(e instanceof Error ? e.message : 'Could not load inquiries'))
  }, [])

  async function toggleHandled(i: InquiryOut) {
    setBusyId(i.id)
    setError('')
    try {
      const updated = await api.setInquiryHandled(i.id, i.handled_at === null)
      setRows((all) => all?.map((r) => (r.id === updated.id ? updated : r)) ?? null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not update the inquiry')
    } finally {
      setBusyId(null)
    }
  }

  const openCount = rows?.filter((r) => r.handled_at === null).length ?? 0
  const shown = (rows ?? []).filter((r) => filter === 'all' || (filter === 'open') === (r.handled_at === null))

  return (
    <Stack spacing={2}>
      <PageHeader title="Inquiries" subtitle="Messages from the website's Contact Us and Free Business Assessment forms." />
      {error && <Alert severity="error">{error}</Alert>}

      <Card>
        <Tabs value={filter} onChange={(_e, v: Filter) => setFilter(v)} sx={{ px: 1.5, borderBottom: 1, borderColor: 'divider' }}>
          <Tab value="open" label={`Inbox${rows ? ` (${openCount})` : ''}`} />
          <Tab value="handled" label="Closed" />
          <Tab value="all" label="All" />
        </Tabs>
        {!rows ? (!error && <LinearProgress />) : shown.length === 0 ? (
          <Typography color="text.secondary" sx={{ p: 2.5 }}>
            {filter === 'open' ? 'Your inbox is empty.' : 'Nothing here yet.'}
          </Typography>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell padding="checkbox" />
                  <TableCell>Received</TableCell>
                  <TableCell>From</TableCell>
                  <TableCell>Form</TableCell>
                  <TableCell>Subject / category</TableCell>
                  <TableCell>Email alert</TableCell>
                  <TableCell align="right">Status</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {shown.map((i) => {
                  const open = openId === i.id
                  const chip = EMAIL_CHIP[i.email_status]
                  return (
                    <Fragment key={i.id}>
                      <TableRow hover selected={open} onClick={() => setOpenId(open ? null : i.id)} sx={{ cursor: 'pointer', '& > td': { borderBottom: open ? 0 : undefined } }}>
                        <TableCell padding="checkbox">
                          <IconButton size="small" aria-label={open ? 'Hide message' : 'Show message'}>
                            {open ? <KeyboardArrowUpIcon /> : <KeyboardArrowDownIcon />}
                          </IconButton>
                        </TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{formatWhen(i.created_at)}</TableCell>
                        <TableCell>
                          <Typography variant="body2" sx={{ fontWeight: i.handled_at ? 400 : 650 }}>{i.name}</Typography>
                          <Typography variant="caption" color="text.secondary">{i.email}</Typography>
                        </TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{KIND_LABEL[i.kind]}</TableCell>
                        <TableCell sx={{ maxWidth: 320 }}>{i.subject || i.topic || '—'}</TableCell>
                        <TableCell>
                          <Tooltip title={chip.tip}><Chip size="small" color={chip.color} variant="outlined" label={chip.label} /></Tooltip>
                        </TableCell>
                        <TableCell align="right">
                          <Chip size="small" label={i.handled_at ? 'Closed' : 'Inbox'} color={i.handled_at ? 'default' : 'primary'}
                            variant={i.handled_at ? 'outlined' : 'filled'} />
                        </TableCell>
                      </TableRow>
                      <TableRow>
                        <TableCell colSpan={7} sx={{ py: 0, bgcolor: open ? 'rgba(47, 91, 211, 0.03)' : undefined }}>
                          <Collapse in={open} unmountOnExit>
                            <Box sx={{ py: 2.5, px: { sm: 1 } }}>
                              <Box sx={{ display: 'grid', gap: 1.5, mb: 2, gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, 1fr)', md: 'repeat(4, 1fr)' } }}>
                                {DETAIL_FIELDS.filter(([k]) => i[k]).map(([k, label]) => (
                                  <div key={k}>
                                    <Typography variant="caption" color="text.secondary">{label}</Typography>
                                    <Typography variant="body2">{String(i[k])}</Typography>
                                  </div>
                                ))}
                              </Box>
                              <Typography variant="caption" color="text.secondary">Comments</Typography>
                              <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap', mb: 2 }}>{i.message || '—'}</Typography>
                              <Stack direction="row" spacing={1}>
                                <Button size="small" variant="contained" startIcon={<ReplyIcon />} href={replyLink(i)}>Reply by email</Button>
                                <Button size="small" variant="outlined" disabled={busyId === i.id} onClick={() => toggleHandled(i)}>
                                  {i.handled_at ? 'Move to inbox' : 'Close'}
                                </Button>
                              </Stack>
                              {i.handled_at && (
                                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
                                  Closed {formatWhen(i.handled_at)}
                                </Typography>
                              )}
                            </Box>
                          </Collapse>
                        </TableCell>
                      </TableRow>
                    </Fragment>
                  )
                })}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Card>
    </Stack>
  )
}
