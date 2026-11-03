// A client's page (Phase 3 Step 9), opened from Billing › Assignments and POs: who it is, the people
// placed with it (as cards), its purchase orders, and its contacts, default recipients and emails.
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Box, Button, Card, CardContent, Chip, Grid, LinearProgress, Stack, Typography } from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { Assignment, Party, PoOut, UserOut } from '../api/types'
import { AssignmentBoard } from '../components/AssignmentBoard'
import { ClientContactsPanel } from '../components/ClientContacts'
import { AssignmentDialog, BillRatesDialog, PartyDialog } from '../components/ClientDialogs'
import { PageHeader } from '../components/PageHeader'
import { PurchaseOrdersCard } from '../components/PurchaseOrdersCard'
import { PARTY_TYPES } from '../utils/clients'
import { toIsoDay } from '../utils/format'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

function Fact({ label, children }: { label: string, children: ReactNode }) {
  return (
    <Box>
      <Typography variant="overline" color="text.secondary">{label}</Typography>
      <Typography sx={{ whiteSpace: 'pre-line' }}>{children}</Typography>
    </Box>
  )
}

export function AdminClientPage() {
  const id = Number(useParams().id)
  const [parties, setParties] = useState<Party[] | null>(null)
  const [assignments, setAssignments] = useState<Assignment[] | null>(null)
  const [people, setPeople] = useState<UserOut[]>([])
  const [pos, setPos] = useState<PoOut[]>([])
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)
  const [editingAssignment, setEditingAssignment] = useState<Assignment | 'new' | null>(null)
  const [rates, setRates] = useState<Assignment | null>(null)
  const [today] = useState(() => toIsoDay(new Date()))

  const load = useCallback(async () => {
    try {
      const [p, a, u] = await Promise.all([api.parties(), api.assignments(), api.listUsers()])
      setParties(p)
      setAssignments(a)
      setPeople(u.filter((x) => x.role === 'user'))
    } catch (e) {
      setError(message(e, 'Could not load the client'))
    }
  }, [])
  useEffect(() => { void load() }, [load])
  const onPos = useCallback((p: PoOut[]) => setPos(p), [])

  const party = parties?.find((p) => p.id === id) ?? null
  if (parties && !party) return <Alert severity="error">Client not found.</Alert>
  const mine = (assignments ?? []).filter((a) => a.party_id === id)
  const via = party?.parent_party_id != null ? parties?.find((p) => p.id === party.parent_party_id)?.name : null
  const reachedThrough = (parties ?? []).filter((p) => p.parent_party_id === id)

  return (
    <Stack spacing={3}>
      <PageHeader title={party?.name ?? 'Client'} badge={party && <Chip size="small" label={PARTY_TYPES[party.type]} />}
        actions={party && <Button onClick={() => setEditing(true)}>Edit client</Button>} />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {(!parties || !assignments) && !error && <LinearProgress />}

      {party && (
        <Card>
          <CardContent>
            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 4 }}><Fact label="Legal name">{party.legal_name || '—'}</Fact></Grid>
              <Grid size={{ xs: 12, sm: 4 }}><Fact label="Address">{party.address || '—'}</Fact></Grid>
              <Grid size={{ xs: 12, sm: 4 }}>
                <Fact label="Works through">{via ?? 'No one (direct)'}</Fact>
                {reachedThrough.length > 0 && (
                  <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                    Reached through it: {reachedThrough.map((p) => p.name).join(', ')}
                  </Typography>
                )}
              </Grid>
            </Grid>
          </CardContent>
        </Card>
      )}

      {party && parties && assignments && (
        <Box>
          <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1.5 }}>
            <Typography variant="h6">Assignments</Typography>
            <Button startIcon={<AddIcon />} disabled={people.length === 0} onClick={() => setEditingAssignment('new')}>
              Add assignment
            </Button>
          </Stack>
          <AssignmentBoard assignments={mine} pos={pos} parties={parties} today={today} summary={false}
            onRates={setRates} onEdit={setEditingAssignment} />
        </Box>
      )}

      {party && parties && assignments && (
        <PurchaseOrdersCard parties={parties} assignments={assignments} partyId={id} onLoaded={onPos} />
      )}
      {party && <ClientContactsPanel key={party.id} party={party} />}

      {editing && party && parties && (
        <PartyDialog party={party} parties={parties} onClose={() => setEditing(false)}
          onSaved={() => { setEditing(false); void load() }} />
      )}
      {editingAssignment !== null && parties && (
        <AssignmentDialog assignment={editingAssignment === 'new' ? null : editingAssignment}
          parties={parties} people={people} defaultPartyId={id}
          onClose={() => setEditingAssignment(null)} onSaved={() => { setEditingAssignment(null); void load() }} />
      )}
      {rates !== null && <BillRatesDialog assignment={rates} onClose={() => setRates(null)} onChanged={() => void load()} />}
    </Stack>
  )
}
