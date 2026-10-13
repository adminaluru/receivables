// The user's Overview: this month's hours next to expenses, the "Advance paid" card, and their
// advances (request one, see repayments) under the charts.
import { useCallback, useEffect, useState } from 'react'
import { Alert, Stack } from '@mui/material'
import { api } from '../api/client'
import type { AdvanceSummary } from '../api/types'
import { MonthlyOverviewView } from '../components/MonthlyOverviewView'
import { MyAdvancesSection } from '../components/MyAdvancesSection'
import { PageHeader } from '../components/PageHeader'

const loadMine = (day: string) => api.myMonthlyOverview(day)

export function OverviewPage() {
  const [advances, setAdvances] = useState<AdvanceSummary | null>(null)
  const [error, setError] = useState('')
  const loadAdvances = useCallback(() => {
    api.myAdvances().then(setAdvances).catch((e) => setError(e instanceof Error ? e.message : 'Could not load your advances'))
  }, [])
  useEffect(loadAdvances, [loadAdvances])

  return (
    <Stack spacing={2.5}>
      <PageHeader title="Overview" subtitle="Hours worked, expenses and advances, week by week." />
      <MonthlyOverviewView load={loadMine} advances={advances} />
      {error && <Alert severity="error">{error}</Alert>}
      {advances && <MyAdvancesSection summary={advances} onChanged={loadAdvances} />}
    </Stack>
  )
}
