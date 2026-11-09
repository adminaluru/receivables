// A thin notice on every page of the public demo (APP_ENV=demo): the data is made up, and whatever a
// visitor changes is put back every night.
import { Box, Typography } from '@mui/material'

import { useMeta } from '../api/useMeta'

/** "03:00" → "3:00 AM"; "15:30" → "3:30 PM". */
function clockTime(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number)
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`
}

const ZONE_NAMES: Record<string, string> = { 'America/Chicago': 'Central time' }

export function DemoBanner() {
  const meta = useMeta()
  if (!meta?.demo) return null
  const when = meta.demo_reset_time
    ? ` It resets every night at ${clockTime(meta.demo_reset_time)}${
      meta.demo_time_zone ? ` ${ZONE_NAMES[meta.demo_time_zone] ?? meta.demo_time_zone}` : ''}.`
    : ''
  return (
    <Box role="note" aria-label="Demo notice"
      sx={{ bgcolor: 'warning.light', color: 'warning.contrastText', px: 2, py: 0.5, textAlign: 'center' }}>
      <Typography variant="body2" component="p" sx={{ fontWeight: 600 }}>
        Demo: every company, person and number here is made up.{when}
      </Typography>
    </Box>
  )
}
