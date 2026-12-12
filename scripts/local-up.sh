#!/usr/bin/env bash
# Runs this checkout locally with the sandbox n8n and its editor, as deploy/README.md describes
# ("Linking platform-api to the gateway" and "The sandbox n8n's editor"). It starts nothing until
# deploy/.env holds what the mode needs, and it fails when a smoke check misses.
#   scripts/local-up.sh              builds and starts the `wab` stack, restarts the sandbox with
#                                    SIM_LINK=wab and the editor's port, links platform-api, runs
#                                    scripts/simulation.sh check, then the smoke checks
#   scripts/local-up.sh --dry-run    prints each step and check and runs none of them
#   scripts/local-up.sh --check-env  only checks deploy/.env, then stops
# LOCAL_UP_ENV names another env file, for the tests. It also adds the `knowledge` profile when
# DRAFTER_KNOWLEDGE_URL is set. It never prints a secret, only a setting's name.
set -euo pipefail
cd "$(dirname "$0")/.."

env_file=${LOCAL_UP_ENV:-deploy/.env}
platform=wab
dry_run=0
check_only=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=1 ;;
    --check-env) check_only=1 ;;
    *) echo "usage: scripts/local-up.sh [--dry-run] [--check-env]" >&2; exit 2 ;;
  esac
done

# The last value a name has in the env file, empty when it has none.
setting() {
  { grep -E "^$1=" "$env_file" 2>/dev/null || true; } | tail -n 1 | cut -d= -f2- | tr -d '\r'
}

problems=()
need() { problems+=("$1"); }

check_secret() {
  local value
  value=$(setting "$1")
  if [ -z "$value" ]; then
    need "$1 is missing or empty."
  elif [ "${#value}" -lt 32 ]; then
    need "$1 needs at least 32 characters."
  fi
}

check_env() {
  if [ ! -f "$env_file" ]; then
    need "$env_file does not exist. Run deploy/make-env.sh."
    return
  fi
  check_secret SIMULATION_START_SECRET
  check_secret SANDBOX_ROUTES_SECRET
  if [ -n "$(setting SIMULATION_START_SECRET)" ] \
    && [ "$(setting SIMULATION_START_SECRET)" = "$(setting SANDBOX_ROUTES_SECRET)" ]; then
    need "SANDBOX_ROUTES_SECRET must differ from SIMULATION_START_SECRET."
  fi
  local url host
  url=$(setting SANDBOX_EDITOR_URL)
  if [ -z "$url" ]; then
    need "SANDBOX_EDITOR_URL is empty. Set it to http://sandbox.localhost:5690."
  elif ! [[ "$url" =~ ^https?://([^/:@?#]+)(:[0-9]+)?/?$ ]]; then
    need "SANDBOX_EDITOR_URL must be an http or https address with a host and no path, not '$url'."
  else
    host=$(printf '%s' "${BASH_REMATCH[1]}" | tr '[:upper:]' '[:lower:]')
    if [ "$host" = localhost ] || [ "$host" = localhost.localdomain ] \
      || [[ "$host" =~ ^[0-9.]+$ ]]; then
      need "SANDBOX_EDITOR_URL needs a host name of its own, such as sandbox.localhost, not localhost or an IP address."
    elif ! [[ "$url" =~ :([0-9]+)/?$ ]]; then
      need "SANDBOX_EDITOR_URL needs the editor's port, such as http://sandbox.localhost:5690."
    fi
  fi
  if [ -n "$(setting DRAFTER_KNOWLEDGE_URL)" ] && [ -z "$(setting N8N_MCP_AUTH_TOKEN)" ]; then
    need "N8N_MCP_AUTH_TOKEN is missing or empty, and DRAFTER_KNOWLEDGE_URL needs it."
  fi
}

check_env
if [ "${#problems[@]}" -gt 0 ]; then
  echo "Not starting anything. Fix $env_file first:" >&2
  printf '  - %s\n' "${problems[@]}" >&2
  exit 1
fi
if [ "$check_only" -eq 1 ]; then
  echo "$env_file holds what the sandbox needs."
  exit 0
fi

editor_url=$(setting SANDBOX_EDITOR_URL)
editor_url=${editor_url%/}
[[ "$editor_url" =~ :([0-9]+)$ ]]
editor_port=${BASH_REMATCH[1]}
knowledge_url=$(setting DRAFTER_KNOWLEDGE_URL)
portal_port=$(setting PORTAL_HOST_PORT)
portal_port=${portal_port:-8080}
api_port=$(setting PLATFORM_API_HOST_PORT)
api_port=${api_port:-8000}

profile=()
if [ -n "$knowledge_url" ]; then
  profile=(--profile knowledge)
fi
base=(docker compose -p "$platform" -f deploy/compose.yaml)
linked=("${base[@]}" -f deploy/compose.simulation-link.yaml)

echo "Editor: $editor_url (port $editor_port). Portal: http://localhost:$portal_port. API: http://localhost:$api_port."
if [ -n "$knowledge_url" ]; then echo "Knowledge tools: on ($knowledge_url)."; else echo "Knowledge tools: off."; fi

step() {
  local text=$1
  shift
  echo "== $text"
  if [ "$dry_run" -eq 1 ]; then
    printf '+ %s\n' "$*"
  else
    "$@"
  fi
}

# SIMULATION_MODEL=on needs the gateway, which only the link step below gives platform-api.
step "Build and start the $platform stack" env SIMULATION_MODEL=off "${base[@]}" ${profile[@]+"${profile[@]}"} up --detach --build --wait
step "Restart the sandbox with its editor on port $editor_port" \
  env SIM_LINK="$platform" SIM_EDITOR_PORT="$editor_port" scripts/simulation.sh up
step "Link platform-api to the gateway" "${linked[@]}" up --detach --no-deps --build platform-api
step "Check the sandbox holds no real key and reaches only the mocks" \
  env SIM_LINK="$platform" SIM_EDITOR_PORT="$editor_port" scripts/simulation.sh check

failures=0
miss() {
  echo "FAIL: $1" >&2
  failures=$((failures + 1))
}
pass() { echo "ok:   $1"; }

# Answers the HTTP status of a request, 000 when nothing answers.
status() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$@" 2>/dev/null || true
}

# Retries for a minute, as the containers answer a moment after compose returns.
expect_status() {
  local want=$1 label=$2 got attempt
  shift 2
  if [ "$dry_run" -eq 1 ]; then
    echo "check: $label answers $want"
    return
  fi
  for attempt in $(seq 1 20); do
    got=$(status "$@")
    [ "$got" = "$want" ] && break
    [ "$attempt" -lt 20 ] && sleep 3
  done
  if [ "$got" = "$want" ]; then pass "$label answers $want"; else miss "$label answered $got, not $want"; fi
}

# A container's own value of one setting, which is not a secret.
container_value() {
  "${linked[@]}" exec -T "$1" printenv "$2" 2>/dev/null | tr -d '\r' || true
}

expect_value() {
  local service=$1 name=$2 want=$3 got
  if [ "$dry_run" -eq 1 ]; then
    echo "check: $service holds $name${want:+ equal to $want}"
    return
  fi
  got=$(container_value "$service" "$name")
  got=${got%/}
  if [ -z "$got" ]; then
    miss "$service holds no $name"
  elif [ -n "$want" ] && [ "$got" != "$want" ]; then
    miss "$service holds $name=$got, not $want"
  else
    pass "$service holds $name${want:+ = $want}"
  fi
}

echo "== Smoke checks"
expect_status 200 "Portal" "http://localhost:$portal_port/"
expect_status 200 "API /healthz" "http://localhost:$api_port/healthz"
expect_status 200 "the editor at $editor_url/signin" \
  --connect-to "::127.0.0.1:$editor_port" "$editor_url/signin"
expect_status 421 "the editor with a wrong Host" \
  --connect-to "::127.0.0.1:$editor_port" -H 'Host: wrong.example' "$editor_url/signin"
expect_value platform-api SANDBOX_EDITOR_URL "$editor_url"
if [ -n "$knowledge_url" ]; then
  expect_value agent-runtime DRAFTER_KNOWLEDGE_URL ""
  if [ "$dry_run" -eq 1 ]; then
    echo "check: n8n-mcp holds N8N_MCP_TELEMETRY_DISABLED equal to true"
  elif [ "$(container_value n8n-mcp N8N_MCP_TELEMETRY_DISABLED)" = true ]; then
    pass "n8n-mcp telemetry is off"
  else
    miss "n8n-mcp telemetry is not off (N8N_MCP_TELEMETRY_DISABLED is not true)"
  fi
fi

echo "== Who can edit in the sandbox"
echo "Only Operators can have n8n access, and Approvers never can (Settings, People)."
if [ "$dry_run" -eq 1 ]; then
  echo "+ read orchestration.people for Operators without the Approver role"
else
  people=$("${base[@]}" exec -T -e PGOPTIONS='-c default_transaction_read_only=on' postgres \
    psql -U postgres -d platform -At -F '|' -c \
    "SELECT email, n8n_access FROM orchestration.people WHERE is_operator AND NOT is_approver AND removed_at IS NULL ORDER BY email" \
    2>/dev/null | tr -d '\r' || true)
  if [ -z "$people" ]; then
    echo "No Operator-only person is on the list yet."
    echo "Give an Operator n8n access on Settings, People."
  else
    with_access=0
    while IFS='|' read -r email access; do
      if [ "$access" = t ]; then
        echo "  $email: has n8n access"
        with_access=$((with_access + 1))
      else
        echo "  $email: no n8n access"
      fi
    done <<<"$people"
    if [ "$with_access" -eq 0 ]; then echo "Give an Operator n8n access on Settings, People."; fi
  fi
fi

if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed." >&2
  exit 1
fi
echo "Ready."
