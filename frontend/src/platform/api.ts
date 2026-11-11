// The platform page's own HTTP client (P7-06a). It never shares anything with the company app's
// client: no bearer token, no sessionStorage. The session is the hw_platform cookie, which no page
// script can read (HttpOnly); the browser sends it to this address only.

export interface PlatformAdmin {
  email: string
  full_name: string
  idle_minutes: number
}

export interface CompanyRow {
  id: number
  name: string
  slug: string
  status: string
  created_at: string | null
  owner_name: string
  owner_email: string
  owners: number
  admins: number
  employees: number
  ai_limit_cents: number | null
  ai_limit_is_default: boolean
  ai_spent_cents: number
  agents_stopped: boolean
  agents_stopped_count: number
}

export interface Health {
  companies_active: number
  companies_suspended: number
  runs_24h: number
  runs_failed_24h: number
  jobs_waiting: number
  emails_waiting: number
  emails_given_up_7d: number
  agents_off: boolean
  runner_paused: boolean
}

export interface Added {
  id: number
  slug: string
  owner_email: string
  email_queued: boolean
  temporary_password_expires_at: string
}

export class PlatformError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

let onSignedOut: () => void = () => {}
/** Called when the server says the session has ended (idle, signed out elsewhere, deactivated). */
export function whenSignedOut(handler: () => void) {
  onSignedOut = handler
}

/** `background`: an automatic refresh, which must not keep the session alive (X-Hw-Background). */
async function call<T>(method: string, path: string, body?: unknown, background = false): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (background) headers['X-Hw-Background'] = '1'
  const res = await fetch(`/api/platform${path}`, {
    method,
    headers,
    credentials: 'same-origin',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    if (res.status === 401 && path !== '/sign-in') onSignedOut()
    const detail = typeof data.detail === 'string' ? data.detail : 'Something went wrong. Try again.'
    throw new PlatformError(res.status, detail)
  }
  return data as T
}

export const platformApi = {
  signIn: (email: string, password: string, code: string) =>
    call<PlatformAdmin>('POST', '/sign-in', { email, password, code }),
  signOut: () => call<void>('POST', '/sign-out'),
  me: () => call<PlatformAdmin>('GET', '/me'),
  companies: () => call<CompanyRow[]>('GET', '/companies'),
  addCompany: (body: { name: string; slug: string; owner_email: string; owner_name: string }) =>
    call<Added>('POST', '/companies', body),
  setAiLimit: (companyId: number, dollars: string) =>
    call<CompanyRow>('PUT', `/companies/${companyId}/ai-limit`, { dollars }),
  health: (background: boolean) => call<Health>('GET', '/health', undefined, background),
}
