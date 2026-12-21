#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

if [ ! -f deploy/.env ]; then
  deploy/make-env.sh
fi

compose_files=(-f deploy/compose.yaml)
up_args=(up --build --wait --wait-timeout "${WAIT_TIMEOUT:-300}")
portal_https=false
cert_file="deploy/local-certs/localhost.pem"
key_file="deploy/local-certs/localhost-key.pem"
if [[ -f "$cert_file" && -f "$key_file" ]]; then
  if command -v openssl >/dev/null 2>&1 && (
    ! openssl x509 -checkend 0 -noout -in "$cert_file" >/dev/null 2>&1 ||
    [ "$(openssl x509 -pubkey -noout -in "$cert_file" 2>/dev/null)" != "$(openssl pkey -pubout -in "$key_file" 2>/dev/null)" ]
  ); then
    echo "Note: $cert_file or $key_file is invalid or expired; starting without local HTTPS."
  else
    compose_files+=(-f deploy/compose.https.yaml)
    portal_https=true
  fi
elif [[ -f "$cert_file" || -f "$key_file" ]]; then
  echo "Note: only one of $cert_file and $key_file exists; starting without local HTTPS."
fi

ca_bundle="deploy/local-certs/ca-bundle.pem"
if [[ -f "$ca_bundle" ]]; then
  # A network that re-signs what it carries, such as a corporate proxy, needs its own certificate
  # authority trusted inside the two services that call out. See deploy/compose.proxy-ca.yaml.
  compose_files+=(-f deploy/compose.proxy-ca.yaml)
fi

if [ "$portal_https" = false ]; then
  docker compose -p wab rm -sf portal-https >/dev/null 2>&1 || true
fi

docker compose -p wab "${compose_files[@]}" "${up_args[@]}"

env_value() {
  if [ -n "${!1-}" ]; then echo "${!1}"; else grep -E "^$1=" deploy/.env | cut -d= -f2 || true; fi
}

portal_port=$(env_value PORTAL_HOST_PORT)
portal_https_port=$(env_value PORTAL_HTTPS_HOST_PORT)
public_base_url=$(env_value PUBLIC_BASE_URL)
port=$(env_value PLATFORM_API_HOST_PORT)
n8n_port=$(env_value N8N_HOST_PORT)
echo
if [ "$portal_https" = true ]; then
  echo "Portal (HTTPS): https://localhost:${portal_https_port:-8081}"
  echo "Portal (HTTP):  http://localhost:${portal_port:-8080}"
  if [ -n "$public_base_url" ]; then
    echo "Portal public base URL: $public_base_url"
  fi
else
  echo "Portal:         http://localhost:${portal_port:-8080}"
fi
echo "platform-api: http://localhost:${port:-8000}/docs"
echo "n8n:          http://localhost:${n8n_port:-5678}"
echo "Stop it with: scripts/down.sh"
