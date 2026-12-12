#!/usr/bin/env bash
# Starts the spike's stacks. The Docker VM has too little memory for both n8n's beside the stacks
# already running there, so it runs in two phases:
#   up.sh platform   dgs2, the platform stack built from this checkout under the tag dgs2, with
#                    compose.harness.yaml laid over it. The Portal, Cosmos and Langfuse are left out.
#   up.sh sandbox    dgs2-sim, the simulation n8n and its gateway, from the sim images the last
#                    build left (SIM_BUILD=0, so the sim tag never moves), with dgs2's platform-api
#                    linked to its gateway as scripts/e2e.sh does with E2E_SIMULATION=on.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"
deploy/make-env.sh >/dev/null
case "${1:-platform}" in
  platform)
    "${platform[@]}" up --build --wait --wait-timeout 420 \
      platform-api n8n-runners harness-logger mock-confluence
    "${platform[@]}" --profile e2e build e2e
    ;;
  sandbox)
    # The simulation n8n is killed for memory if it runs beside the platform's agent runtime and
    # mocks, so they stop here, and check.sh's isolation step starts the agent runtime again.
    "${platform[@]}" stop mock-model mock-confluence mock-github mock-slack harness-logger \
      agent-runtime n8n-runners
    "${sim[@]}" up
    "${linked[@]}" up --detach --wait --no-deps --no-build platform-api
    ;;
  *) echo "usage: up.sh [platform|sandbox]" >&2; exit 2 ;;
esac
echo "up: ${1:-platform}"
