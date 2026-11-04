// Pieces shared by the Phase 3 board screens (UI spec 4.5–4.9, Step 9): the summary tile with an
// optional grow-in bar, the usage ring, and the filter chips with counts.
import type { ReactNode } from 'react'
import { Box, Card, CardContent, Chip, LinearProgress, Stack, Typography } from '@mui/material'
import { font } from '../tokens'

export type Tone = 'default' | 'success' | 'warning' | 'error'

const toneColor = (tone: Tone) => (tone === 'default' ? 'text.primary' : tone === 'success' ? 'primary.main' : `${tone}.main`)

/** A summary tile: label, a big value (mono for money), one detail line, and a bar when `fraction` is given. */
export function SummaryTile({ label, value, detail, tone = 'default', fraction, mono = false }: {
  label: string, value: ReactNode, detail?: ReactNode, tone?: Tone, fraction?: number, mono?: boolean
}) {
  return (
    <Card sx={{ height: '100%' }}>
      <CardContent>
        <Typography variant="body2" color="text.secondary">{label}</Typography>
        <Typography variant="h4" sx={{ color: toneColor(tone), fontFamily: mono ? font.mono : undefined, my: 0.5 }}>{value}</Typography>
        {fraction !== undefined && (
          <LinearProgress variant="determinate" value={Math.max(0, Math.min(100, fraction * 100))}
            color={tone === 'default' || tone === 'success' ? 'primary' : tone}
            sx={{ height: 6, borderRadius: 3, mb: 1, bgcolor: 'divider' }} />
        )}
        {detail && <Typography variant="caption" color="text.secondary">{detail}</Typography>}
      </CardContent>
    </Card>
  )
}

/** A ring filled to `percent` (capped at 100 for the drawing; the label shows the real figure). */
export function UsageRing({ percent, tone, size = 76, label }: { percent: number, tone: Tone, size?: number, label?: ReactNode }) {
  const stroke = 8
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const shown = Math.max(0, Math.min(100, percent))
  return (
    <Box sx={{ position: 'relative', width: size, height: size, flexShrink: 0 }} role="img" aria-label={`${Math.round(percent)}%`}>
      <Box component="svg" width={size} height={size} sx={{ transform: 'rotate(-90deg)', display: 'block' }}>
        <Box component="circle" cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} sx={{ stroke: (t) => t.palette.divider }} />
        <Box component="circle" cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} strokeLinecap="round"
          strokeDasharray={`${(shown / 100) * c} ${c}`}
          sx={{ stroke: (t) => (tone === 'error' ? t.palette.error.main : tone === 'warning' ? t.palette.warning.main : t.palette.primary.main),
            transition: 'stroke-dasharray 600ms ease' }} />
      </Box>
      <Box sx={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', textAlign: 'center' }}>
        {label ?? <Typography sx={{ fontFamily: font.mono, fontWeight: 600, fontSize: size / 5 }}>{Math.round(percent)}%</Typography>}
      </Box>
    </Box>
  )
}

/** Filter chips with counts (left out where none is known); the selected one is filled in ink. */
export function FilterChips<K extends string>({ options, value, onChange }: {
  options: { key: K, label: string, count?: number }[], value: K, onChange: (k: K) => void
}) {
  return (
    <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
      {options.map((o) => (
        <Chip key={o.key} label={o.count === undefined ? o.label : `${o.label} ${o.count}`} clickable onClick={() => onChange(o.key)}
          color={o.key === value ? 'secondary' : 'default'} variant={o.key === value ? 'filled' : 'outlined'}
          sx={{ fontWeight: 600, height: 36, px: 0.5 }} />
      ))}
    </Stack>
  )
}

/** A strip of clickable stages (count and total each); the selected one is tinted. */
export function StageStrip<K extends string>({ stages, value, onChange }: {
  stages: { key: K, label: string, count: number, detail: string, tone?: Tone }[], value: K, onChange: (k: K) => void
}) {
  return (
    <Card>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: 'repeat(2, 1fr)', sm: 'repeat(4, 1fr)', md: `repeat(${stages.length}, 1fr)` } }}>
        {stages.map((s, n) => (
          <Box key={s.key} component="button" type="button" onClick={() => onChange(s.key)} aria-pressed={s.key === value}
            sx={{
              all: 'unset', cursor: 'pointer', p: 2.5, borderLeft: n ? 1 : 0, borderColor: 'divider',
              bgcolor: s.key === value ? 'success.light' : 'transparent',
              '&:hover': { bgcolor: s.key === value ? 'success.light' : 'action.hover' },
              '&:focus-visible': { outline: (t) => `3px solid ${t.palette.primary.main}`, outlineOffset: -3 },
            }}>
            <Typography variant="body2" sx={{ fontWeight: 600, color: s.key === value ? 'primary.main' : 'text.primary' }}>{s.label}</Typography>
            <Typography variant="h4" sx={{ color: s.count && s.tone && s.tone !== 'default' ? toneColor(s.tone) : 'text.primary' }}>{s.count}</Typography>
            <Typography variant="caption" color="text.secondary" sx={{ fontFamily: font.mono }}>{s.detail}</Typography>
          </Box>
        ))}
      </Box>
    </Card>
  )
}
