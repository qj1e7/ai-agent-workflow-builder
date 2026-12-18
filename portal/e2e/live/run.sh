#!/bin/sh
# Runs the live browser specs in the runner image (pinned Playwright, locked dependencies), inside the Portal container's network namespace.
# The page is then at http://localhost:8080, a secure context, and compose names such as mock-github still resolve.
# The same container also reaches the Portal as http://portal:8080, a plain HTTP origin, which 04-plain-http-origin uses.
# Needs only Docker. contracts/ sits where it does from e2e/ on disk, for the specs that read its fixtures.
# usage: run.sh <portal-container> [playwright arguments]
set -eu

if [ "$#" -lt 1 ]; then
  echo "usage: run.sh <portal-container> [playwright arguments]" >&2
  exit 2
fi
portal_container=$1
shift

portal_dir=$(cd "$(dirname "$0")/../.." && pwd)
contracts_dir=$(cd "$portal_dir/../contracts" && pwd)

runner=$("$portal_dir/e2e/runner-image.sh")

out="$portal_dir/e2e/out/live"
rm -rf "$out"
mkdir -p "$out"

# Git Bash on Windows rewrites Linux paths such as /work before docker sees them. MSYS_NO_PATHCONV stops that, and does nothing elsewhere.
MSYS_NO_PATHCONV=1 docker run --rm --network "container:$portal_container" --ipc=host \
  -e CI="${CI:-}" -e E2E_SIMULATION="${E2E_SIMULATION:-}" -e BASE_URL=http://localhost:8080 -e E2E_AUTH="${E2E_AUTH:-dev}" \
  -e MOCK_OIDC_URL="${MOCK_OIDC_URL:-http://mock-oidc:8080/default}" \
  -e MOCK_GITHUB_URL="${MOCK_GITHUB_URL:-http://mock-github:8200}" \
  -e PLAIN_HTTP_URL="${PLAIN_HTTP_URL:-http://portal:8080}" \
  -v "$portal_dir/e2e:/work/e2e:ro" -v "$out:/work/e2e/out/live" \
  -v "$contracts_dir:/contracts:ro" \
  -w /work "$runner" \
  npx playwright test -c e2e/live/playwright.config.ts "$@"
