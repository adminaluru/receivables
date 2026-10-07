// The user's landing page: this month's hours next to expenses.
import { Stack } from '@mui/material'
import { api } from '../api/client'
import { MonthlyOverviewView } from '../components/MonthlyOverviewView'
import { PageHeader } from '../components/PageHeader'

const loadMine = (day: string) => api.myMonthlyOverview(day)

export function OverviewPage() {
  return (
    <Stack spacing={2.5}>
      <PageHeader title="Overview" subtitle="Hours worked and expenses for the month, week by week." />
      <MonthlyOverviewView load={loadMine} />
    </Stack>
  )
}
