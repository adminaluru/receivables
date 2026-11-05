// The Company page's invoice settings (Phase 3 Step 7, owner only): the seller on every invoice
// (legal name and address), the second-person check, and the bank details printed on invoices.
// Bank details are entered with the owner's password, stored encrypted, and shown here only as the
// last 4 digits; every change emails the owner and all admins.
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, Grid,
  Stack, Switch, TextField, Typography,
} from '@mui/material'
import { api } from '../api/client'
import { useOpened } from './useOpened'
import type { BankDetailsIn, CompanyBillingOut } from '../api/types'
import { formatWhen } from '../utils/format'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)
const EMPTY_BANK: BankDetailsIn = {
  password: '', account_name: '', bank_name: '', account_number: '', routing_number: '', swift: '', bank_address: '',
}

function BankDialog({ open, mode, onClose, onSaved }: {
  open: boolean, mode: 'set' | 'remove', onClose: () => void, onSaved: (b: CompanyBillingOut) => void
}) {
  const [form, setForm] = useState<BankDetailsIn>(EMPTY_BANK)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (useOpened(open)) { setForm(EMPTY_BANK); setError('') }
  const set = (patch: Partial<BankDetailsIn>) => setForm((f) => ({ ...f, ...patch }))

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSaved(mode === 'set' ? await api.setBankDetails(form) : await api.removeBankDetails(form.password))
    } catch (err) {
      setError(message(err, 'Could not save the bank details'))
    } finally {
      setBusy(false)
    }
  }

  const ready = form.password && (mode === 'remove'
    || (form.account_name.trim() && form.bank_name.trim() && form.account_number.replace(/\s/g, '').length >= 4))
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm" slotProps={{ paper: { component: 'form', onSubmit: save } }}>
      <DialogTitle>{mode === 'set' ? 'Bank details for invoices' : 'Remove the bank details?'}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 0.5 }}>
          {error && <Alert severity="error">{error}</Alert>}
          {mode === 'set' && (
            <>
              <Typography variant="body2" color="text.secondary">
                Printed on invoices to clients whose policy shows bank details. The app keeps them encrypted and shows only
                the last 4 digits. The owner and every admin are emailed about the change, and the next invoice to each
                client needs a “Confirm” tick before it is submitted.
              </Typography>
              <TextField label="Account name" required value={form.account_name} slotProps={{ htmlInput: { maxLength: 200 } }}
                onChange={(e) => set({ account_name: e.target.value })} />
              <TextField label="Bank" required value={form.bank_name} slotProps={{ htmlInput: { maxLength: 200 } }}
                onChange={(e) => set({ bank_name: e.target.value })} />
              <TextField label="Account number or IBAN" required value={form.account_number} autoComplete="off"
                slotProps={{ htmlInput: { maxLength: 40 } }} onChange={(e) => set({ account_number: e.target.value })} />
              <Grid container spacing={2}>
                <Grid size={{ xs: 12, sm: 7 }}>
                  <TextField label="Routing number or sort code" fullWidth value={form.routing_number} autoComplete="off"
                    slotProps={{ htmlInput: { maxLength: 30 } }} onChange={(e) => set({ routing_number: e.target.value })} />
                </Grid>
                <Grid size={{ xs: 12, sm: 5 }}>
                  <TextField label="SWIFT / BIC" fullWidth value={form.swift} slotProps={{ htmlInput: { maxLength: 11 } }}
                    onChange={(e) => set({ swift: e.target.value.toUpperCase() })} />
                </Grid>
              </Grid>
              <TextField label="Bank address (optional)" multiline minRows={2} value={form.bank_address}
                slotProps={{ htmlInput: { maxLength: 500 } }} onChange={(e) => set({ bank_address: e.target.value })} />
            </>
          )}
          {mode === 'remove' && (
            <Typography variant="body2">Invoices will no longer show bank details. The owner and every admin are emailed.</Typography>
          )}
          <TextField label="Your password" type="password" required value={form.password} autoComplete="current-password"
            helperText="Re-enter your password to change bank details." onChange={(e) => set({ password: e.target.value })} />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="contained" color={mode === 'remove' ? 'error' : 'primary'} disabled={busy || !ready}>
          {mode === 'set' ? 'Save bank details' : 'Remove'}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

export function CompanyBillingCard() {
  const [billing, setBilling] = useState<CompanyBillingOut | null>(null)
  const [legalName, setLegalName] = useState('')
  const [address, setAddress] = useState('')
  const [secondPerson, setSecondPerson] = useState(false)
  const [bankDialog, setBankDialog] = useState<'set' | 'remove' | null>(null)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [busy, setBusy] = useState(false)

  function show(b: CompanyBillingOut) {
    setBilling(b)
    setLegalName(b.legal_name)
    setAddress(b.address)
    setSecondPerson(b.second_person_check)
  }

  useEffect(() => {
    api.companyBilling().then(show).catch((e) => setError(message(e, 'Could not load the invoice settings')))
  }, [])

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setSaved('')
    try {
      show(await api.updateCompanyBilling({ legal_name: legalName, address, second_person_check: secondPerson }))
      setSaved('Saved.')
    } catch (err) {
      setError(message(err, 'Could not save'))
    } finally {
      setBusy(false)
    }
  }

  if (!billing) return error ? <Alert severity="error">{error}</Alert> : null
  return (
    <>
      <Card component="form" onSubmit={save}>
        <CardContent>
          <Stack spacing={2.5}>
            <Box>
              <Typography variant="h6">On your invoices</Typography>
              <Typography variant="body2" color="text.secondary">
                The seller on every invoice. Invoices can’t be marked Ready until both are filled in.
              </Typography>
            </Box>
            {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
            {saved && <Alert severity="success" onClose={() => setSaved('')}>{saved}</Alert>}
            <TextField label="Legal name" value={legalName} slotProps={{ htmlInput: { maxLength: 200 } }}
              onChange={(e) => setLegalName(e.target.value)} />
            <TextField label="Address" multiline minRows={3} value={address} slotProps={{ htmlInput: { maxLength: 1000 } }}
              onChange={(e) => setAddress(e.target.value)} />
            <FormControlLabel control={<Switch checked={secondPerson} onChange={(e) => setSecondPerson(e.target.checked)} />}
              label="Second-person check: whoever built an invoice can’t submit it (needs at least two active admins)" />
            <Box><Button type="submit" variant="contained" disabled={busy}>Save</Button></Box>
          </Stack>
        </CardContent>
      </Card>

      <Card>
        <CardContent>
          <Stack spacing={1.5}>
            <Typography variant="h6">Bank details</Typography>
            {billing.has_bank_details
              ? <Typography>Account ending <b>{billing.bank_last4}</b></Typography>
              : <Typography color="text.secondary">None. Invoices show no bank details.</Typography>}
            {billing.bank_changed_at && (
              <Typography variant="body2" color="text.secondary">
                Last changed {formatWhen(billing.bank_changed_at)} by {billing.bank_changed_by_email}.
              </Typography>
            )}
            <Typography variant="body2" color="text.secondary">
              Shown only on invoices to clients whose policy has “Show bank details on invoices” switched on.
            </Typography>
            <Stack direction="row" spacing={1}>
              <Button variant="outlined" onClick={() => setBankDialog('set')}>
                {billing.has_bank_details ? 'Change bank details' : 'Add bank details'}
              </Button>
              {billing.has_bank_details && <Button color="error" onClick={() => setBankDialog('remove')}>Remove</Button>}
            </Stack>
          </Stack>
        </CardContent>
      </Card>
      <BankDialog open={bankDialog !== null} mode={bankDialog ?? 'set'} onClose={() => setBankDialog(null)}
        onSaved={(b) => { show(b); setBankDialog(null); setSaved('Bank details updated. The owner and every admin were emailed.') }} />
    </>
  )
}
