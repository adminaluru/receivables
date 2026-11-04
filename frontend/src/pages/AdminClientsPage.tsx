// Billing › Assignments and POs (UI spec 4.5, Phase 3 Step 9): summary tiles, filter chips and one
// card per assignment with its PO usage ring (components/AssignmentBoard.tsx); the purchase orders;
// then the clients, each linking to its client page (contacts, recipients, POs and assignments).
// Admins and the owner only: employees never see bill rates or the margin.
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, CardContent, Chip, FormControlLabel, LinearProgress, Link, Stack, Switch, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { Assignment, Party, PoOut, UserOut } from '../api/types'
import { AssignmentBoard } from '../components/AssignmentBoard'
import { BillableExpensesCard } from '../components/BillableExpensesCard'
import { BulkImport } from '../components/BulkImport'
import { AssignmentDialog, BillRatesDialog, PartyDialog } from '../components/ClientDialogs'
import { InternalBccCard } from '../components/InternalBccCard'
import { PageHeader } from '../components/PageHeader'
import { ProfileClientsHelper } from '../components/ProfileClientsHelper'
import { PurchaseOrdersCard } from '../components/PurchaseOrdersCard'
import { UnassignedHoursCard } from '../components/UnassignedHoursCard'
import { PARTY_TYPES } from '../utils/clients'
import { toIsoDay } from '../utils/format'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

export function AdminClientsPage() {
  const [parties, setParties] = useState<Party[] | null>(null)
  const [assignments, setAssignments] = useState<Assignment[] | null>(null)
  const [pos, setPos] = useState<PoOut[]>([])
  const [people, setPeople] = useState<UserOut[]>([])
  const [error, setError] = useState('')
  const [editingParty, setEditingParty] = useState<Party | 'new' | null>(null)
  const [editingAssignment, setEditingAssignment] = useState<Assignment | 'new' | null>(null)
  const [rates, setRates] = useState<Assignment | null>(null)
  const [onlyNotSet, setOnlyNotSet] = useState(false)
  const [today] = useState(() => toIsoDay(new Date()))
  const [loads, setLoads] = useState(0) // a new or changed assignment can change the hours without a client
  const [imports, setImports] = useState(0) // the PO card loads its own list: remount it after an import

  async function load() {
    setLoads((n) => n + 1)
    try {
      const [p, a, u] = await Promise.all([api.parties(), api.assignments(), api.listUsers()])
      setParties(p)
      setAssignments(a)
      setPeople(u.filter((x) => x.role === 'user'))
    } catch (e) {
      setError(message(e, 'Could not load clients'))
    }
  }

  useEffect(() => { void load() }, [])
  const onPos = useCallback((p: PoOut[]) => setPos(p), [])

  const names = new Map((parties ?? []).map((p) => [p.id, p.name]))
  const notSet = (assignments ?? []).filter((a) => !a.engagement_type)

  return (
    <Stack spacing={3}>
      <PageHeader title="Assignments and purchase orders"
        subtitle="Who works for which client, at what rate, under which PO, and how much of each PO is left."
        actions={(
          <Button variant="contained" startIcon={<AddIcon />}
            disabled={!parties || parties.length === 0 || people.length === 0} onClick={() => setEditingAssignment('new')}>
            Add assignment
          </Button>
        )} />
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {(parties === null || assignments === null) && !error && <LinearProgress />}
      <UnassignedHoursCard refreshKey={loads} />
      <ProfileClientsHelper onConverted={() => void load()} />

      {parties && assignments && (
        <>
          {notSet.length > 0 && (
            <Stack direction="row" sx={{ justifyContent: 'flex-end' }}>
              <FormControlLabel label={`Only engagement type not set (${notSet.length})`}
                control={<Switch size="small" checked={onlyNotSet} onChange={(e) => setOnlyNotSet(e.target.checked)} />} />
            </Stack>
          )}
          {parties.length === 0
            ? <Typography color="text.secondary">Add a client first, then place people with it.</Typography>
            : (
              <AssignmentBoard assignments={onlyNotSet ? notSet : assignments} pos={pos} parties={parties} today={today}
                onRates={setRates} onEdit={setEditingAssignment} />
            )}
        </>
      )}

      {parties && assignments && (
        <PurchaseOrdersCard key={imports} parties={parties} assignments={assignments} onLoaded={onPos} />
      )}

      {parties && (
        <Card>
          <CardContent>
            <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', mb: 1.5 }}>
              <Typography variant="h6">Clients</Typography>
              <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditingParty('new')}>Add client</Button>
            </Stack>
            {parties.length === 0
              ? <Typography color="text.secondary">No clients yet. Add the companies you bill or work through.</Typography>
              : (
                <TableContainer>
                  <Table size="small">
                    <TableHead>
                      <TableRow>
                        <TableCell>Name</TableCell>
                        <TableCell>Type</TableCell>
                        <TableCell>Works through</TableCell>
                        <TableCell align="right">Assignments</TableCell>
                        <TableCell />
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {parties.map((p) => (
                        <TableRow key={p.id}>
                          <TableCell>
                            <Link component={RouterLink} to={`/admin/clients/${p.id}`} sx={{ fontWeight: 700 }}>{p.name}</Link>
                            {p.legal_name && (
                              <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>{p.legal_name}</Typography>
                            )}
                          </TableCell>
                          <TableCell><Chip size="small" label={PARTY_TYPES[p.type]} /></TableCell>
                          <TableCell>{p.parent_party_id !== null ? names.get(p.parent_party_id) : '—'}</TableCell>
                          <TableCell align="right" sx={{ fontFamily: 'monospace' }}>
                            {(assignments ?? []).filter((a) => a.party_id === p.id).length}
                          </TableCell>
                          <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                            <Button size="small" component={RouterLink} to={`/admin/clients/${p.id}`}>Open</Button>
                            <Button size="small" onClick={() => setEditingParty(p)}>Edit</Button>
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

      {parties && <BulkImport onImported={() => { setImports((n) => n + 1); void load() }} />}
      {parties && <BillableExpensesCard />}
      {parties && <InternalBccCard />}

      {editingParty !== null && parties && (
        <PartyDialog party={editingParty === 'new' ? null : editingParty} parties={parties}
          onClose={() => setEditingParty(null)} onSaved={() => { setEditingParty(null); void load() }} />
      )}
      {editingAssignment !== null && parties && (
        <AssignmentDialog assignment={editingAssignment === 'new' ? null : editingAssignment} parties={parties} people={people}
          onClose={() => setEditingAssignment(null)} onSaved={() => { setEditingAssignment(null); void load() }} />
      )}
      {rates !== null && (
        <BillRatesDialog assignment={rates} onClose={() => setRates(null)} onChanged={() => void load()} />
      )}
    </Stack>
  )
}
