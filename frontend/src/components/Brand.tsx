// The product logo mark and name. One place, so the app bar, sign-in and landing page agree.
// The name itself comes from src/brand.ts.
import { Box, Stack, Typography } from '@mui/material'
import { APP_NAME } from '../brand'
import { color } from '../tokens'

/** Rounded ink square with a route: an open station (the punch) running to a filled one (paid). */
export function BrandMark({ size = 32 }: { size?: number }) {
  return (
    <Box component="svg" viewBox="0 0 32 32" sx={{ width: size, height: size, flexShrink: 0 }} aria-hidden>
      <rect width="32" height="32" rx="9" fill={color.ink} />
      <path d="M10 21.5C14 21.5 13.5 10.5 22 10.5" fill="none" stroke={color.accent} strokeWidth="2.2" strokeLinecap="round" />
      <circle cx="9.5" cy="21.5" r="3" fill={color.ink} stroke={color.accent} strokeWidth="2" />
      <circle cx="22.5" cy="10.5" r="3.4" fill={color.accent} />
    </Box>
  )
}

export function Brand({ size = 32, inverse = false }: { size?: number; inverse?: boolean }) {
  return (
    <Stack direction="row" spacing={1.25} sx={{ alignItems: 'center' }}>
      <BrandMark size={size} />
      <Typography sx={{ fontWeight: 800, fontSize: size * 0.6, letterSpacing: '-0.02em', color: inverse ? 'common.white' : 'text.primary' }}>
        {APP_NAME}
      </Typography>
    </Stack>
  )
}
