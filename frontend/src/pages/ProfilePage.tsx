// The employee's landing page: their profile, role and responsibilities, and the client they work
// for. Role and client details are set by an admin; the employee edits their own contact details.
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress, Stack, TextField, Typography,
} from '@mui/material'
import EditOutlinedIcon from '@mui/icons-material/EditOutlined'
import { api } from '../api/client'
import type { EmployeeProfileOut, ProfilePersonalIn } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { ProfileView } from '../components/ProfileView'
import { fieldErrors, hasErrors, nameError, phoneError } from '../utils/validation'

function ContactDialog({ profile, onClose, onSaved }: {
  profile: EmployeeProfileOut
  onClose: () => void
  onSaved: (p: EmployeeProfileOut) => void
}) {
  const [values, setValues] = useState<ProfilePersonalIn>({
    phone: profile.phone, address: profile.address,
    emergency_contact_name: profile.emergency_contact_name, emergency_contact_phone: profile.emergency_contact_phone,
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [showErrors, setShowErrors] = useState(false)
  const errors: Partial<Record<keyof ProfilePersonalIn, string>> = {
    phone: phoneError(values.phone),
    emergency_contact_name: nameError(values.emergency_contact_name),
    emergency_contact_phone: phoneError(values.emergency_contact_phone),
  }
  const bind = (field: keyof ProfilePersonalIn) => ({
    value: values[field],
    onChange: (e: { target: { value: string } }) => setValues((v) => ({ ...v, [field]: e.target.value })),
    ...fieldErrors(errors, showErrors)(field),
  })

  async function save(e: FormEvent) {
    e.preventDefault()
    if (hasErrors(errors)) {
      setShowErrors(true)
      return
    }
    setBusy(true)
    setError('')
    try {
      onSaved(await api.updateMyContact(values))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save your details')
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <form noValidate onSubmit={save}>
        <DialogTitle>Edit contact details</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            <TextField label="Phone" type="tel" autoComplete="tel" autoFocus placeholder="(847) 555-0123" {...bind('phone')} />
            <TextField label="Address" multiline minRows={2} autoComplete="street-address" {...bind('address')} />
            <TextField label="Emergency contact name" {...bind('emergency_contact_name')} />
            <TextField label="Emergency contact phone" type="tel" {...bind('emergency_contact_phone')} />
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Saving…' : 'Save'}</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

export function ProfilePage() {
  const [profile, setProfile] = useState<EmployeeProfileOut | null>(null)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)

  useEffect(() => {
    api.myProfile().then(setProfile).catch((e) => setError(e instanceof Error ? e.message : 'Could not load your profile'))
  }, [])

  return (
    <Stack spacing={2.5}>
      <PageHeader title="My profile" subtitle="Your role, your responsibilities and the client you work for." />
      {error && <Alert severity="error">{error}</Alert>}
      {!profile ? (!error && <LinearProgress />) : (
        <ProfileView
          profile={profile}
          contactAction={<Button size="small" startIcon={<EditOutlinedIcon />} onClick={() => setEditing(true)}>Edit</Button>}
          note={
            <Typography variant="caption" color="text.secondary">
              Your role and client details are kept up to date by your administrator. If something is wrong, let them know.
            </Typography>
          }
        />
      )}
      {editing && profile && (
        <ContactDialog profile={profile} onClose={() => setEditing(false)}
          onSaved={(p) => { setProfile(p); setEditing(false) }} />
      )}
    </Stack>
  )
}
