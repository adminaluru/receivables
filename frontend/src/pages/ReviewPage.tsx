// Review/edit one receipt: the human-in-the-loop step of the agent pipeline.
// Confirming resumes the paused LangGraph run (or saves directly for edits/manual entry).
// Once the receipt's week is submitted to the admin, this page is read-only.
// Every receipt is reimbursed; "Bill to client" also bills it to one of the user's clients. The
// choice is pre-filled from the clients' expense policies until the user picks one.
import { useEffect, useState } from 'react'
import {
  Alert, Box, Button, Card, CardContent, IconButton, LinearProgress, MenuItem, Stack, Table, TableBody, TableCell,
  TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import DeleteIcon from '@mui/icons-material/DeleteOutlineOutlined'
import AddIcon from '@mui/icons-material/Add'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import { useLoad } from '../api/useLoad'
import { CATEGORIES } from '../api/types'
import type { Category, ExpenseBillingOption, ReceiptConfirm, ReceiptOut } from '../api/types'
import { ReceiptImage, StatusChip, SubmittedChip } from '../components/common'
import { PageHeader } from '../components/PageHeader'
import { ReceiptDetails } from '../components/ReceiptDetails'
import { centsToInput, formatCents, inputToCents } from '../utils/format'

interface ItemRow { description: string; amount: string; category: Category }
interface FormState { merchant: string; date: string; tax: string; tip: string; total: string; items: ItemRow[] }

/** The first client that pays for this receipt (all expenses, or one of its categories), or null. */
function suggestedBillTo(options: ExpenseBillingOption[], items: ItemRow[]): number | null {
  const o = options.find((o) => o.expenses_billable === 'yes'
    || (o.expenses_billable === 'some' && items.some((it) => o.billable_categories.includes(it.category))))
  return o?.assignment_id ?? null
}

const asCategory = (c: string): Category => ((CATEGORIES as readonly string[]).includes(c) ? (c as Category) : 'Other')

function formFrom(r: ReceiptOut): FormState {
  if (r.draft) {
    const d = r.draft
    return {
      merchant: d.merchant, date: d.receipt_date ?? '', tax: centsToInput(d.tax_cents), tip: centsToInput(d.tip_cents),
      total: centsToInput(d.total_cents),
      items: d.line_items.map((li) => ({ description: li.description, amount: centsToInput(li.amount_cents), category: li.category })),
    }
  }
  if (r.status === 'confirmed') {
    return {
      merchant: r.merchant, date: r.receipt_date ?? '', tax: centsToInput(r.tax_cents), tip: centsToInput(r.tip_cents),
      total: centsToInput(r.total_cents),
      items: r.line_items.map((li) => ({ description: li.description, amount: centsToInput(li.amount_cents), category: asCategory(li.category) })),
    }
  }
  return { merchant: '', date: '', tax: '0.00', tip: '0.00', total: '', items: [{ description: '', amount: '', category: 'Groceries' }] }
}

export function ReviewPage() {
  const { id } = useParams()
  const receiptId = Number(id)
  const navigate = useNavigate()
  const { data: receipt, error, setError, reload: load } = useLoad(() => api.getReceipt(receiptId), [receiptId],
    'Could not load receipt')
  const [form, setForm] = useState<FormState | null>(null)
  const [busy, setBusy] = useState(false)
  // The billing options for one receipt date; options for another date don't apply.
  const [loaded, setLoaded] = useState<{ date: string, options: ExpenseBillingOption[] }>({ date: '', options: [] })
  // undefined = not chosen yet: follow the suggestion; null = reimbursable only.
  const [billTo, setBillTo] = useState<number | null | undefined>(undefined)

  // Each newly loaded receipt fills an empty form, and the bill-to choice if none was made yet.
  const [seen, setSeen] = useState<ReceiptOut | null>(null)
  if (receipt !== seen) {
    setSeen(receipt)
    if (receipt && receipt.status !== 'processing') setForm((prev) => prev ?? formFrom(receipt))
    if (receipt?.status === 'confirmed') setBillTo((prev) => (prev === undefined ? receipt.bill_assignment_id : prev))
  }
  const receiptDate = form?.date ?? ''
  useEffect(() => {
    if (!receiptDate) return
    let live = true
    api.expenseBillingOptions(receiptDate)
      .then((o) => { if (live) setLoaded({ date: receiptDate, options: o.filter((x) => x.expenses_billable !== 'no') }) })
      .catch(() => { if (live) setLoaded({ date: receiptDate, options: [] }) })
    return () => { live = false }
  }, [receiptDate])
  const options = receiptDate && loaded.date === receiptDate ? loaded.options : []
  useEffect(() => {
    if (receipt?.status !== 'processing') return
    const t = setInterval(() => void load(), 3000)
    return () => clearInterval(t)
  }, [receipt?.status, load])

  if (error && !receipt) return <Alert severity="error">{error}</Alert>
  if (!receipt) return <LinearProgress />

  if (receipt.submitted_at) {
    return (
      <Stack spacing={2}>
        <PageHeader title="Receipt" badge={<SubmittedChip />} />
        <Alert severity="info">This receipt was submitted to the admin and can no longer be changed.</Alert>
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '5fr 7fr' }, alignItems: 'start' }}>
          <Card variant="outlined"><CardContent><ReceiptImage receiptId={receiptId} /></CardContent></Card>
          <Card variant="outlined"><CardContent><ReceiptDetails receipt={receipt} /></CardContent></Card>
        </Box>
        <Button onClick={() => navigate(-1)} sx={{ alignSelf: 'flex-start' }}>Back</Button>
      </Stack>
    )
  }

  const setItem = (i: number, patch: Partial<ItemRow>) =>
    setForm((f) => f && { ...f, items: f.items.map((it, j) => (j === i ? { ...it, ...patch } : it)) })

  // Live arithmetic check (the backend does the same, deterministically).
  const itemsCents = form?.items.reduce((s, it) => s + (inputToCents(it.amount) ?? 0), 0) ?? 0
  const taxC = inputToCents(form?.tax ?? '') ?? 0
  const tipC = inputToCents(form?.tip ?? '') ?? 0
  const totalC = inputToCents(form?.total ?? '')
  const diff = totalC === null ? null : totalC - (itemsCents + taxC + tipC)
  const wanted = billTo === undefined ? suggestedBillTo(options, form?.items ?? []) : billTo
  const chosen = options.find((o) => o.assignment_id === wanted) ?? null

  async function confirm() {
    if (!form) return
    const items = form.items.map((it) => ({ ...it, cents: inputToCents(it.amount) }))
    if (!form.date) return setError('Enter the receipt date')
    if (totalC === null || totalC <= 0) return setError('Enter a valid total')
    if (items.length === 0) return setError('Add at least one item')
    if (items.some((it) => !it.description.trim() || it.cents === null)) return setError('Every item needs a description and a valid amount')
    const payload: ReceiptConfirm = {
      merchant: form.merchant, receipt_date: form.date, subtotal_cents: itemsCents, tax_cents: taxC, tip_cents: tipC,
      total_cents: totalC,
      line_items: items.map((it) => ({ description: it.description.trim(), amount_cents: it.cents!, category: it.category })),
      bill_assignment_id: chosen?.assignment_id ?? null,
    }
    setBusy(true)
    setError('')
    try {
      await api.confirmReceipt(receiptId, payload)
      navigate('/home', { replace: true })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save')
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!window.confirm('Delete this receipt? This cannot be undone.')) return
    try {
      await api.deleteReceipt(receiptId)
      navigate('/receipts', { replace: true })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete')
    }
  }

  async function retry() {
    try {
      await api.retryReceipt(receiptId)
      setForm(null)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not retry')
    }
  }

  return (
    <Stack spacing={2}>
      <PageHeader
        title={receipt.status === 'confirmed' ? 'Edit receipt' : 'Review receipt'}
        badge={<StatusChip status={receipt.status} />}
        subtitle="Check the items, amounts and categories against the receipt, then confirm."
      />

      {receipt.status === 'processing' && (
        <Alert severity="info">The AI is reading this receipt… <LinearProgress sx={{ mt: 1 }} /></Alert>
      )}
      {receipt.status === 'failed' && (
        <Alert severity="error" action={<Button color="inherit" onClick={retry}>Retry AI</Button>}>
          {receipt.error || 'Could not read this receipt.'} You can also fill it in below.
        </Alert>
      )}
      {receipt.warnings.length > 0 && receipt.status === 'needs_review' && (
        <Alert severity="warning">
          <Box component="ul" sx={{ m: 0, pl: 2 }}>{receipt.warnings.map((w) => <li key={w}>{w}</li>)}</Box>
        </Alert>
      )}
      {error && <Alert severity="error">{error}</Alert>}

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '5fr 7fr' }, alignItems: 'start' }}>
        <Card variant="outlined"><CardContent><ReceiptImage receiptId={receiptId} /></CardContent></Card>

        {form && (
          <Card variant="outlined">
            <CardContent>
              <Stack spacing={2}>
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                  <TextField label="Merchant" value={form.merchant} fullWidth
                    onChange={(e) => setForm({ ...form, merchant: e.target.value })} />
                  <TextField label="Date" type="date" value={form.date} required sx={{ minWidth: 170 }}
                    slotProps={{ inputLabel: { shrink: true } }}
                    onChange={(e) => setForm({ ...form, date: e.target.value })} />
                </Stack>

                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Item</TableCell>
                      <TableCell sx={{ width: 110 }}>Amount $</TableCell>
                      <TableCell sx={{ width: 190 }}>Category</TableCell>
                      <TableCell sx={{ width: 40 }} />
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {form.items.map((it, i) => (
                      <TableRow key={i}>
                        <TableCell sx={{ px: 0.5 }}>
                          <TextField size="small" fullWidth value={it.description} placeholder="Description"
                            onChange={(e) => setItem(i, { description: e.target.value })} />
                        </TableCell>
                        <TableCell sx={{ px: 0.5 }}>
                          <TextField size="small" value={it.amount} error={inputToCents(it.amount) === null}
                            slotProps={{ htmlInput: { inputMode: 'decimal' } }}
                            onChange={(e) => setItem(i, { amount: e.target.value })} />
                        </TableCell>
                        <TableCell sx={{ px: 0.5 }}>
                          <TextField select size="small" fullWidth value={it.category}
                            onChange={(e) => setItem(i, { category: e.target.value as Category })}>
                            {CATEGORIES.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
                          </TextField>
                        </TableCell>
                        <TableCell sx={{ px: 0 }}>
                          <IconButton aria-label="Remove item" size="small"
                            onClick={() => setForm({ ...form, items: form.items.filter((_, j) => j !== i) })}>
                            <DeleteIcon fontSize="small" />
                          </IconButton>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                <Button startIcon={<AddIcon />} sx={{ alignSelf: 'flex-start' }}
                  onClick={() => setForm({ ...form, items: [...form.items, { description: '', amount: '', category: form.items.at(-1)?.category ?? 'Other' }] })}>
                  Add item
                </Button>

                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                  <TextField label="Tax $" value={form.tax} error={inputToCents(form.tax) === null}
                    onChange={(e) => setForm({ ...form, tax: e.target.value })} />
                  <TextField label="Tip $" value={form.tip} error={inputToCents(form.tip) === null}
                    onChange={(e) => setForm({ ...form, tip: e.target.value })} />
                  <TextField label="Total paid $" value={form.total} required error={totalC === null}
                    onChange={(e) => setForm({ ...form, total: e.target.value })} />
                </Stack>

                <Typography variant="body2" color={diff !== null && Math.abs(diff) > 5 ? 'warning.main' : 'text.secondary'}>
                  Items {formatCents(itemsCents)} + tax {formatCents(taxC)} + tip {formatCents(tipC)} ={' '}
                  {formatCents(itemsCents + taxC + tipC)}
                  {diff !== null && Math.abs(diff) > 5 && ` · differs from total by ${formatCents(Math.abs(diff))} (shared across items)`}
                </Typography>

                {options.length > 0 && (
                  <TextField select label="Expense" value={chosen ? String(chosen.assignment_id) : ''}
                    onChange={(e) => setBillTo(e.target.value ? Number(e.target.value) : null)}
                    slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}
                    helperText={chosen
                      ? `Reimbursed to you and billed to ${chosen.client_name}`
                        + (chosen.expenses_billable === 'some' ? ` (it pays for ${chosen.billable_categories.join(', ')})` : '')
                      : 'Reimbursed to you only'}>
                    <MenuItem value="">Reimbursable only</MenuItem>
                    {options.map((o) => (
                      <MenuItem key={o.assignment_id} value={String(o.assignment_id)}>
                        Bill to {o.client_name}{o.project_name ? ` · ${o.project_name}` : ''}
                      </MenuItem>
                    ))}
                  </TextField>
                )}

                <Stack direction="row" spacing={1} sx={{ justifyContent: 'space-between' }}>
                  <Button color="error" onClick={remove}>Delete</Button>
                  <Stack direction="row" spacing={1}>
                    <Button onClick={() => navigate(-1)}>Cancel</Button>
                    <Button variant="contained" onClick={confirm} disabled={busy}>
                      {receipt.status === 'confirmed' ? 'Save changes' : 'Confirm'}
                    </Button>
                  </Stack>
                </Stack>
              </Stack>
            </CardContent>
          </Card>
        )}
      </Box>
    </Stack>
  )
}
