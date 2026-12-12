#!/bin/sh
# Writes the ten live lanes' evidence for DG-S3 into ../raw/, against the practice copy.
# Each transcript shows the request, the status and the answer. Exits non-zero when a lane
# doesn't get the verdict its plan asks for.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/lib.sh"
RAW=$(cd "$HERE/.." && pwd)/raw
mkdir -p "$RAW"
trap stop_stub EXIT
start_stub

shot() { # URL FILE
  npx -y playwright@1.55.1 screenshot --viewport-size=560,520 --wait-for-timeout=1500 \
    "$1" "$2" >/dev/null
  echo "wrote $2"
}

get_call() { # PATH
  echo "> GET $1"
  code=$(curl -s -o "$OUT" -w '%{http_code}' "$BASE$1")
  echo "< $code"
  jq . "$OUT"
  echo
}

post_call() { # PATH BODY [KEY]
  echo "> POST $1"
  if [ $# -ge 3 ]; then
    echo "> X-Wab-Flow-Key: (the flow key)"
    code=$(curl -s -o "$OUT" -w '%{http_code}' -X POST "$BASE$1" \
      -H 'Content-Type: application/json' -H "X-Wab-Flow-Key: $3" -d "$2")
  else
    code=$(curl -s -o "$OUT" -w '%{http_code}' -X POST "$BASE$1" \
      -H 'Content-Type: application/json' -d "$2")
  fi
  printf '%s\n' "$2" | jq .
  echo "< $code"
  jq . "$OUT"
  echo
}

verdict() {
  jq -r '.verdict // "none"' "$OUT"
}

want() { # EXPECTED GOT FILE
  if [ "$2" != "$1" ]; then
    echo "$3: wanted $1, got $2"
    exit 1
  fi
  echo "wrote $3 ($2)"
}

last_log_line() {
  echo "Callback log line:"
  curl -s "$BASE/log" | jq -r '.[-1]'
  echo
}

header() { # TITLE
  echo "$1"
  echo "Practice copy started by lanes.sh at $BASE, $(date -u +%Y-%m-%dT%H:%M:%SZ)."
  echo
}

shot "$BASE/render?chat=trunk" "$RAW/l1-trunk-card.png"

L2="$RAW/l2-submit.txt"
SUBMIT_CARD=$(PYTHONPATH="$HERE" "$PY" -c 'import json
from cards import example_card
card = example_card("Close stale GitLab issues", "Alice", "https://portal.example/deploys/x", True)
print(json.dumps({"type": "message", "attachments": [{"contentType":
    "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}))')
{
  header "Lane 2. A card with Action.Submit, posted through the Workflows webhook."
  echo "What Microsoft documents (https://learn.microsoft.com/en-us/connectors/teams/, read 3 Dec 2026):"
  echo "- When a Teams webhook request is received: \"This trigger also does not support"
  echo "  actionable messages, unlike deprecated Office Webhooks.\""
  echo "- Known issues, Post adaptive card in a chat or channel: a flow that posts a card and"
  echo "  doesn't handle the response gives \"Something went wrong, please try again\" when the"
  echo "  card is submitted. The page's fix: \"Use Post adaptive card and wait for a response\"."
  echo "The practice copy can't show the real Teams. Its webhook takes the card as Teams does,"
  echo "and its press returns the documented words. The real check is the team lead's, in the tenant."
  echo
  echo "1. Post the card through the webhook stub."
  post_call /webhook "$SUBMIT_CARD"
  BEFORE=$(curl -s "$BASE/log" | jq length)
  echo "2. Press Approve and deploy on the channel's card. Callback calls so far: $BEFORE"
  post_call /webhook/press '{"action":"approve_and_deploy"}'
  AFTER=$(curl -s "$BASE/log" | jq length)
  echo "Callback calls after the press: $AFTER (nothing reached $CALLBACK)"
  echo
  echo "3. Trunk's card model (orchestration/teams.py AdaptiveCard) on the same card:"
  PYTHONPATH="$HERE" "$PY" -c 'from pydantic import ValidationError
from cards import example_card
from platform_api.orchestration.teams import AdaptiveCard
card = example_card("Close stale GitLab issues", "Alice", "https://portal.example/deploys/x", True)
try:
    AdaptiveCard.model_validate(card)
    print("accepted")
except ValidationError as error:
    print(error)'
} >"$L2"
[ "$BEFORE" = "$AFTER" ] || { echo "lane 2: the press reached the callback"; exit 1; }
echo "wrote $L2"

R=$(new_request)
shot "$BASE/render?chat=bob@example.test" "$RAW/l3-bob-card.png"
shot "$BASE/render?chat=channel" "$RAW/l8-channel.png"

L4="$RAW/l4-callback.txt"
{
  header "Lane 4. Bob presses Approve and deploy in his own chat."
  echo "1. The press. The flow stub sends the callback below (\"sent\") and gets the answer."
  post_call /flow/press '{"chat":"bob@example.test"}'
  BOB_SENT=$(jq -c .sent "$OUT")
  TICKET=$(jq -r .sent.ticket "$OUT")
  V4=$(verdict)
  echo "2. What the platform keeps for this request's tickets. SHA-256 of the ticket Bob's"
  echo "   callback carried: $(printf %s "$TICKET" | shasum -a 256 | cut -d' ' -f1)"
  get_call "/platform/tickets?approval=$R"
  echo "3. The request now."
  get_call "/platform/requests/$R"
  last_log_line
} >"$L4"
want approved "$V4" "$L4"

L5="$RAW/l5-replay.txt"
{
  header "Lane 5. The same callback again, byte for byte, with the flow key."
  post_call "$CALLBACK" "$BOB_SENT" "$FLOW_KEY"
  V5=$(verdict)
  echo "The request still has one decision:"
  get_call "/platform/requests/$R"
  last_log_line
} >"$L5"
want replay "$V5" "$L5"

L6="$RAW/l6-party.txt"
{
  header "Lane 6. A card reaches Alice, a party (she sent the draft), and she presses."
  R6=$(new_request)
  echo "1. A bug sends Alice a card for $R6. The platform never does this itself."
  post_call /platform/tickets "{\"request\":\"$R6\",\"person\":\"alice\"}"
  echo "2. Alice presses."
  post_call /flow/press '{"chat":"alice@example.test"}'
  V6=$(verdict)
  echo "3. Nothing was recorded."
  get_call "/platform/requests/$R6"
  last_log_line
} >"$L6"
want own_work "$V6" "$L6"

L7="$RAW/l7-unknown.txt"
{
  header "Lane 7. A callback whose responder's email isn't on the People list."
  R7=$(new_request)
  BODY=$(callback_body "$(newest_ticket bob@example.test)" \
    "$(responder "" zed@example.test "$TENANT")")
  echo "Bob's ticket for $R7, answered by zed@example.test, who has no bound object id."
  post_call "$CALLBACK" "$BODY" "$FLOW_KEY"
  V7=$(verdict)
  get_call "/platform/requests/$R7"
  last_log_line
} >"$L7"
want unknown_person "$V7" "$L7"

L9="$RAW/l9-expired.txt"
{
  header "Lane 9. The request expires, then Bob presses."
  R9=$(new_request)
  post_call "/platform/requests/$R9/expire" '{}'
  post_call /flow/press '{"chat":"bob@example.test"}'
  V9=$(verdict)
  last_log_line
} >"$L9"
want expired "$V9" "$L9"

L10="$RAW/l10-withdrawn.txt"
{
  header "Lane 10. The request is withdrawn, then Bob presses."
  R10=$(new_request)
  post_call "/platform/requests/$R10/withdraw" '{}'
  post_call /flow/press '{"chat":"bob@example.test"}'
  V10=$(verdict)
  last_log_line
} >"$L10"
want withdrawn "$V10" "$L10"
