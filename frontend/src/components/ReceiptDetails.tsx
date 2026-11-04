// Read-only view of a confirmed receipt. Used for submitted (locked) receipts on the user's
// side and for the admin's review.
import { Stack, Table, TableBody, TableCell, TableContainer, TableFooter, TableHead, TableRow, Typography } from '@mui/material'
import type { ReceiptOut } from '../api/types'
import { formatCents, formatDay } from '../utils/format'

export function ReceiptDetails({ receipt }: { receipt: ReceiptOut }) {
  return (
    <Stack spacing={2}>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={{ xs: 0.5, sm: 4 }}>
        <div>
          <Typography variant="overline" color="text.secondary">Merchant</Typography>
          <Typography>{receipt.merchant || '—'}</Typography>
        </div>
        <div>
          <Typography variant="overline" color="text.secondary">Date</Typography>
          <Typography>
            {receipt.receipt_date ? formatDay(receipt.receipt_date, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }) : '—'}
          </Typography>
        </div>
        <div>
          <Typography variant="overline" color="text.secondary">Expense</Typography>
          <Typography>{receipt.expense_kind === 'billable' ? 'Billed to a client' : 'Reimbursable'}</Typography>
        </div>
        {receipt.submitted_at && (
          <div>
            <Typography variant="overline" color="text.secondary">Submitted</Typography>
            <Typography>{new Date(receipt.submitted_at).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })}</Typography>
          </div>
        )}
      </Stack>

      <TableContainer>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Item</TableCell>
              <TableCell>Category</TableCell>
              <TableCell align="right">Amount</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {receipt.line_items.map((li) => (
              <TableRow key={li.id}>
                <TableCell>{li.description}</TableCell>
                <TableCell>{li.category}</TableCell>
                <TableCell align="right">{formatCents(li.amount_cents)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          <TableFooter>
            <TableRow>
              <TableCell colSpan={2}>Tax</TableCell>
              <TableCell align="right">{formatCents(receipt.tax_cents)}</TableCell>
            </TableRow>
            <TableRow>
              <TableCell colSpan={2}>Tip</TableCell>
              <TableCell align="right">{formatCents(receipt.tip_cents)}</TableCell>
            </TableRow>
            <TableRow>
              <TableCell colSpan={2} sx={{ fontWeight: 600 }}>Total paid</TableCell>
              <TableCell align="right" sx={{ fontWeight: 600 }}>{formatCents(receipt.total_cents)}</TableCell>
            </TableRow>
          </TableFooter>
        </Table>
      </TableContainer>
    </Stack>
  )
}
