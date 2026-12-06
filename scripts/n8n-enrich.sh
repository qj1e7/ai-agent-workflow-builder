#!/usr/bin/env bash
# Writes contracts/n8n/examples.json, the real node configurations the workflow drafter reads as
# examples (ADR 0057), from the data bundled in the n8n-mcp package pinned in
# infra/third-party.json. Our catalogue holds the door: a type the pinned n8n image doesn't serve
# is never written, credentials and key-shaped parameters are dropped, and the source and its MIT
# license are stamped in the file (platform_api.n8n_enrich).
#   scripts/n8n-enrich.sh          writes the file
#   scripts/n8n-enrich.sh --check  fails when the committed file differs
# Needs jq, npm and uv. The download is one npm pack of the pinned package.
set -euo pipefail
cd "$(dirname "$0")/.."

mode=write
if [ "${1:-}" = "--check" ]; then
  mode=check
  shift
fi
[ $# -eq 0 ] || { echo "usage: scripts/n8n-enrich.sh [--check]" >&2; exit 2; }

file=contracts/n8n/examples.json
source=$(jq -r '"\(.package)@\(.version)"' infra/third-party.json)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

( cd "$work" && npm pack --silent "$source" >name.txt && tar -xzf "$(cat name.txt)" package/data/nodes.db )

status=0
(cd platform-api && uv run --locked --quiet python -m platform_api.n8n_enrich \
  "../contracts/n8n/catalogue.json" "$work/package/data/nodes.db" "$source") >"$work/examples.json" || status=1
if [ ! -s "$work/examples.json" ]; then
  exit 1
fi
blocks=$(jq '.blocks | length' "$work/examples.json")
size=$(wc -c <"$work/examples.json" | tr -d ' ')

if [ "$mode" = write ]; then
  cp "$work/examples.json" "$file"
  echo "Wrote $file: $blocks types in $size bytes, from $source."
elif cmp -s "$work/examples.json" "$file"; then
  echo "$file holds the $blocks types $source gives our catalogue."
else
  # One type a line, so the lines that differ name the types.
  diff "$file" "$work/examples.json" | grep -E '^[<>]' | cut -c1-100 | head -n 20 >&2 || true
  echo "$file is not what $source gives. Run scripts/n8n-enrich.sh and commit the file." >&2
  status=1
fi
exit "$status"
