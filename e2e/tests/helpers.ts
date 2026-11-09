import { expect, type Page } from '@playwright/test'

// The seed's owner (scripts/seed.py). Only on fictional seed data. In APP_ENV=demo the password is
// the stack's DEMO_PASSWORD, which is never written in the code: pass it as E2E_PASSWORD.
export const OWNER = process.env.E2E_EMAIL ?? 'olivia.hart@northwind.example'
// The one employee the demo lets sign in (app/services/demo_rules.py DEMO_EMPLOYEE_EMAIL).
export const EMPLOYEE = process.env.E2E_EMPLOYEE_EMAIL ?? 'priya.sharma@northwind.example'
export const PASSWORD = process.env.E2E_PASSWORD ?? ''
if (!PASSWORD) throw new Error('Set E2E_PASSWORD to the demo password (DEMO_PASSWORD in deploy/compose.env).')

/** Content Security Policy refusals and uncaught page errors, collected while the test runs. */
export function watch(page: Page): { csp: string[]; crashes: string[] } {
  const found = { csp: [] as string[], crashes: [] as string[] }
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) found.csp.push(m.text()) })
  page.on('pageerror', (e) => found.crashes.push(String(e)))
  return found
}

export async function signIn(page: Page, email: string, password: string) {
  await page.goto('/signin')
  await page.getByLabel('Work email').fill(email)
  await page.locator('input[type="password"]').fill(password)  // its label reads "Password *" (required)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/home$/)
}
