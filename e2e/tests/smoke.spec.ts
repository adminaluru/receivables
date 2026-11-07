import { expect, test, type Page } from '@playwright/test'

// The seed's owner (scripts/seed.py). Only on fictional seed data.
const EMAIL = process.env.E2E_EMAIL ?? 'olivia.hart@northwind.example'
const PASSWORD = process.env.E2E_PASSWORD ?? 'Hourwisely-demo-2026'

/** Content Security Policy refusals and uncaught page errors, collected while the test runs. */
function watch(page: Page): { csp: string[]; crashes: string[] } {
  const found = { csp: [] as string[], crashes: [] as string[] }
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) found.csp.push(m.text()) })
  page.on('pageerror', (e) => found.crashes.push(String(e)))
  return found
}

test('signs in over plain http on localhost with production settings', async ({ page }) => {
  const found = watch(page)
  const signin = await page.goto('/signin')
  const headers = signin!.headers()
  expect(headers['content-security-policy']).toContain("default-src 'self'")
  expect(headers['strict-transport-security']).toBe('max-age=31536000')

  await page.getByLabel('Work email').fill(EMAIL)
  await page.locator('input[type="password"]').fill(PASSWORD)  // its label reads "Password *" (required)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/home$/)
  // The browser ignored HSTS on plain http: still http://localhost, and the session token is stored.
  expect(page.url()).toMatch(/^http:\/\/localhost:8000\//)
  expect(await page.evaluate(() => sessionStorage.length)).toBeGreaterThan(0)

  for (const path of ['/receipts', '/timesheets', '/admin', '/admin/approvals', '/admin/clients',
                      '/admin/invoices', '/admin/payments', '/admin/company']) {
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    await expect(page, `${path} stays signed in`).not.toHaveURL(/\/signin/)
  }
  expect(found.csp, 'no Content Security Policy refusals').toEqual([])
  expect(found.crashes, 'no uncaught page errors').toEqual([])
})

test('the public pages load their fonts without CSP refusals', async ({ page }) => {
  const found = watch(page)
  for (const path of ['/', '/kalven']) {
    await page.goto(path)
    await page.waitForLoadState('networkidle')
  }
  expect(await page.evaluate(() => document.fonts.status)).toBe('loaded')
  expect(found.csp).toEqual([])
  expect(found.crashes).toEqual([])
})

test('the API docs are not served', async ({ request }) => {
  for (const path of ['/docs', '/redoc', '/openapi.json']) {
    expect((await request.get(path)).status(), path).toBe(404)
  }
})
