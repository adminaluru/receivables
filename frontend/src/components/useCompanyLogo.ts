// The signed-in company's logo for the app bar and the Company page (kept apart from CompanyBrand.tsx
// so that file exports only components).
import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { CompanyBrief } from '../api/types'

/** An object URL for the company's logo, or null. Fetched with the sign-in token (like receipt
 *  images); fetched again whenever `company` changes (e.g. after the owner uploads a new one). */
export function useCompanyLogo(company: CompanyBrief | null): string | null {
  const [url, setUrl] = useState<string | null>(null)
  const hasLogo = Boolean(company?.has_logo)
  useEffect(() => {
    if (!hasLogo) return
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
  }, [company, hasLogo])
  return hasLogo ? url : null
}
