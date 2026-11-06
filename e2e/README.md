# Browser tests (Playwright)

Run against the docker compose stack (see the main README). Nothing is installed on your machine:
the tests run in the official Playwright image, sharing the app container's network, so the browser
opens `http://localhost:8000` exactly as on the server.

```powershell
docker compose --env-file deploy/compose.env up -d --build
docker compose --env-file deploy/compose.env run --rm -e APP_ENV=development -v hourwisely_appdata:/app/backend/data migrate python -m scripts.seed
docker run --rm --network container:hourwisely-app-1 -v "${PWD}/e2e:/e2e" -w /e2e mcr.microsoft.com/playwright:v1.58.2-noble sh -c "npm ci && npx playwright test"
```
They sign in as the seed's owner (fictional data only). `E2E_EMAIL` / `E2E_PASSWORD` / `E2E_BASE_URL`
override the defaults.
