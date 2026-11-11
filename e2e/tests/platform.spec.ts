import { expect, test } from '@playwright/test'

// P7-06a: the demo (APP_ENV=demo) never has a platform sign-in, on any address. The platform's own
// sign-in, sessions and pages are tested in backend/tests/test_platform_signin.py (they need a
// non-demo app with PLATFORM_HOST and PLATFORM_TOTP_KEY set).
//
// The platform address is given as the Host header (admin.localhost): the server tells the two
// addresses apart by it, and Node can't look up *.localhost names the way browsers do.

const base = new URL(process.env.E2E_BASE_URL ?? 'http://localhost:8000')

for (const host of [base.host, `admin.localhost:${base.port || '80'}`]) {
  test(`the demo has no platform sign-in (${host})`, async ({ request }) => {
    const headers = { Host: host, Origin: `${base.protocol}//${host}` }
    const signIn = await request.post('/api/platform/sign-in', {
      headers,
      data: { email: 'someone@example.com', password: 'x', code: '123456' },
    })
    expect(signIn.status()).toBe(404)
    expect((await request.get('/api/platform/me', { headers })).status()).toBe(404)
    expect((await request.get('/api/platform/companies', { headers })).status()).toBe(404)
  })
}
