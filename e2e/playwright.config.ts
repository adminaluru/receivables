import { defineConfig, devices } from '@playwright/test'

// Runs inside mcr.microsoft.com/playwright (same version as @playwright/test), sharing the app
// container's network, so http://localhost:8000 is the app exactly as a browser on the server sees it.
export default defineConfig({
  testDir: './tests',
  timeout: 60_000,
  retries: 0,
  reporter: [['list']],
  use: { baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:8000', trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
