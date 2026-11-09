import { expect, test, type Page } from '@playwright/test'

import { OWNER, PASSWORD, signIn, watch } from './helpers'

// The demo script (docs/demo-script.md), step by step, on the compose stack in APP_ENV=demo with the
// seed's data. If a step's page or number changes, update the script and this test together.

async function open(page: Page, path: string) {
  await page.goto(path)
  await page.waitForLoadState('networkidle')
  await expect(page, `${path} stays signed in`).not.toHaveURL(/\/signin/)
}

test('the demo sign-in page: banner, owner hint, no "Forgot password?"', async ({ page }) => {
  await page.goto('/signin')
  await expect(page.getByRole('note', { name: 'Demo notice' })).toContainText('made up')
  await expect(page.getByRole('note', { name: 'Demo notice' })).toContainText('3:00 AM Central time')
  await expect(page.getByText("sign in with the company owner's account")).toBeVisible()
  await expect(page.getByText('Forgot password?')).toHaveCount(0)
})

test('only the owner signs in', async ({ request }) => {
  const r = await request.post('/api/auth/login', { data: { email: 'marcus.reed@northwind.example', password: PASSWORD } })
  expect(r.status()).toBe(403)
  expect((await r.json()).detail).toContain('company owner')
})

test('the demo script: hours in, invoice out, money back', async ({ page }) => {
  const found = watch(page)
  await signIn(page, OWNER, PASSWORD)
  await expect(page.getByRole('note', { name: 'Demo notice' })).toBeVisible()

  // 2. Hours in
  await open(page, '/admin/approvals')
  await expect(page.locator('body')).toContainText(/timesheets? waiting for you/)

  // 3. The client's rules
  await open(page, '/admin/policies')
  await expect(page.locator('body')).toContainText('Contoso Health')
  await expect(page.locator('body')).toContainText('Fabrikam Logistics')

  // 4. Assignments and POs: Fabrikam's 160 h PO
  await open(page, '/admin/clients')
  await expect(page.locator('body')).toContainText('Fabrikam Logistics')

  // 5. The invoice: 160 h = $8,000.00, then the $100.00 supplementary
  await open(page, '/admin/invoices')
  await expect(page.locator('body')).toContainText('$8,000.00')
  await expect(page.locator('body')).toContainText('$100.00')
  await open(page, '/admin/deadlines')

  // 6. The money back: $5,000.00 of Fabrikam's $8,000.00
  await open(page, '/admin/payments')
  await expect(page.locator('body')).toContainText('$5,000.00')

  expect(found.csp, 'no Content Security Policy refusals').toEqual([])
  expect(found.crashes, 'no uncaught page errors').toEqual([])
})

test('the shared account keeps its password', async ({ page }) => {
  await signIn(page, OWNER, PASSWORD)
  const token = await page.evaluate(() => Object.values(sessionStorage).find((v) => v.startsWith('ey')) ?? '')
  const r = await page.request.post('/api/auth/change-password', {
    headers: { Authorization: `Bearer ${token}` },
    data: { current_password: PASSWORD, new_password: 'taken-over-1234' },
  })
  expect(r.status()).toBe(403)
})

test('the website forms are off', async ({ page }) => {
  await page.goto('/')
  await page.waitForLoadState('networkidle')
  await expect(page.getByText("The website's forms are off in the demo").first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Book a demo' })).toHaveCount(0)
})
