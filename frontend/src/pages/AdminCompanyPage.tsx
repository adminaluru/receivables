// The owner's Company page: display name, logo, primary colour, email sender name, time zone and the
// date from which hours need a client. Everyone in the company sees the result in the app bar and in
// the app's colour; emails go out as "<sender name> via Hourwisely". Every policy date (billing
// periods, deadlines, due dates) uses the time zone. Below: the seller on invoices and the bank details
// (components/CompanyBillingCard.tsx).
import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'
import { Alert, Autocomplete, Box, Button, Card, CardContent, LinearProgress, Stack, TextField, Typography } from '@mui/material'
import { api } from '../api/client'
import type { CompanyBrief } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { CompanyBillingCard } from '../components/CompanyBillingCard'
import { PoweredBy } from '../components/CompanyBrand'
import { useCompanyLogo } from '../components/useCompanyLogo'
import { PageHeader } from '../components/PageHeader'

const HEX = /^#[0-9a-fA-F]{6}$/
const MIN_CONTRAST = 3 // same rule as the server: white button text must stay readable

/** The browser's IANA time zones (the server checks the choice against its own list). */
const TIME_ZONES: string[] = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : []

/** WCAG contrast ratio between a "#rrggbb" colour and white. */
function contrastWithWhite(hex: string): number {
  const channel = (i: number) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  return 1.05 / (0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5) + 0.05)
}

export function AdminCompanyPage() {
  const { refresh } = useAuth()
  const [company, setCompany] = useState<CompanyBrief | null>(null)
  const [displayName, setDisplayName] = useState('')
  const [color, setColor] = useState('')
  const [sender, setSender] = useState('')
  const [timeZone, setTimeZone] = useState('')
  const [cutoff, setCutoff] = useState('')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [busy, setBusy] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const logo = useCompanyLogo(company)

  function show(c: CompanyBrief) {
    setCompany(c)
    setDisplayName(c.display_name)
    setColor(c.primary_color)
    setSender(c.email_sender_name)
    setTimeZone(c.time_zone)
    setCutoff(c.assignment_cutoff_date)
  }

  useEffect(() => {
    api.companySettings().then(show).catch((e) => setError(e instanceof Error ? e.message : 'Could not load the settings'))
  }, [])

  async function run(action: () => Promise<CompanyBrief>, done: string) {
    setBusy(true)
    setError('')
    setSaved('')
    try {
      show(await action())
      setSaved(done)
      await refresh() // the app bar and colour follow at once
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save')
    } finally {
      setBusy(false)
    }
  }

  function save(e: FormEvent) {
    e.preventDefault()
    void run(() => api.updateCompanySettings({
      display_name: displayName, primary_color: color, email_sender_name: sender, time_zone: timeZone,
      assignment_cutoff_date: cutoff,
    }), 'Saved.')
  }

  function upload(file: File | undefined) {
    if (fileInput.current) fileInput.current.value = '' // choosing the same file again still uploads
    if (file) void run(() => api.uploadCompanyLogo(file), 'Logo updated.')
  }

  const colorValid = color === '' || HEX.test(color)
  const tooLight = colorValid && color !== '' && contrastWithWhite(color) < MIN_CONTRAST
  const senderShown = `${sender.trim() || displayName.trim() || company?.name || ''} via Hourwisely`

  return (
    <Stack spacing={3}>
      <PageHeader title="Company"
        subtitle="Your company’s name, logo and colour in the app, the sender name on its emails, its time zone, from when hours need a client, and how it appears on invoices." />
      {error && <Alert severity="error">{error}</Alert>}
      {saved && <Alert severity="success">{saved}</Alert>}
      {company === null && !error && <LinearProgress />}

      {company && (
        <>
          <Card>
            <CardContent>
              <Stack spacing={2}>
                <Typography variant="h6">Logo</Typography>
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: { sm: 'center' } }}>
                  <Box sx={{ width: 220, height: 72, border: 1, borderColor: 'divider', borderRadius: 2, display: 'flex',
                    alignItems: 'center', justifyContent: 'center', p: 1, bgcolor: 'background.paper' }}>
                    {logo
                      ? <Box component="img" src={logo} alt="Company logo" sx={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
                      : <Typography color="text.secondary" variant="body2">No logo: your name is shown</Typography>}
                  </Box>
                  <Stack direction="row" spacing={1}>
                    <Button variant="outlined" disabled={busy} onClick={() => fileInput.current?.click()}>
                      {company.has_logo ? 'Replace logo' : 'Upload logo'}
                    </Button>
                    {company.has_logo && (
                      <Button color="error" disabled={busy} onClick={() => void run(() => api.removeCompanyLogo(), 'Logo removed.')}>
                        Remove
                      </Button>
                    )}
                  </Stack>
                  <input ref={fileInput} type="file" hidden accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => upload(e.target.files?.[0])} />
                </Stack>
                <Typography variant="body2" color="text.secondary">
                  PNG, JPG or WEBP (not SVG). It is resized to at most 512 pixels; a wide logo on a transparent background looks best.
                </Typography>
                <PoweredBy />
              </Stack>
            </CardContent>
          </Card>

          <Card component="form" onSubmit={save}>
            <CardContent>
              <Stack spacing={2.5}>
                <Typography variant="h6">Name, colour, email, time zone and client hours</Typography>
                <TextField label="Company name shown in the app" value={displayName} required
                  onChange={(e) => setDisplayName(e.target.value)} slotProps={{ htmlInput: { maxLength: 200 } }} />
                <Stack direction="row" spacing={1.5} sx={{ alignItems: 'flex-start' }}>
                  <Box component="input" type="color" aria-label="Pick a colour" value={HEX.test(color) ? color : '#2f5bd3'}
                    onChange={(e: ChangeEvent<HTMLInputElement>) => setColor(e.target.value)}
                    sx={{ width: 56, height: 56, p: 0.5, border: 1, borderColor: 'divider', borderRadius: 1, bgcolor: 'transparent', cursor: 'pointer' }} />
                  <TextField label="Primary colour" value={color} placeholder="#1f7a5c" sx={{ flexGrow: 1 }}
                    onChange={(e) => setColor(e.target.value.trim())}
                    error={!colorValid || tooLight}
                    helperText={!colorValid ? 'Use a colour like #1f7a5c'
                      : tooLight ? 'Too light: white text on it would be hard to read. Pick a darker one.'
                        : 'Used for buttons and highlights. Leave empty for the Hourwisely colour.'} />
                </Stack>
                {colorValid && color !== '' && !tooLight && (
                  <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
                    <Typography variant="body2" color="text.secondary">Preview:</Typography>
                    <Button variant="contained" disableElevation sx={{ bgcolor: color, '&:hover': { bgcolor: color } }}>Approve</Button>
                  </Stack>
                )}
                <TextField label="Email sender name" value={sender} placeholder={displayName}
                  onChange={(e) => setSender(e.target.value)} slotProps={{ htmlInput: { maxLength: 100 } }}
                  helperText={`Emails show as from “${senderShown}”. Leave empty to use the company name.`} />
                <Autocomplete
                  options={TIME_ZONES.includes(timeZone) || !timeZone ? TIME_ZONES : [timeZone, ...TIME_ZONES]}
                  value={timeZone || null} disableClearable={Boolean(timeZone)}
                  onChange={(_e, value) => setTimeZone(value ?? '')}
                  renderInput={(params) => (
                    <TextField {...params} label="Time zone" required
                      helperText="Billing periods, deadlines and due dates use this time zone." />
                  )} />
                <TextField label="Hours need a client from" type="date" value={cutoff} required
                  onChange={(e) => setCutoff(e.target.value)} slotProps={{ inputLabel: { shrink: true } }}
                  helperText="From this date, work hours need a client. Hours without one are listed under Billing › Assignments and POs. Earlier days are left as they are." />
                <Box>
                  <Button type="submit" variant="contained"
                    disabled={busy || !colorValid || tooLight || !displayName.trim() || !timeZone || !cutoff}>
                    Save
                  </Button>
                </Box>
              </Stack>
            </CardContent>
          </Card>

          <CompanyBillingCard />
        </>
      )}
    </Stack>
  )
}
