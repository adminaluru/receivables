// "The line": six stations from the punch to the payment, for one example month. Laid out across
// the page on wide screens; on phones it scrolls sideways (and can be scrolled with the keyboard).
import { Box, Typography } from '@mui/material'
import { STATIONS } from './content'

export function RouteLine() {
  const last = STATIONS.length - 1
  return (
    <Box role="region" aria-label="An example month on the line, from punched in to paid. Scrolls sideways on small screens."
      tabIndex={0}
      // scrollPaddingLeft: snapped stations stop at the page gutter, not the screen edge.
      sx={{ overflowX: 'auto', scrollSnapType: 'x mandatory', pb: 2, mx: { xs: -2, sm: 0 }, px: { xs: 2, sm: 0 },
        scrollPaddingLeft: { xs: 16, sm: 0 },
        borderRadius: 3, '&:focus-visible': { outlineOffset: 4 } }}>
      <Box component="ol" sx={{ listStyle: 'none', m: 0, p: 0, position: 'relative', display: 'grid',
        // Wide screens: the stations share the width. Phones and tablets: each keeps a readable
        // width and the line scrolls sideways.
        gridTemplateColumns: {
          xs: `repeat(${STATIONS.length}, minmax(220px, 1fr))`,
          md: `repeat(${STATIONS.length}, minmax(0, 1fr))`,
        },
        columnGap: 2 }}>
        {/* The track the stations sit on. */}
        <Box aria-hidden sx={{ position: 'absolute', top: 15, left: 16, right: 16, height: 3, borderRadius: 2,
          background: (t) => `linear-gradient(90deg, ${t.palette.brand.teal}, ${t.palette.brand.tealDark})` }} />
        {STATIONS.map((s, i) => (
          <Box component="li" key={s.name} sx={{ position: 'relative', scrollSnapAlign: 'start', pr: 1 }}>
            <Box aria-hidden sx={{ width: 34, height: 34, borderRadius: '50%', display: 'grid', placeItems: 'center',
              bgcolor: i === last ? 'brand.tealDark' : 'common.white', border: 3, borderColor: 'brand.teal', position: 'relative' }}>
              <Typography variant="mono" sx={{ fontSize: '0.75rem', color: i === last ? 'common.white' : 'brand.tealDark' }}>
                {i + 1}
              </Typography>
            </Box>
            <Typography variant="mono" sx={{ display: 'block', mt: 2, fontSize: '0.8rem', color: 'text.secondary' }}>
              {s.when}
            </Typography>
            <Typography component="h3" sx={{ fontWeight: 800, fontSize: '1.1rem', mt: 0.5 }}>{s.name}</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>{s.line}</Typography>
          </Box>
        ))}
      </Box>
    </Box>
  )
}
