#!/usr/bin/env bash
# Fails when n8n-mcp's database and our pinned n8n disagree (ADR 0060): its stamp names other
# package versions than the pin in infra/public-images.json runs, or its blocks and their
# typeVersions differ from contracts/n8n/catalogue.json. scripts/n8n_mcp_match.py has the rules.
#   scripts/check-n8n-mcp-matches.sh           builds deploy/n8n-mcp/Dockerfile and checks it
#   scripts/check-n8n-mcp-matches.sh <image>   checks an image already built, as wab/n8n-mcp:dev
# Needs Docker, jq and python3. Nothing it starts has a network.
set -euo pipefail
cd "$(dirname "$0")/.."

image=${1:-}
built=
if [ -z "$image" ]; then
  image=wab/n8n-mcp:check
  docker build --quiet --file deploy/n8n-mcp/Dockerfile --tag "$image" . >/dev/null
  built=$image
fi
pin=$(jq -r '.n8n | "\(.repository):\(.tag)@\(.digest)"' infra/public-images.json)
work=$(mktemp -d)
trap 'rm -rf "$work"; if [ -n "$built" ]; then docker image rm "$built" >/dev/null 2>&1 || true; fi' EXIT

docker run --rm --network none --entrypoint node "$pin" -e '
const at = (dir) => require(`/usr/local/lib/node_modules/n8n/${dir}package.json`).version;
console.log(JSON.stringify({
  n8n: at(""),
  "n8n-nodes-base": at("node_modules/n8n-nodes-base/"),
  "@n8n/n8n-nodes-langchain": at("node_modules/@n8n/n8n-nodes-langchain/"),
}));' >"$work/packages.json"

if ! docker run --rm --network none --entrypoint cat "$image" /app/n8n-match.json >"$work/stamp.json" 2>/dev/null; then
  echo null >"$work/stamp.json"
fi
for db in seed:/app/.db-seed/nodes.db data:/app/data/nodes.db; do
  docker run --rm --network none --entrypoint node \
    --volume "$PWD/deploy/n8n-mcp/n8n-match.cjs:/opt/wab-check/n8n-match.cjs:ro" \
    "$image" /opt/wab-check/n8n-match.cjs list "${db#*:}" >"$work/${db%%:*}.json"
done

python3 -I -B scripts/n8n_mcp_match.py contracts/n8n/catalogue.json "$work/packages.json" \
  "$work/stamp.json" "$work/seed.json" "$work/data.json"
