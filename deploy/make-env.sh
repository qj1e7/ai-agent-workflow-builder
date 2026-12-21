#!/bin/sh
set -eu

here=$(cd "$(dirname "$0")" && pwd)
target="$here/.env"

force=0
case "${1-}" in
  "") ;;
  --force) force=1 ;;
  *) echo "usage: make-env.sh [--force]" >&2; exit 2 ;;
esac

secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'
  fi
}

tmp=$(mktemp "$here/.env.XXXXXX")
trap 'rm -f "$tmp"' EXIT
umask 077
cat > "$tmp" <<ENV
POSTGRES_PASSWORD=$(secret)
N8N_DB_PASSWORD=$(secret)
WAB_OWNER_PASSWORD=$(secret)
WAB_BUILDER_PASSWORD=$(secret)
WAB_ORCHESTRATION_PASSWORD=$(secret)
WAB_MONITORING_PASSWORD=$(secret)
N8N_ENCRYPTION_KEY=$(secret)
N8N_RUNNERS_AUTH_TOKEN=$(secret)
N8N_OWNER_EMAIL=owner@example.com
N8N_OWNER_PASSWORD=Aa1$(secret | head -c 20)
STEP_KEY=$(secret)
WAB_NODE_KEY=$(secret)
WAB_START_SECRET=$(secret)
AGENT_API_KEY=$(secret)
CALLBACK_SIGNING_KEY=$(secret)
SETTINGS_ENCRYPTION_KEY=$(secret)
FIRST_OPERATOR=
FIRST_APPROVERS=
FIRST_ADMINS=
TEAMS_TELL_WEBHOOK_URL=
TELL_EMAIL_TO=
TEAMS_FLOW_HOSTS=
TELL_EMAIL_DOMAINS=
TEAM_TIME_ZONE=
CONFLUENCE_BASE_URL=
CONFLUENCE_EMAIL=
CONFLUENCE_API_TOKEN=
CONFLUENCE_PAGES=
PRIVATE_SYSTEM_HOSTS=
COMPANY_CERTIFICATES=
N8N_KEY_JIRA_URL=
N8N_KEY_JIRA_EMAIL=
N8N_KEY_JIRA_TOKEN=
N8N_KEY_GITHUB_URL=
N8N_KEY_GITHUB_TOKEN=
N8N_KEY_SLACK_TOKEN=
GITHUB_API_BASE=https://api.github.com
AGENT_SUMMARY_MODEL=
AGENT_MODEL_BASE_URL=
AGENT_MODEL_API_KEY=
AGENT_MODEL_PRIVATE_HOSTS=
DRAFTER_MODEL=
PLANNER_READ_TIMEOUT_SECONDS=
PORTAL_HOST_PORT=8080
PLATFORM_API_HOST_PORT=8000
N8N_HOST_PORT=5678
LANGFUSE_DB_PASSWORD=$(secret)
LANGFUSE_SALT=$(secret)
LANGFUSE_ENCRYPTION_KEY=$(secret)
LANGFUSE_NEXTAUTH_SECRET=$(secret)
LANGFUSE_CLICKHOUSE_PASSWORD=$(secret)
LANGFUSE_VALKEY_PASSWORD=$(secret)
LANGFUSE_INIT_PROJECT_PUBLIC_KEY=pk-lf-$(secret | head -c 32)
LANGFUSE_INIT_PROJECT_SECRET_KEY=sk-lf-$(secret)
LANGFUSE_INIT_USER_EMAIL=owner@example.com
LANGFUSE_INIT_USER_PASSWORD=Aa1$(secret | head -c 20)
LANGFUSE_HOST_PORT=3000
LANGFUSE_BASE_URL=
# A Langfuse outside this stack: set LANGFUSE_BASE_URL plus the two keys from its own API keys
# screen, and traces go there. Left blank, the pair made above is used with the langfuse profile.
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
WAB_METRICS_KEY=$(secret)
WAB_N8N_METRICS_KEY=$(secret)
GRAFANA_ADMIN_PASSWORD=$(secret)
GRAFANA_HOST_PORT=3001
SERVICE_ALERTS_WEBHOOK_URL=
TRACE_PSEUDONYM_KEY=$(secret)
SIMULATION_START_SECRET=$(secret)
SANDBOX_ROUTES_SECRET=$(secret)
SANDBOX_EDITOR_URL=http://sandbox.localhost:5690
N8N_MCP_AUTH_TOKEN=$(secret)
DRAFTER_KNOWLEDGE_URL=
ENV
chmod 600 "$tmp"

# Blank on purpose, each for a reason: FIRST_OPERATOR, FIRST_APPROVERS and FIRST_ADMINS name
# people, and dev mode seeds its own;
# TEAMS_*, SERVICE_ALERTS_WEBHOOK_URL, TELL_*, CONFLUENCE_*, N8N_KEY_* and AGENT_MODEL_* are external accounts and keys;
# PRIVATE_SYSTEM_HOSTS names the team's own servers on a private network;
# DRAFTER_MODEL names a model on the connected gateway, and the one in the image works with a cloud
# gateway; PLANNER_READ_TIMEOUT_SECONDS is the 8 seconds a cloud model takes;
# COMPANY_CERTIFICATES names the company's own certificates;
# TEAM_TIME_ZONE is never guessed; LANGFUSE_BASE_URL turns on a 2.6 GB profile; and
# DRAFTER_KNOWLEDGE_URL needs the knowledge profile running. scripts/local-up.sh asks for them.
# The one key with a local value, SANDBOX_EDITOR_URL (deploy/README.md, "The sandbox n8n's editor"),
# is also filled in an existing .env that holds it blank, which an earlier make-env.sh wrote.
local_defaults="SANDBOX_EDITOR_URL"

# An existing .env keeps every value it has, because N8N_ENCRYPTION_KEY must not change while the
# volumes exist. It only gains the keys added since it was written.
if [ -e "$target" ] && [ "$force" -ne 1 ]; then
  added=""
  while IFS= read -r line; do
    name=${line%%=*}
    case " $local_defaults " in
      *" $name "*)
        if grep -qx "$name=" "$target"; then
          sed "s|^$name=\$|$line|" "$target" >"$tmp.fill" && cat "$tmp.fill" >"$target" && rm -f "$tmp.fill"
          added="$added $name"
          continue
        fi
        ;;
    esac
    if ! grep -q "^$name=" "$target"; then
      printf '%s\n' "$line" >>"$target"
      added="$added $name"
    fi
  done <"$tmp"
  if [ -n "$added" ]; then
    echo "added to $target:$added"
  else
    echo "$target has every key. To replace it, run 'docker compose down -v', then make-env.sh --force."
  fi
  exit 0
fi

mv "$tmp" "$target"
trap - EXIT
echo "wrote $target"
