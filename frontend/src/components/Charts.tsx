// Small, dependency-free charts. Each shows ONE series, so one hue (theme primary) and
// no legend; values are printed as text, and every bar has a hover tooltip.
import { Box, Tooltip, Typography } from '@mui/material'
import { formatCents } from '../utils/format'

export interface BarDatum {
  key: string
  label: string
  value: number // cents
  tooltip?: string
  highlight?: boolean
}

/** Horizontal bars, largest first — category breakdown. */
export function HBarList({ data, total }: { data: BarDatum[]; total: number }) {
  const max = Math.max(...data.map((d) => d.value), 1)
  return (
    <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0, display: 'grid', gap: 1.25 }}>
      {data.map((d) => {
        const pct = total > 0 ? Math.round((d.value / total) * 100) : 0
        return (
          <Tooltip key={d.key} title={`${d.label}: ${formatCents(d.value)} (${pct}% of week)`} placement="top" arrow>
            <Box
              component="li"
              sx={{
                display: 'grid',
                gridTemplateColumns: { xs: '110px 1fr 88px', sm: '160px 1fr 120px' },
                alignItems: 'center',
                gap: 1.5,
              }}
            >
              <Typography variant="body2" noWrap>
                {d.label}
              </Typography>
              <Box sx={{ height: 14, bgcolor: 'grey.200', borderRadius: '0 4px 4px 0' }}>
                <Box
                  sx={{
                    height: '100%',
                    width: `${(d.value / max) * 100}%`,
                    minWidth: '2px', // MUI reads numbers <= 1 as percentages, so use px strings
                    bgcolor: 'primary.main',
                    borderRadius: '0 4px 4px 0',
                  }}
                />
              </Box>
              <Typography variant="body2" sx={{ textAlign: 'right', fontFamily: (t) => t.typography.mono.fontFamily, fontVariantNumeric: 'tabular-nums' }}>
                {formatCents(d.value)} <Box component="span" sx={{ color: 'text.secondary' }}>{pct}%</Box>
              </Typography>
            </Box>
          </Tooltip>
        )
      })}
    </Box>
  )
}

/** Vertical columns — spend by day, or weekly trend. */
export function ColumnChart({ data, height = 120, format = formatCents }: {
  data: BarDatum[]
  height?: number
  /** How values are written in tooltips and the screen-reader label (default: dollars from cents). */
  format?: (value: number) => string
}) {
  const max = Math.max(...data.map((d) => d.value), 1)
  return (
    <Box
      role="img"
      aria-label={data.map((d) => `${d.label} ${format(d.value)}`).join(', ')}
      sx={{ display: 'grid', gridTemplateColumns: `repeat(${data.length}, minmax(0, 1fr))`, gap: '2px', alignItems: 'end' }}
    >
      {data.map((d) => (
        <Tooltip key={d.key} title={d.tooltip ?? `${d.label}: ${format(d.value)}`} placement="top" arrow>
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.5, px: 0.25, minWidth: 0 }}>
            <Box sx={{ height, width: '100%', display: 'flex', alignItems: 'flex-end', justifyContent: 'center' }}>
              <Box
                sx={{
                  width: '70%',
                  maxWidth: 36,
                  height: `${(d.value / max) * 100}%`,
                  minHeight: d.value > 0 ? '3px' : '1px', // px strings: MUI would read 1 as 100%
                  // Teal bars (5:1 on white), the highlighted one darker; empty days a neutral stub.
                  bgcolor: d.value > 0 ? (d.highlight ? 'primary.dark' : 'primary.main') : 'grey.300',
                  borderRadius: '4px 4px 0 0',
                }}
              />
            </Box>
            <Typography variant="caption" color={d.highlight ? 'text.primary' : 'text.secondary'} noWrap
              sx={{ maxWidth: '100%', fontSize: { xs: '0.65rem', sm: '0.75rem' } }}>
              {d.label}
            </Typography>
          </Box>
        </Tooltip>
      ))}
    </Box>
  )
}
