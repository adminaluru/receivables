// "Billable expenses" on Billing › Clients and assignments: submitted expenses billed to a client and
// not invoiced yet, by client and billing period, with the client's part, markup and billed amount.
// Each opens its receipt, where an admin can change the tag. Invoices (Phase 3 Step 7) take them in.
import { useEffect, useState } from 'react'
import {
  Alert, Card, CardContent, Link, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography,
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { BillableExpenseOut } from '../api/types'
import { formatCents, formatDay } from '../utils/format'

const short = (iso: string) => formatDay(iso, { month: 'short', day: 'numeric' })

export function BillableExpensesCard() {
  const [rows, setRows] = useState<BillableExpenseOut[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.billableExpenses()
      .then(setRows)
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load billable expenses'))
  }, [])

  if (!rows && !error) return null
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Billable expenses</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Submitted expenses billed to a client and not invoiced yet. The client's policy decides which part it pays
          for and the markup.
        </Typography>
        {error && <Alert severity="error">{error}</Alert>}
        {rows && rows.length === 0 && <Typography color="text.secondary">No billable expenses waiting.</Typography>}
        {rows && rows.length > 0 && (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Client</TableCell>
                  <TableCell>Period</TableCell>
                  <TableCell>Person</TableCell>
                  <TableCell>Receipt</TableCell>
                  <TableCell align="right">Client's part</TableCell>
                  <TableCell align="right">Markup</TableCell>
                  <TableCell align="right">Billed</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={r.receipt_id}>
                    <TableCell>{r.client_name}</TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{short(r.period_start)} – {short(r.period_end)}</TableCell>
                    <TableCell>{r.user_name}</TableCell>
                    <TableCell>
                      <Link component={RouterLink} to={`/admin/users/${r.user_id}/receipts/${r.receipt_id}`}>
                        {r.merchant || 'Receipt'}
                      </Link>
                      <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                        {short(r.receipt_date)}
                      </Typography>
                    </TableCell>
                    <TableCell align="right">{formatCents(r.cost_cents)}</TableCell>
                    <TableCell align="right">{r.markup_pct}% · {formatCents(r.markup_cents)}</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 600 }}>{formatCents(r.billed_cents)} {r.currency}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </CardContent>
    </Card>
  )
}
