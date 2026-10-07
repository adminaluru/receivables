// Dependency-free charts for the monthly overview. Mark specs follow the dataviz guidance:
// thin columns with 4px rounded tops anchored to the baseline, a 2px surface gap between
// stacked segments, hairline recessive grid, per-mark hover tooltips, legends that carry values.
import { Box, Stack, Tooltip, Typography } from '@mui/material'
import { CHART } from '../utils/chartColors'

export interface Segment {
  name: string
  value: number
  color: string
}

export interface StackDatum {
  key: string
  label: string
  segments: Segment[]   // bottom → top
  tooltip: string
  highlight?: boolean
}

/** "Nice" axis maximum: rounds up to 1/2/2.5/5 × 10^n in display units (hours, dollars…).
 *  When every value is zero, `emptyMax` keeps a sensible empty frame (e.g. 40h, $100). */
function niceMax(raw: number, unit: number, emptyMax: number): number {
  if (raw <= 0) return emptyMax
  const v = raw / unit
  const step = 10 ** Math.floor(Math.log10(v))
  const nice = [1, 2, 2.5, 5, 10].map((m) => m * step).find((n) => n >= v) ?? 10 * step
  return nice * unit
}

interface StackedProps {
  data: StackDatum[]
  /** Formats axis ticks. */
  format: (value: number) => string
  /** Display unit for nice rounding (60 for minutes→hours, 100 for cents→dollars). */
  unit: number
  emptyMax: number
  height?: number
  ariaLabel: string
}

/** Vertical stacked columns with a hairline grid at 0, half and the axis max. */
export function StackedColumnChart({ data, format, unit, emptyMax, height = 160, ariaLabel }: StackedProps) {
  const totals = data.map((d) => d.segments.reduce((s, x) => s + x.value, 0))
  const max = niceMax(Math.max(0, ...totals), unit, emptyMax)
  const ticks = [max, max / 2, 0]

  return (
    <Box role="img" aria-label={ariaLabel} sx={{ display: 'grid', gridTemplateColumns: '44px 1fr', columnGap: 1 }}>
      {/* y-axis ticks, aligned to the gridlines */}
      <Box sx={{ position: 'relative', height }}>
        {ticks.map((t, i) => (
          <Typography key={t} variant="caption" color="text.secondary"
            sx={{ position: 'absolute', right: 0, top: `${(i / 2) * 100}%`, transform: 'translateY(-50%)', fontVariantNumeric: 'tabular-nums', lineHeight: 1 }}>
            {format(t)}
          </Typography>
        ))}
      </Box>

      <Box sx={{ position: 'relative', height }}>
        {ticks.map((t, i) => (
          <Box key={t} sx={{ position: 'absolute', left: 0, right: 0, top: `${(i / 2) * 100}%`, borderTop: 1,
            borderColor: i === 2 ? CHART.neutral : CHART.grid }} />
        ))}
        <Box sx={{ position: 'absolute', inset: 0, display: 'grid', gridTemplateColumns: `repeat(${data.length}, minmax(0, 1fr))` }}>
          {data.map((d, i) => (
            <Tooltip key={d.key} title={d.tooltip} placement="top" arrow>
              {/* the whole column is the hit target, not just the bar */}
              <Box tabIndex={0} sx={{ height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'flex-end',
                alignItems: 'center', cursor: 'default', borderRadius: 1, '&:hover, &:focus-visible': { bgcolor: 'rgba(22,33,58,0.03)' }, outline: 'none' }}>
                <Box sx={{ width: '46%', maxWidth: 40, display: 'flex', flexDirection: 'column-reverse', gap: '2px' }}>
                  {d.segments.filter((s) => s.value > 0).map((s, j, shown) => (
                    <Box key={s.name} sx={{
                      height: `${(s.value / max) * height}px`,
                      minHeight: '2px',
                      bgcolor: s.color,
                      borderRadius: j === shown.length - 1 ? '4px 4px 0 0' : 0,
                    }} />
                  ))}
                  {totals[i] === 0 && <Box sx={{ height: '2px', bgcolor: CHART.neutral, borderRadius: '2px 2px 0 0' }} />}
                </Box>
              </Box>
            </Tooltip>
          ))}
        </Box>
      </Box>

      {/* x-axis labels */}
      <span />
      <Box sx={{ display: 'grid', gridTemplateColumns: `repeat(${data.length}, minmax(0, 1fr))`, mt: 0.75 }}>
        {data.map((d) => (
          <Typography key={d.key} variant="caption" noWrap align="center"
            sx={{ color: d.highlight ? 'text.primary' : 'text.secondary', fontWeight: d.highlight ? 700 : 400, px: 0.25 }}>
            {d.label}
          </Typography>
        ))}
      </Box>
    </Box>
  )
}

export interface DonutSlice {
  name: string
  value: number
  color: string
  /** Formatted value for the legend, e.g. "18h". */
  display: string
}

/** Part-to-whole ring (≤ 3 slices here) with a center total and a 2px gap between slices.
 *  With no data it draws an empty gray ring — the frame that fills in as the month goes on. */
export function DonutChart({ slices, centerValue, centerLabel, size = 160, ariaLabel }: {
  slices: DonutSlice[]; centerValue: string; centerLabel: string; size?: number; ariaLabel: string
}) {
  const total = slices.reduce((s, x) => s + x.value, 0)
  const stroke = 22
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const gap = total > 0 && slices.filter((s) => s.value > 0).length > 1 ? 2 : 0
  let offset = 0

  return (
    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={3} sx={{ alignItems: 'center' }}>
      <Box sx={{ position: 'relative', width: size, height: size, flexShrink: 0 }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={ariaLabel}>
          <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={CHART.empty} strokeWidth={stroke} />
          {total > 0 && slices.map((s) => {
            if (s.value <= 0) return null
            const len = (s.value / total) * c
            const dash = Math.max(len - gap, 0.5)
            const el = (
              <Tooltip key={s.name} title={`${s.name}: ${s.display} (${Math.round((s.value / total) * 100)}%)`} arrow>
                <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={s.color} strokeWidth={stroke}
                  strokeDasharray={`${dash} ${c - dash}`} strokeDashoffset={-offset}
                  transform={`rotate(-90 ${size / 2} ${size / 2})`} style={{ cursor: 'default' }} />
              </Tooltip>
            )
            offset += len
            return el
          })}
        </svg>
        <Box sx={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', textAlign: 'center', pointerEvents: 'none' }}>
          <div>
            <Typography sx={{ fontWeight: 700, fontSize: '1.35rem', lineHeight: 1.1 }}>{centerValue}</Typography>
            <Typography variant="caption" color="text.secondary">{centerLabel}</Typography>
          </div>
        </Box>
      </Box>
      <ChartLegend items={slices.map((s) => ({
        color: s.color, label: s.name, value: s.display,
        share: total > 0 ? `${Math.round((s.value / total) * 100)}%` : undefined,
      }))} vertical />
    </Stack>
  )
}

/** Legend: swatch + label + value (text stays in text ink, never the series color). */
export function ChartLegend({ items, vertical = false }: {
  items: { color: string; label: string; value?: string; share?: string }[]; vertical?: boolean
}) {
  return (
    <Stack direction={vertical ? 'column' : 'row'} spacing={vertical ? 1 : 2.5} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
      {items.map((it) => (
        <Stack key={it.label} direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <Box sx={{ width: 10, height: 10, borderRadius: '3px', bgcolor: it.color, flexShrink: 0 }} />
          <Typography variant="body2" color="text.secondary">{it.label}</Typography>
          {it.value && <Typography variant="body2" sx={{ fontWeight: 650 }}>{it.value}</Typography>}
          {it.share && <Typography variant="body2" color="text.secondary">{it.share}</Typography>}
        </Stack>
      ))}
    </Stack>
  )
}
