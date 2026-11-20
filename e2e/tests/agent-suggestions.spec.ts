import { expect, test, type Page } from '@playwright/test'

import { EMPLOYEE, OWNER, PASSWORD, signIn, watch } from './helpers'

// Work › Agent suggestions (Phase 6 Step 7) on the demo stack, right after a demo reset (the reset runs
// the Deadline guard for the fictional companies, with standard wording only). This test CHANGES the
// demo data: it extends Tailspin's PO. Run it with run-agent-suggestions.sh, which resets the demo
// before and after. On data that is not freshly reset it refuses to start.

const AGENT = 'deadline-guard'

interface Po { id: number, party_name: string, end_date: string, cap_minutes: number | null, cap_cents: number | null, net_terms_days: number | null }
interface Flag { id: number, target_kind: string, target_id: number, status: string, client_name: string, standard_wording: string }

async function token(page: Page): Promise<string> {
  return page.evaluate(() => Object.values(sessionStorage).find((v) => v.startsWith('ey')) ?? '')
}

async function get<T>(page: Page, path: string): Promise<T> {
  const r = await page.request.get(path, { headers: { Authorization: `Bearer ${await token(page)}` } })
  expect(r.status(), `${path}`).toBe(200)
  return (await r.json()) as T
}

const plusDays = (iso: string, days: number) => {
  const d = new Date(`${iso}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

test('the Tailspin PO flag: grouped by client, standard wording, and a refused accept after the PO is extended', async ({ page }) => {
  const found = watch(page)
  await signIn(page, OWNER, PASSWORD)

  // Found by record: Tailspin's PO, then the Deadline guard's flag about that PO. Never by position or count.
  const po = (await get<Po[]>(page, '/api/admin/purchase-orders')).find((p) => p.party_name === 'Tailspin Air')
  expect(po, "Tailspin's PO in the demo seed").toBeTruthy()
  const flags = await get<Flag[]>(page, `/api/admin/agent-proposals?agent=${AGENT}`)
  const flag = flags.find((f) => f.target_kind === 'po' && f.target_id === po!.id)
  if (!flag || flag.status !== 'proposed') {
    throw new Error('The Tailspin PO flag is not open: the demo data was changed. Reset the demo first '
      + '(e2e/run-agent-suggestions.sh resets it before and after this test).')
  }
  expect(flag.client_name).toBe('Tailspin Air')
  expect(flag.standard_wording).toBe('demo_standard_wording')

  await page.goto('/admin/agent-suggestions')
  await page.waitForLoadState('networkidle')
  // Grouped by client (the default view): the flag sits in Tailspin's group, and other clients have their own.
  const tailspin = page.getByRole('region', { name: 'Tailspin Air' })
  const card = tailspin.getByTestId(`suggestion-${flag.id}`)
  await expect(card).toBeVisible()
  await expect(card).toContainText('PO ending')
  await expect(card).toContainText('Raised on')
  await expect(card.getByText('Standard wording')).toBeVisible()
  const groups = (await page.locator('section[aria-label]').evaluateAll((els) => els.map((e) => e.getAttribute('aria-label'))))
    .filter((g) => g !== 'Recently decided')
  expect(groups).toContain('Tailspin Air')
  expect(groups.length, `client groups: ${groups.join(', ')}`).toBeGreaterThan(1)
  expect(groups, 'groups in client order').toEqual([...groups].sort((a, b) => (a ?? '').localeCompare(b ?? '')))

  // The PO is extended (an amendment, as an admin would): its end is no longer close.
  const r = await page.request.post(`/api/admin/purchase-orders/${po!.id}/amendments`, {
    headers: { Authorization: `Bearer ${await token(page)}` },
    data: { end_date: plusDays(po!.end_date, 30), cap_minutes: po!.cap_minutes, cap_cents: po!.cap_cents,
      net_terms_days: po!.net_terms_days, reason: 'e2e: the client extended the PO' },
  })
  expect(r.status(), await r.text()).toBe(201)

  // Accepting it now is refused, in plain words, and the flag is closed.
  await card.getByRole('button', { name: 'Accept' }).click()
  const decided = page.getByRole('region', { name: 'Recently decided' }).getByTestId(`suggestion-${flag.id}`)
  await expect(decided).toContainText('No longer true: the PO end moved later')
  await expect(decided).toContainText('Closed')
  await expect(page.locator('body')).not.toContainText('409')
  const after = (await get<Flag[]>(page, `/api/admin/agent-proposals?agent=${AGENT}`)).find((f) => f.id === flag.id)
  expect(after?.status).toBe('closed')

  expect(found.csp, 'no Content Security Policy refusals').toEqual([])
  expect(found.crashes, 'no uncaught page errors').toEqual([])
})

test('an employee can not open Agent suggestions or call its API', async ({ page }) => {
  await signIn(page, EMPLOYEE, PASSWORD)
  await page.goto('/admin/agent-suggestions')
  await expect(page).toHaveURL(/\/home$/)  // sent back to their own home
  const r = await page.request.get(`/api/admin/agent-proposals?agent=${AGENT}`,
    { headers: { Authorization: `Bearer ${await token(page)}` } })
  expect(r.status()).toBe(403)
})
