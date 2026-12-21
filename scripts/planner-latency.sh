#!/usr/bin/env bash
# Times the Planner's reading of a task against the real model gateway, from inside the running
# agent-runtime container, so each call takes the runtime's own network path and certificates.
# The calls are made as the runtime makes them, with its prompt, schema, client and retry.
#
# Needs AGENT_MODEL_BASE_URL (the gateway's address, as Settings, AI model has it) and
# AGENT_MODEL_API_KEY (your own key) in this shell. Both are passed by name, so the key never
# shows on a command line or in the output. AGENT_MODEL_PRIVATE_HOSTS goes along when it is set.
#
#   scripts/planner-latency.sh --count 20 > planner-latency.csv
#   scripts/planner-latency.sh --count 10 --shape tiny > gateway-only.csv
#
# The CSV goes to stdout and a summary to stderr. Other arguments go to
# agent-runtime/scripts/planner_latency.py, whose --help lists them. RUNTIME_CONTAINER names the
# container when more than one agent-runtime runs. Without a running stack, run the module with
# uv from agent-runtime instead: uv run python scripts/planner_latency.py --count 20
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

: "${AGENT_MODEL_BASE_URL:?Set AGENT_MODEL_BASE_URL to the gateway address, such as https://gateway.example/v1}"
: "${AGENT_MODEL_API_KEY:?Set AGENT_MODEL_API_KEY to your own gateway key}"

container="${RUNTIME_CONTAINER:-$(docker ps --filter label=com.docker.compose.service=agent-runtime --format '{{.Names}}' | head -n 1)}"
if [ -z "$container" ]; then
  echo "No agent-runtime container is running. Start the stack with scripts/up.sh, or run the" >&2
  echo "module with uv from agent-runtime." >&2
  exit 2
fi

if ! MSYS_NO_PATHCONV=1 docker exec "$container" python -c "import agent_runtime.call_failures" 2>/dev/null; then
  echo "$container runs an image from before this script. Rebuild it with scripts/up.sh first." >&2
  exit 2
fi

env_args=(--env AGENT_MODEL_BASE_URL --env AGENT_MODEL_API_KEY)
if [ -n "${AGENT_MODEL_PRIVATE_HOSTS:-}" ]; then
  env_args+=(--env AGENT_MODEL_PRIVATE_HOSTS)
fi

# Git Bash on Windows rewrites Linux paths before docker sees them. MSYS_NO_PATHCONV stops that,
# and does nothing elsewhere.
MSYS_NO_PATHCONV=1 docker exec -i "${env_args[@]}" "$container" \
  python - "$@" < "$root/agent-runtime/scripts/planner_latency.py"
