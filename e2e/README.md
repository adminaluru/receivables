# Browser tests (Playwright)

Run against the docker compose stack (see the main README), which runs as the demo (`APP_ENV=demo`).
Nothing is installed on your machine: the tests run in the official Playwright image, sharing the app
container's network, so the browser opens `http://localhost:8000` exactly as on the server.

```powershell
docker compose --env-file deploy/compose.env up -d --build      # demo-reset seeds the demo within a minute
$env:E2E_PASSWORD = "<DEMO_PASSWORD from deploy/compose.env>"
docker run --rm --network container:hourwisely-app-1 -e E2E_PASSWORD -v "${PWD}/e2e:/e2e" -w /e2e mcr.microsoft.com/playwright:v1.58.2-noble sh -c "npm ci && npx playwright test"
```

- `tests/smoke.spec.ts`: signs in with the production security headers, no CSP refusals, API docs off.
- `tests/demo.spec.ts`: the demo script (`docs/demo-script.md`) step by step, plus the demo's rules
  (banner, owner-only sign-in, shared password, forms off).

They sign in as the seed's owner (fictional data only). `E2E_PASSWORD` is required (the demo's
password is never written in the code); `E2E_EMAIL` / `E2E_BASE_URL` override the defaults.
