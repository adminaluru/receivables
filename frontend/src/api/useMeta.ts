// Whether this installation is the public demo. Asked once per page load and shared by every caller
// (the banner, the sign-in page, the landing forms). If the question fails, the app behaves as
// "not the demo": the banner is only a notice, and the demo's rules are enforced by the server.
import type { MetaOut } from './types'
import { api } from './client'
import { useLoad } from './useLoad'

let asked: Promise<MetaOut> | null = null

export function loadMeta(): Promise<MetaOut> {
  asked ??= api.meta().catch(() => ({ demo: false }))
  return asked
}

/** null while the answer is on its way. */
export function useMeta(): MetaOut | null {
  return useLoad(loadMeta, []).data
}
