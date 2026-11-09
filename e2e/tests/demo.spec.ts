import path from 'node:path'

import { devices, expect, test, type Page } from '@playwright/test'

import { EMPLOYEE, OWNER, PASSWORD, signIn, watch } from './helpers'

// The demo script (docs/demo-script.md), step by step, on the compose stack in APP_ENV=demo with the
// seed's data. If a step's page or number changes, update the script and this test together.

async function open(page: Page, path: string) {
  await page.goto(path)
  await page.waitForLoadState('networkidle')
  await expect(page, `${path} stays signed in`).not.toHaveURL(/\/signin/)
}

test('the demo sign-in page: banner, who may sign in, no "Forgot password?"', async ({ page }) => {
  await page.goto('/signin')
  await expect(page.getByRole('note', { name: 'Demo notice' })).toContainText('made up')
  await expect(page.getByRole('note', { name: 'Demo notice' })).toContainText('3:00 AM Central time')
  await expect(page.getByText("sign in with the owner's or the employee's account")).toBeVisible()
  await expect(page.getByText('Forgot password?')).toHaveCount(0)
})

test('only the owner and the demo employee sign in', async ({ request }) => {
  const r = await request.post('/api/auth/login', { data: { email: 'marcus.reed@northwind.example', password: PASSWORD } })
  expect(r.status()).toBe(403)  // Northwind's admin
  expect((await r.json()).detail).toContain('company owner')
  const priya = await request.post('/api/auth/login', { data: { email: EMPLOYEE, password: PASSWORD } })
  expect(priya.status()).toBe(200)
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

// A phone: its screen, touch and user agent (the browser stays Chromium, as in the other tests).
const { defaultBrowserType: _browser, ...PHONE } = devices['Pixel 7']

test.describe('the employee on a phone (demo script step 7)', () => {
  test.use(PHONE)

  test('"Take photo" opens the back camera and uploads the photo', async ({ page }) => {
    const found = watch(page)
    await signIn(page, EMPLOYEE, PASSWORD)
    await page.goto('/upload')
    await expect(page.getByRole('button', { name: 'Take photo' })).toBeVisible()
    const camera = page.getByTestId('camera-input')
    await expect(camera).toHaveAttribute('capture', 'environment')  // the back camera, straight away
    await expect(camera).toHaveAttribute('accept', 'image/*')
    expect(await camera.evaluate((input: HTMLInputElement) => input.multiple)).toBe(false)  // one photo per tap

    await camera.setInputFiles(path.join(__dirname, 'fixtures', 'sample-receipt.jpg'))  // what the camera sends
    const row = page.getByRole('listitem').filter({ hasText: 'Photo taken at' })
    await expect(row).toBeVisible()
    await expect(row).not.toContainText('Uploading', { timeout: 15_000 })  // the server took it
    await expect(row).not.toContainText(/failed to|could not|too large|not supported/i)
    expect(found.csp).toEqual([])
    expect(found.crashes).toEqual([])
  })
})

test('on a desktop the upload page has no "Take photo" button', async ({ page }) => {
  await signIn(page, EMPLOYEE, PASSWORD)
  await page.goto('/upload')
  await expect(page.getByRole('button', { name: 'Choose files' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Take photo' })).toHaveCount(0)
})
