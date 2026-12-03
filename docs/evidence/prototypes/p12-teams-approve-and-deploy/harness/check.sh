#!/bin/sh
# Sends signed, unsigned, replayed and wrong-person callbacks, and every other refusal, to the
# practice copy and prints each verdict. Exits non-zero when any case fails.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/lib.sh"
trap stop_stub EXIT
start_stub

FAILED=0
report() { # CASE EXPECTED_VERDICT [EXPECTED_WORDS]
  result=PASS
  if [ "$VERDICT" != "$2" ]; then
    result="FAIL (wanted $2)"
  elif [ $# -ge 3 ] && [ "$ANSWER" != "$3" ]; then
    result="FAIL (wanted the words \"$3\", got \"$ANSWER\")"
  fi
  [ "$result" = PASS ] || FAILED=1
  echo "$1: $VERDICT $STATUS $result"
}

R1=$(new_request)
pressed bob@example.test
BOB_SENT=$SENT
report "signed, Bob presses" approved "Approved by Bob. It goes live once its real test passes."

pressed bob@example.test
report "Bob presses the same card again in Teams" teams_refused

pressed dan@example.test
report "Dan presses after Bob decided" decided "Approved by Bob"

send "" "$BOB_SENT"
report "unsigned, no flow key" unsigned

send not-the-flow-key "$BOB_SENT"
report "wrong flow key" unsigned

send "$FLOW_KEY" "$(callback_body never-issued "$(responder b-oid bob@example.test "$TENANT")")"
report "a ticket the platform never issued" unknown_ticket

send "$FLOW_KEY" "$BOB_SENT"
report "replayed, Bob's exact body again" replay "Approved by Bob"
VERDICT=$(curl -s "$BASE/platform/requests/$R1" | jq -r '.decisions | length')
STATUS=-
report "replayed, decisions on the request" 1

R3=$(new_request)
BOB_TICKET=$(newest_ticket bob@example.test)
send "$FLOW_KEY" "$(callback_body "$BOB_TICKET" "$(responder a-oid alice@example.test "$TENANT")")"
report "wrong person, Bob's ticket, Alice answers" wrong_person

post /platform/tickets "{\"request\":\"$R3\",\"person\":\"alice\"}" >/dev/null
pressed alice@example.test
report "party, a card sent to Alice by mistake" own_work

post /platform/tickets "{\"request\":\"$R3\",\"person\":\"carol\"}" >/dev/null
pressed carol@example.test
report "not an Approver, a card sent to Carol by mistake" not_an_approver

send "$FLOW_KEY" "$(callback_body "$BOB_TICKET" "$(responder "" zed@example.test "$TENANT")")"
report "unknown email, Bob's ticket, zed answers" unknown_person

send "$FLOW_KEY" "$(callback_body "$BOB_TICKET" "$(responder x-oid bob@example.test "$TENANT")")"
report "Bob's email from another Entra account" unknown_person

send "$FLOW_KEY" "$(callback_body "$BOB_TICKET" "$(responder b-oid bob@example.test t-other)")"
report "wrong tenant" wrong_tenant

pressed bob@example.test
report "Bob's own card still works after those calls" approved

R2=$(new_request)
pressed dan@example.test
report "unbound Approver Dan, matched by email" approved
VERDICT=$(curl -s "$BASE/platform/requests/$R2" | jq -r '.decisions[0].by')
STATUS=-
report "unbound Approver Dan, the decision is by" dan

new_request >/dev/null
post /platform/people/dan/remove >/dev/null
pressed dan@example.test
report "removed from the People list, Dan presses" unknown_person

R5=$(new_request)
post "/platform/requests/$R5/expire" >/dev/null
pressed bob@example.test
report "expired" expired "Nobody answered in time"

R6=$(new_request)
post "/platform/requests/$R6/withdraw" >/dev/null
pressed bob@example.test
report "withdrawn" withdrawn "Withdrawn before an answer"

R7=$(new_request)
post "/platform/requests/$R7/replace" >/dev/null
pressed bob@example.test
report "replaced" replaced "Changed before an answer"

if [ "$FAILED" -ne 0 ]; then
  echo "FAILED"
  exit 1
fi
echo "ALL PASS"
