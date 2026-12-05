#!/bin/sh
# The Agent suggestions browser test, which changes the demo data (it extends Tailspin's PO), wrapped in
# two demo resets: reset -> the Playwright spec -> reset. The second reset runs even when the test
# fails, so the demo is always put back. Run from the repository root, with the compose stack up:
#
#     E2E_PASSWORD='<DEMO_PASSWORD from deploy/compose.env>' sh e2e/run-agent-suggestions.sh
#
# Works in Git Bash on Windows (paths are passed to Docker as Windows paths) and in a Linux shell.
set -u
: "${E2E_PASSWORD:?Set E2E_PASSWORD to the DEMO_PASSWORD in deploy/compose.env}"
export E2E_PASSWORD

ROOT=$(pwd -W 2>/dev/null || pwd)  # Git Bash: Y:/...; elsewhere: /home/...
export MSYS_NO_PATHCONV=1           # Git Bash: leave /e2e and the image's paths alone
COMPOSE="docker compose --env-file deploy/compose.env"

reset() {
  $COMPOSE exec -T demo-reset python -m scripts.demo_reset
}

echo "1/3 Demo reset (fresh data, and the Deadline guard's flags)"
if ! reset; then
  echo "The demo reset failed: the test was not run." >&2
  exit 1
fi

echo "2/3 The Agent suggestions test"
docker run --rm --network container:hourwisely-app-1 -e E2E_PASSWORD -e E2E_CHANGES_DATA=1 -v "$ROOT/e2e:/e2e" -w /e2e \
  mcr.microsoft.com/playwright:v1.58.2-noble sh -c "npm ci && npx playwright test tests/agent-suggestions.spec.ts"
status=$?

echo "3/3 Demo reset (puts the demo data back)"
if ! reset; then
  echo "The demo reset after the test failed: run 'docker compose --env-file deploy/compose.env exec demo-reset python -m scripts.demo_reset' again." >&2
  exit 1
fi
exit $status
