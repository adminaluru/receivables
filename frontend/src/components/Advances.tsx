// Shared pieces for advances: status chip and the advances table with expandable details
// (reason, payout, repayments). Used on Overview (employee and admin) and the admin Advances page.
import { Fragment, useState } from 'react'
import type { ReactNode } from 'react'
import {
  Box, Chip, Collapse, IconButton, Stack, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, Typography,
} from '@mui/material'
import KeyboardArrowDownIcon from '@mui/icons-material/KeyboardArrowDown'
import KeyboardArrowUpIcon from '@mui/icons-material/KeyboardArrowUp'
import type { AdvanceOut, AdvanceStatus } from '../api/types'
import { longDate } from '../utils/advances'
import { formatCents } from '../utils/format'

const STATUS: Record<AdvanceStatus, { label: string; color: 'default' | 'info' | 'warning' | 'success' | 'error' | 'primary' }> = {
  requested: { label: 'Requested', color: 'info' },
  approved: { label: 'Approved, not paid yet', color: 'warning' },
  rejected: { label: 'Rejected', color: 'error' },
  paid: { label: 'Paid, repaying', color: 'primary' },
  settled: { label: 'Settled', color: 'success' },
}

export function AdvanceStatusChip({ status }: { status: AdvanceStatus }) {
  const s = STATUS[status]
  return <Chip size="small" label={s.label} color={s.color} variant={status === 'settled' || status === 'rejected' ? 'outlined' : 'filled'} />
}

function Detail({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography variant="body2" component="div" sx={{ whiteSpace: 'pre-line' }}>{value || '—'}</Typography>
    </div>
  )
}

interface TableProps {
  advances: AdvanceOut[]
  /** Show the Employee column (admin lists). */
  showEmployee?: boolean
  /** Buttons for one advance, shown in its expanded details. */
  actions?: (a: AdvanceOut) => ReactNode
  empty: string
}

export function AdvanceTable({ advances, showEmployee = false, actions, empty }: TableProps) {
  const [open, setOpen] = useState<number | null>(null)
  if (advances.length === 0) return <Typography color="text.secondary" sx={{ p: 2.5 }}>{empty}</Typography>
  const cols = showEmployee ? 8 : 7
  return (
    <TableContainer>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell padding="checkbox" />
            <TableCell>Requested</TableCell>
            {showEmployee && <TableCell>Employee</TableCell>}
            <TableCell>Category</TableCell>
            <TableCell align="right">Amount</TableCell>
            <TableCell align="right">Repaid</TableCell>
            <TableCell align="right">Outstanding</TableCell>
            <TableCell>Status</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {advances.map((a) => {
            const isOpen = open === a.id
            return (
              <Fragment key={a.id}>
                <TableRow hover selected={isOpen} onClick={() => setOpen(isOpen ? null : a.id)}
                  sx={{ cursor: 'pointer', '& > td': { borderBottom: isOpen ? 0 : undefined } }}>
                  <TableCell padding="checkbox">
                    <IconButton size="small" aria-label={isOpen ? 'Hide details' : 'Show details'}>
                      {isOpen ? <KeyboardArrowUpIcon /> : <KeyboardArrowDownIcon />}
                    </IconButton>
                  </TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>{longDate(a.requested_at)}</TableCell>
                  {showEmployee && (
                    <TableCell>
                      <Typography variant="body2" sx={{ fontWeight: 600 }}>{a.user_name || a.user_email}</Typography>
                      <Typography variant="caption" color="text.secondary">{a.user_email}</Typography>
                    </TableCell>
                  )}
                  <TableCell>{a.category}</TableCell>
                  <TableCell align="right">{formatCents(a.amount_cents)}</TableCell>
                  <TableCell align="right">{formatCents(a.repaid_cents)}</TableCell>
                  <TableCell align="right" sx={{ fontWeight: a.balance_cents > 0 ? 700 : 400 }}>{formatCents(a.balance_cents)}</TableCell>
                  <TableCell><AdvanceStatusChip status={a.status} /></TableCell>
                </TableRow>
                <TableRow>
                  <TableCell colSpan={cols} sx={{ py: 0, bgcolor: isOpen ? 'rgba(47, 91, 211, 0.03)' : undefined }}>
                    <Collapse in={isOpen} unmountOnExit>
                      <Stack spacing={2} sx={{ py: 2.5, px: { sm: 1 } }}>
                        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, 1fr)', md: 'repeat(4, 1fr)' } }}>
                          <Detail label="Reason" value={a.reason} />
                          <Detail label="Needed by" value={a.needed_by ? longDate(a.needed_by) : ''} />
                          <Detail label="Paid on" value={a.paid_on ? `${longDate(a.paid_on)} · ${a.payment_method}` : ''} />
                          <Detail label="Payment reference" value={a.payment_reference} />
                          {a.admin_comment && <Detail label="Admin comment" value={a.admin_comment} />}
                          {a.recorded_by_admin && <Detail label="Recorded by" value="An admin (given outside the app)" />}
                        </Box>
                        <div>
                          <Typography variant="caption" color="text.secondary">Repayments</Typography>
                          {a.repayments.length === 0 ? <Typography variant="body2">None yet</Typography> : (
                            <Table size="small" sx={{ maxWidth: 640 }}>
                              <TableBody>
                                {a.repayments.map((r) => (
                                  <TableRow key={r.id}>
                                    <TableCell sx={{ pl: 0 }}>{longDate(r.repaid_on)}</TableCell>
                                    <TableCell>{r.method}</TableCell>
                                    <TableCell>{r.note}</TableCell>
                                    <TableCell align="right">{formatCents(r.amount_cents)}</TableCell>
                                  </TableRow>
                                ))}
                              </TableBody>
                            </Table>
                          )}
                        </div>
                        {actions && <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', gap: 1 }}>{actions(a)}</Stack>}
                      </Stack>
                    </Collapse>
                  </TableCell>
                </TableRow>
              </Fragment>
            )
          })}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
