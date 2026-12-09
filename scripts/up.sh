#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

if [ ! -f deploy/.env ]; then
  deploy/make-env.sh
fi

compose_files=(-f deploy/compose.yaml)
portal_https=false
if [[ -f deploy/local-certs/localhost.pem && -f deploy/local-certs/localhost-key.pem ]]; then
  compose_files+=(-f deploy/compose.https.yaml)
  portal_https=true
fi

docker compose -p wab "${compose_files[@]}" up --build --wait --remove-orphans --wait-timeout "${WAIT_TIMEOUT:-300}"

env_value() {
  if [ -n "${!1-}" ]; then echo "${!1}"; else grep -E "^$1=" deploy/.env | cut -d= -f2 || true; fi
}

portal_port=$(env_value PORTAL_HOST_PORT)
port=$(env_value PLATFORM_API_HOST_PORT)
n8n_port=$(env_value N8N_HOST_PORT)
echo
if [ "$portal_https" = true ]; then
  echo "Portal (HTTPS): https://localhost:8081"
  echo "Portal (HTTP):  http://localhost:8080"
else
  echo "Portal:         http://localhost:${portal_port:-8080}"
fi
echo "platform-api: http://localhost:${port:-8000}/docs"
echo "n8n:          http://localhost:${n8n_port:-5678}"
echo "Stop it with: scripts/down.sh"
