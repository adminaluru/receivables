import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography,
} from '@mui/material'
import CloudUploadOutlinedIcon from '@mui/icons-material/CloudUploadOutlined'
import SendIcon from '@mui/icons-material/Send'
import { Link as RouterLink, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { ReceiptOut, WeeklyReport } from '../api/types'
import { SubmittedChip } from '../components/common'
import { PageHeader } from '../components/PageHeader'
import { WeeklyReportView } from '../components/WeeklyReportView'
import { formatCents, formatDay, weekFromLink } from '../utils/format'

/** The user's own weekly report, plus the receipts that make up the selected week and the
 *  action to submit them to the admin. */
export function DashboardPage() {
  const [receipts, setReceipts] = useState<ReceiptOut[]>([])
  const [version, setVersion] = useState(0) // bump to reload the report after submitting
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const load = useCallback((day: string) => api.myWeeklyReport(day), [])
  const [params] = useSearchParams()

  useEffect(() => {
    api.listReceipts().then(setReceipts).catch(() => setReceipts([]))
  }, [version])

  const weekReceipts = (r: WeeklyReport) =>
    receipts.filter((x) => x.status === 'confirmed' && x.week_start === r.week_start)

  async function submitWeek(report: WeeklyReport) {
    const n = report.unsubmitted_count
    if (!window.confirm(`Submit ${n} receipt${n === 1 ? '' : 's'} for this week to the admin? They can't be changed afterwards.`)) return
    setBusy(true)
    setError('')
    try {
      const res = await api.submitReceiptWeek(report.week_start)
      setNotice(`Submitted ${res.submitted_count} receipt${res.submitted_count === 1 ? '' : 's'}.`)
      setVersion((v) => v + 1)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not submit')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Stack spacing={2}>
      <PageHeader
        title="Weekly report"
        subtitle="What you spent this week by category and day. Submit the week's receipts when they're ready."
        actions={<Button component={RouterLink} to="/upload" variant="contained" startIcon={<CloudUploadOutlinedIcon />}>Upload</Button>}
      />
      <WeeklyReportView load={load} reviewLink="/receipts" reloadKey={version} initialDay={weekFromLink(params.get('week'))}>
        {(report) => (
          <Card variant="outlined">
            <CardContent>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ justifyContent: 'space-between', alignItems: { sm: 'center' }, mb: 1 }}>
                <Typography variant="subtitle1">Expenses this week</Typography>
                {report.unsubmitted_count > 0 && (
                  <Button variant="contained" size="small" startIcon={<SendIcon />} disabled={busy} onClick={() => submitWeek(report)}>
                    Submit week ({report.unsubmitted_count})
                  </Button>
                )}
              </Stack>
              {error && <Alert severity="error" onClose={() => setError('')} sx={{ mb: 1 }}>{error}</Alert>}
              {notice && <Alert severity="success" onClose={() => setNotice('')} sx={{ mb: 1 }}>{notice}</Alert>}
              {weekReceipts(report).length === 0 ? (
                <Typography color="text.secondary">No confirmed receipts in this week.</Typography>
              ) : (
                <TableContainer>
                  <Table size="small">
                    <TableHead>
                      <TableRow>
                        <TableCell>Date</TableCell>
                        <TableCell>Merchant</TableCell>
                        <TableCell>Categories</TableCell>
                        <TableCell align="right">Total</TableCell>
                        <TableCell />
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {weekReceipts(report).map((r) => (
                        <TableRow key={r.id} hover>
                          <TableCell>{r.receipt_date ? formatDay(r.receipt_date, { weekday: 'short', month: 'short', day: 'numeric' }) : '—'}</TableCell>
                          <TableCell>{r.merchant || '—'}</TableCell>
                          <TableCell>{[...new Set(r.line_items.map((li) => li.category))].join(', ')}</TableCell>
                          <TableCell align="right">{formatCents(r.total_cents)}</TableCell>
                          <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                            {r.submitted_at && <SubmittedChip />}
                            <Button size="small" component={RouterLink} to={`/receipts/${r.id}`}>
                              {r.submitted_at ? 'View' : 'Edit'}
                            </Button>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
              )}
            </CardContent>
          </Card>
        )}
      </WeeklyReportView>
    </Stack>
  )
}
