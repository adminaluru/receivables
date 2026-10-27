// The signed-in company's look: its logo (or name) in the app bar with a small "Powered by Hourwisely"
// mark, and its primary colour applied to the signed-in app. The sign-in page and the Kalven site
// keep their own look.
import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Stack, ThemeProvider, Typography } from '@mui/material'
import type { Theme } from '@mui/material'
import { api } from '../api/client'
import type { CompanyBrief } from '../api/types'

const PRODUCT_NAME = 'Hourwisely'
const PRODUCT_MARK = '/brand/hourwisely-mark.svg'

/** An object URL for the company's logo, or null. Fetched with the sign-in token (like receipt
 *  images); fetched again whenever `company` changes (e.g. after the owner uploads a new one). */
export function useCompanyLogo(company: CompanyBrief | null): string | null {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!company?.has_logo) {
      setUrl(null)
      return
    }
    let objectUrl: string | null = null
    let cancelled = false
    api.companyLogo()
      .then((blob) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(blob)
        setUrl(objectUrl)
      })
      .catch(() => !cancelled && setUrl(null)) // no logo after all: the name is shown instead
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [company])
  return url
}

export function CompanyBrand({ company }: { company: CompanyBrief }) {
  const logo = useCompanyLogo(company)
  return (
    <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center', minWidth: 0 }}>
      {logo
        ? <Box component="img" src={logo} alt={company.display_name} sx={{ height: 32, maxWidth: 160, objectFit: 'contain' }} />
        : <Typography noWrap sx={{ fontWeight: 750, fontSize: '1.1rem', letterSpacing: '-0.01em', color: 'text.primary' }}>
            {company.display_name}
          </Typography>}
      <PoweredBy />
    </Stack>
  )
}

export function PoweredBy() {
  return (
    <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center', flexShrink: 0, display: { xs: 'none', sm: 'flex' } }}>
      <Typography variant="caption" color="text.secondary" sx={{ whiteSpace: 'nowrap' }}>Powered by</Typography>
      <Box component="img" src={PRODUCT_MARK} alt="" sx={{ width: 16, height: 16 }} />
      <Typography variant="caption" sx={{ fontWeight: 700, color: 'text.secondary' }}>{PRODUCT_NAME}</Typography>
    </Stack>
  )
}

/** The signed-in app in the company's primary colour (unchanged when it has none). */
export function CompanyTheme({ color, children }: { color: string; children: ReactNode }) {
  const theme = useMemo(() => (outer: Theme): Theme => (color
    ? { ...outer, palette: { ...outer.palette, primary: outer.palette.augmentColor({ color: { main: color }, name: 'primary' }) } }
    : outer), [color])
  return <ThemeProvider theme={theme}>{children}</ThemeProvider>
}
