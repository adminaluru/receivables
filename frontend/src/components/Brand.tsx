// The product logo. One place, so the app's sign-in, landing page and "Powered by" agree. The files
// are the official ones from brand/ (copied to public/brand/): the full logo on light or dark
// backgrounds, and the clock mark alone where space is tight. In text, the name is APP_NAME.
import { Box } from '@mui/material'
import { APP_NAME } from '../brand'

/** The clock mark alone, square. */
export function BrandMark({ size = 32 }: { size?: number }) {
  return <Box component="img" src="/brand/hourwisely-mark.svg" alt="" sx={{ width: size, height: size, flexShrink: 0 }} />
}

/** The full logo (clock and wordmark). `size` is roughly the wordmark's height, as before;
 *  `inverse` = on a dark background. */
export function Brand({ size = 32, inverse = false }: { size?: number; inverse?: boolean }) {
  return (
    <Box component="img" src={inverse ? '/brand/hourwisely-logo-on-dark.svg' : '/brand/hourwisely-logo.svg'}
      alt={APP_NAME} sx={{ height: size * 1.25, width: 'auto', display: 'block', flexShrink: 0 }} />
  )
}
