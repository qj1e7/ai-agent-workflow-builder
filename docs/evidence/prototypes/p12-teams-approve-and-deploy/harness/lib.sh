# Sourced by check.sh, lanes.sh and perf_stub.sh, which set HERE first. It starts the practice
# copy on a free port and stops only the process it started.

WT=$(cd "$HERE/../../../../.." && pwd)
PY="$WT/platform-api/.venv/bin/python"
FLOW_KEY=${TEAMS_DECISION_FLOW_KEY:-practice-flow-key}
CALLBACK=/internal/v1/teams/decisions
TENANT=t-practice
OUT=$(mktemp -t wab-s3-out)

start_stub() {
  [ -x "$PY" ] || uv sync --project "$WT/platform-api" >/dev/null
  PORT=$("$PY" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
  BASE="http://127.0.0.1:$PORT"
  STUB_LOG=$(mktemp -t wab-s3-stub)
  "$PY" "$HERE/stub.py" "$PORT" >"$STUB_LOG" 2>&1 &
  STUB_PID=$!
  tries=0
  until curl -sf "$BASE/platform/health" >/dev/null; do
    tries=$((tries + 1))
    if [ "$tries" -gt 150 ]; then
      echo "the stub did not start:"
      cat "$STUB_LOG"
      exit 1
    fi
    sleep 0.1
  done
}

stop_stub() {
  if [ -n "${STUB_PID:-}" ]; then
    kill "$STUB_PID" 2>/dev/null || true
    wait "$STUB_PID" 2>/dev/null || true
  fi
  rm -f "$OUT" "${STUB_LOG:-}"
}

post() { # PATH [JSON]
  if [ $# -ge 2 ]; then body=$2; else body='{}'; fi
  curl -s -X POST "$BASE$1" -H 'Content-Type: application/json' -d "$body"
}

new_request() {
  post /platform/requests | jq -r .id
}

newest_ticket() { # EMAIL
  curl -s "$BASE/chats/$1" | jq -r '.[-1].ticket'
}

responder() { # OID (empty for none) EMAIL TENANT
  jq -nc --arg oid "$1" --arg email "$2" --arg tenant "$3" '{
    objectId: (if $oid == "" then null else $oid end), tenantId: $tenant, email: $email,
    userPrincipalName: $email, displayName: ($email | split("@")[0])}'
}

callback_body() { # TICKET RESPONDER_JSON
  jq -nc --arg ticket "$1" --argjson responder "$2" '{ticket: $ticket,
    submitActionId: "approve_and_deploy", responder: $responder, responseTime: (now | todate)}'
}

send() { # KEY (empty for none) BODY; sets STATUS, VERDICT and ANSWER
  if [ -n "$1" ]; then
    STATUS=$(curl -s -o "$OUT" -w '%{http_code}' -X POST "$BASE$CALLBACK" \
      -H 'Content-Type: application/json' -H "X-Wab-Flow-Key: $1" -d "$2")
  else
    STATUS=$(curl -s -o "$OUT" -w '%{http_code}' -X POST "$BASE$CALLBACK" \
      -H 'Content-Type: application/json' -d "$2")
  fi
  VERDICT=$(jq -r .verdict "$OUT")
  ANSWER=$(jq -r .answer "$OUT")
}

pressed() { # EMAIL [CARD INDEX]; sets STATUS, VERDICT, ANSWER and SENT
  press=$(jq -nc --arg chat "$1" --argjson card "${2:--1}" '{chat: $chat, card: $card}')
  post /flow/press "$press" >"$OUT"
  VERDICT=$(jq -r '.verdict // "teams_refused"' "$OUT")
  STATUS=$(jq -r '.status // "-"' "$OUT")
  ANSWER=$(jq -r '.answer // .error' "$OUT")
  SENT=$(jq -c '.sent // null' "$OUT")
}
