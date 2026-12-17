#!/bin/sh
# Starts Grafana with this folder's files (ADR 0073).
set -eu

# Without this, Grafana would make its admin with the password "admin".
if [ "${GF_SECURITY_DISABLE_INITIAL_ADMIN_CREATION:-false}" != true ] && [ "$(printf %s "${GF_SECURITY_ADMIN_PASSWORD:-}" | wc -c)" -lt 12 ]; then
  echo "GRAFANA_ADMIN_PASSWORD is missing or shorter than 12 characters. Run deploy/make-env.sh, which adds it to deploy/.env." >&2
  exit 1
fi

# Grafana doesn't start with an empty Teams address. With none set, alerts show in Grafana alone.
# On Azure, Key Vault holds "set-by-a-person" until someone puts the address in.
export GF_PATHS_PROVISIONING=/tmp/provisioning
rm -rf "$GF_PATHS_PROVISIONING"
cp -R /etc/service-health/provisioning "$GF_PATHS_PROVISIONING"
if [ -z "${SERVICE_ALERTS_WEBHOOK_URL:-}" ] || [ "$SERVICE_ALERTS_WEBHOOK_URL" = set-by-a-person ]; then
  rm "$GF_PATHS_PROVISIONING/alerting/teams.yml"
  echo "SERVICE_ALERTS_WEBHOOK_URL isn't set, so no service alert goes to Teams."
fi

exec /run.sh "$@"
