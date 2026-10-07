// The Receivables logo mark and name. One place, so the app bar, sign-in and favicon agree.
import { Box, Stack, Typography } from '@mui/material'

export const APP_NAME = 'Receivables'

/** Rounded square with a stylised receipt edge. */
export function BrandMark({ size = 32 }: { size?: number }) {
  return (
    <Box component="svg" viewBox="0 0 32 32" sx={{ width: size, height: size, flexShrink: 0 }} aria-hidden>
      <defs>
        <linearGradient id="brand-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#3d6ae6" />
          <stop offset="1" stopColor="#1f3f9e" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#brand-g)" />
      <path d="M10 7.5h12v17l-2-1.4-2 1.4-2-1.4-2 1.4-2-1.4-2 1.4z" fill="#fff" />
      <path d="M13 12.5h6M13 16h6M13 19.5h3.5" stroke="#2f5bd3" strokeWidth="1.6" strokeLinecap="round" />
    </Box>
  )
}

export function Brand({ size = 32, inverse = false }: { size?: number; inverse?: boolean }) {
  return (
    <Stack direction="row" spacing={1.25} sx={{ alignItems: 'center' }}>
      <BrandMark size={size} />
      <Typography sx={{ fontWeight: 750, fontSize: size * 0.6, letterSpacing: '-0.02em', color: inverse ? '#fff' : 'text.primary' }}>
        {APP_NAME}
      </Typography>
    </Stack>
  )
}
