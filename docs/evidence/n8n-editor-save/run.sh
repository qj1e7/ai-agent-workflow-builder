#!/usr/bin/env bash
# Saves every layout the platform writes as n8n's editor does, with n8n's own code, and writes
# what each save changed to editor_save.txt. Then runs each of our blocks in pack_cases.json
# through the same code and writes what n8n runs it with and what its editor saves to
# platform-api's tests/golden/pack_saves.json. Needs uv and the n8nio/n8n image. Rerun it
# when n8n, a layout or a block of our node pack changes, and keep PARAMETER_FILLS in
# platform-api's builder/versions.py in step.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
image="${N8N_IMAGE:-n8nio/n8n:2.42.6}"
n8n=(docker run --rm -i --network none --entrypoint node -e NODE_PATH=/usr/local/lib/node_modules/n8n/node_modules
  -v "$here/editor_save.js:/editor_save.js:ro" -v "$here/pack_saves.js:/pack_saves.js:ro"
  -v "$root/n8n-node-pack/src:/pack:ro" "$image")

(cd "$root/platform-api" && uv run python "$here/layouts.py") | "${n8n[@]}" /editor_save.js >"$here/editor_save.txt"
"${n8n[@]}" /pack_saves.js <"$here/pack_cases.json" >"$root/platform-api/tests/golden/pack_saves.json"
cat "$here/editor_save.txt"
