// The employee's Advances (UI spec 2.3): every advance with its repayments, and Request advance.
// It used to sit under the charts on Overview; Overview is now part of Home.
import { useCallback, useEffect, useState } from 'react'
import { Alert, LinearProgress, Stack } from '@mui/material'
import { api } from '../api/client'
import type { AdvanceSummary } from '../api/types'
import { MyAdvancesSection } from '../components/MyAdvancesSection'
import { PageHeader } from '../components/PageHeader'

export function AdvancesPage() {
  const [advances, setAdvances] = useState<AdvanceSummary | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    api.myAdvances().then(setAdvances).catch((e) => setError(e instanceof Error ? e.message : 'Could not load your advances'))
  }, [])
  useEffect(load, [load])

  return (
    <Stack spacing={2.5}>
      <PageHeader title="Advances" subtitle="Request an advance on your pay and follow its repayments." />
      {error && <Alert severity="error">{error}</Alert>}
      {!advances && !error && <LinearProgress />}
      {advances && <MyAdvancesSection summary={advances} onChanged={load} />}
    </Stack>
  )
}
