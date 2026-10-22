import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, LinearProgress, Stack, Tab, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  Tabs, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { ReceiptOut } from '../api/types'
import { StatusChip, SubmittedChip } from '../components/common'
import { PageHeader } from '../components/PageHeader'
import { formatCents, formatDay } from '../utils/format'

type Filter = 'attention' | 'unsubmitted' | 'submitted' | 'all'

export function ReceiptsPage() {
  const [receipts, setReceipts] = useState<ReceiptOut[] | null>(null)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<Filter>('attention')

  const load = useCallback(async () => {
    try {
      setReceipts(await api.listReceipts())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  async function remove(r: ReceiptOut) {
    if (!window.confirm('Delete this receipt? This cannot be undone.')) return
    try {
      await api.deleteReceipt(r.id)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete')
    }
  }

  if (!receipts) return error ? <Alert severity="error">{error}</Alert> : <LinearProgress />

  const needsAttention = receipts.filter((r) => r.status !== 'confirmed')
  const unsubmitted = receipts.filter((r) => r.status === 'confirmed' && !r.submitted_at)
  const submitted = receipts.filter((r) => r.submitted_at)
  const shown = { attention: needsAttention, unsubmitted, submitted, all: receipts }[filter]

  return (
    <Stack spacing={2}>
      <PageHeader
        title="Expenses"
        subtitle="Review what the AI read, fix anything it got wrong, and delete or re-upload before submitting."
        actions={<Button component={RouterLink} to="/upload" variant="contained">Upload</Button>}
      />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      <Tabs value={filter} onChange={(_, v: Filter) => setFilter(v)} variant="scrollable" allowScrollButtonsMobile>
        <Tab value="attention" label={`Needs attention (${needsAttention.length})`} />
        <Tab value="unsubmitted" label={`Not submitted (${unsubmitted.length})`} />
        <Tab value="submitted" label="Submitted" />
        <Tab value="all" label="All" />
      </Tabs>
      {filter === 'unsubmitted' && unsubmitted.length > 0 && (
        <Alert severity="info">
          These are confirmed but not yet sent to the admin. Submit a week from the Weekly report page.
        </Alert>
      )}
      <Card variant="outlined">
        {shown.length === 0 ? (
          <Typography color="text.secondary" sx={{ p: 2 }}>Nothing here.</Typography>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Date</TableCell>
                  <TableCell>Merchant</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell align="right">Total</TableCell>
                  <TableCell />
                </TableRow>
              </TableHead>
              <TableBody>
                {shown.map((r) => {
                  const date = r.receipt_date ?? r.draft?.receipt_date
                  const total = r.status === 'confirmed' ? r.total_cents : r.draft?.total_cents ?? 0
                  const locked = Boolean(r.submitted_at)
                  return (
                    <TableRow key={r.id} hover>
                      <TableCell>{date ? formatDay(date, { month: 'short', day: 'numeric', year: 'numeric' }) : '—'}</TableCell>
                      <TableCell>{r.merchant || r.draft?.merchant || r.original_filename || '—'}</TableCell>
                      <TableCell>{locked ? <SubmittedChip /> : <StatusChip status={r.status} />}</TableCell>
                      <TableCell align="right">{total ? formatCents(total) : '—'}</TableCell>
                      <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                        <Button size="small" component={RouterLink} to={`/receipts/${r.id}`}>
                          {locked ? 'View' : r.status === 'confirmed' ? 'Edit' : 'Open'}
                        </Button>
                        {!locked && r.status !== 'processing' && (
                          <Button size="small" color="error" onClick={() => remove(r)}>Delete</Button>
                        )}
                      </TableCell>
                    </TableRow>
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
