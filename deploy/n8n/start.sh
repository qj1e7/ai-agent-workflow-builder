#!/bin/sh
# Checks the two settings that say which systems n8n may reach inside the company's network, then
# starts n8n as its own image does.
set -eu

# n8n also takes *.example.com here, which would open a whole domain. platform-api's
# PRIVATE_SYSTEM_HOSTS, the same list, takes whole names alone.
case "${N8N_SSRF_ALLOWED_HOSTNAMES:-}" in
  *[!A-Za-z0-9._,\ -]*)
    echo "n8n did not start. PRIVATE_SYSTEM_HOSTS names each system by its whole host name." >&2
    exit 1
    ;;
esac

if [ -n "$(printf %s "${COMPANY_CERTIFICATES:-}" | tr -d '[:space:]')" ]; then
  NODE_EXTRA_CA_CERTS=$(node /opt/wab/company-certificates.cjs)
  export NODE_EXTRA_CA_CERTS
fi

exec /docker-entrypoint.sh "$@"
