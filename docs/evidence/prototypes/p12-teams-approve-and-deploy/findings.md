# Approve and deploy from a Teams card: findings (spike DG-S3)

Path: docs/evidence/prototypes/p12-teams-approve-and-deploy/findings.md

This answers DG-S3 in `docs/design/chat-first/DEPLOY-GATE-PLAN.md`, for ADR 0061, section 3. It ran on 3 Dec 2026. Nothing ran in a Microsoft tenant. The flow lives in the team's Microsoft 365 tenant, which only the team lead changes (`AGENTS.md`, "What always needs a human"), so the steps for the team lead are below, each with what it proves.

**How each answer was found.**

- DOC means a Microsoft Learn page says it. The page is linked in the answer.
- STUB means `harness/check.sh` or `harness/lanes.sh` showed it on the practice copy. The practice copy decides with the real `platform_api.orchestration.approvals.decide`.
- LAB means `harness/lab_test.py` showed it against the real set-up approval gate (`orchestration/setup_approvals.py:333 decide`) over a throwaway PostgreSQL. DG4's deploy approval does not exist yet. The set-up approval goes through the same gate, with parties, a digest and an expiry, so it stands in for it.
- DESIGN means it is reasoned, not run. The tenant step that would show it is named.

## Short answers

1. **A card through our Workflows webhook can't carry a working Approve and deploy.** Microsoft documents that a card posted without a "wait for a response" action shows an error for every button except Open URL, and that the Workflows webhook trigger "does not support actionable messages" (DOC). Our own card model refuses an `Action.Submit` before anything is posted (STUB, `raw/l2-submit.txt`). The channel keeps its card with Open in AI Workflow Builder only.
2. **The chosen path is one flow run per eligible Approver.** platform-api starts the flow for each Approver who may decide. The flow posts the deploy card to that Approver's own chat with the Flow bot, using "Post adaptive card and wait for a response", then sends who pressed to platform-api with a single-use ticket and the flow key. `flow-definition.json` is the flow. In a chat with the Flow bot only the recipient can press, and a card can be sent once (DOC).
3. **The flow can't sign, so the callback is checked by a flow key and a ticket.** Power Automate's expressions have no HMAC. The flow sends a fixed secret in a header, and the ticket platform-api made for that Approver, that request and that version. platform-api keeps only the ticket's hash, and a ticket is good for one answer.
4. **The press is bound to the People list, then the gate decides.** The callback finds the person by their Entra object id, or by email only when no Entra account is bound to them yet, as sign-in does. It refuses anyone not on the list or not the ticket's person, refuses a used ticket, and then calls the same gate as the approval page. The gate refuses a party, someone who isn't an Approver now, an expired or withdrawn request, and a changed version (STUB and LAB).
5. **The HTTP action that calls back is premium in Power Automate (DOC).** The team's tenant needs a premium licence or trial for the flow's owner, or the same definition hosted as an Azure Logic App, where HTTP is built in and billed per run. This is the first thing the team lead checks.
6. **Universal Actions with a bot would give one channel card with Approve and deploy only for the eligible Approvers,** an identity Microsoft signs, and cards that update for everyone once someone decides. It costs an app registration, an Azure Bot, a Teams app the tenant must allow, and about twice the platform code. It is the upgrade path, not the first build.
7. **Round trip.** On the practice copy, from the press to the recorded decision, p95 was 3.2 ms (n=20). Against the real gate over PostgreSQL, a Teams press took 26.3 ms at p95 and trunk's approval page 50.7 ms (20 interleaved pairs). DG8's budgets, 2 seconds on the practice copy and 10 seconds in the tenant, stand. The tenant time is not measured.

## Answers

| # | Question | Answer | How it was found |
|---|---|---|---|
| Q1 | Can a card posted through the Workflows webhook (`orchestration/teams.py:549`) carry an action that reaches our API? | No. Microsoft's [overview of adaptive cards](https://learn.microsoft.com/en-us/power-automate/overview-adaptive-cards) says "Adaptive cards that don't wait return an error for all button actions except OpenURL" and "Selecting Action.Submit buttons on a card that doesn't include the wait for a response suffix shows an error". The [Teams connector reference](https://learn.microsoft.com/en-us/connectors/teams/) says the webhook trigger "does not support actionable messages". Before any of that, trunk's `AdaptiveCard` model refuses the card with three validation errors. The type must be `Action.OpenUrl`, `url` is missing, and `id` is not allowed. | DOC. STUB, `raw/l2-submit.txt`. Not seen in real Teams. Step 11 of the team lead's steps shows it. |
| Q2 | Can one channel card show Approve and deploy to some people only? | Not without a bot. Microsoft says "User Specific View is supported for Adaptive Cards sent by a bot and is dependent on Universal Actions", for at most 60 people ([user-specific views](https://learn.microsoft.com/en-us/microsoftteams/platform/task-modules-and-cards/cards/universal-actions-for-adaptive-cards/user-specific-views)). So the chosen path sends each eligible Approver a card in their own chat, and the channel's card has Open in AI Workflow Builder only. | DOC. STUB, `raw/l3-bob-card.png` and `raw/l8-channel.png`. |
| Q3 | Who can press a card in an Approver's chat, and how often? | Only that recipient, once. The flow "doesn't continue after the post until the recipient responds", and "can only be submitted once per card" ([overview](https://learn.microsoft.com/en-us/power-automate/overview-adaptive-cards)). The practice flow copies that. A second press of the same card is refused before any call. | DOC. STUB, `check.sh` case "Bob presses the same card again in Teams". Confirmed in the tenant at step 11. |
| Q4 | Can the flow sign its callback? | No, as far as the spike could find. Microsoft Learn lists third-party connectors whose purpose is HMAC in a flow (JG Integrations, SoloSign), which would not exist if the expression language had one. So the flow sends a fixed flow key and echoes a ticket platform-api made. | INFERRED from those connector pages in a web search. The expression reference was not read in full. Step 6 confirms that the designer's expression list has no `hmac`. |
| Q5 | Is the person who pressed bound to the People list, and are an unknown person and a party refused? | Yes. The callback finds the person by Entra object id, or by email only for someone on the list whose record no Entra account is bound to yet, the same rule as sign-in (`orchestration/people_store.py:146 bind`). Bob's email from another Entra account is refused. Then it calls the gate, which refuses Alice, a party, as own work, and Carol, who isn't an Approver. | STUB, `check.sh` (21 cases, all pass), `raw/l6-party.txt`, `raw/l7-unknown.txt`. LAB, 8 tests over the real set-up gate and PostgreSQL. |
| Q6 | Does anything happen twice on a replay? | No. A ticket is good for one answer. Bob's exact body sent again is refused with 409 and the request's state in words ("Approved by Bob"), and the request still holds one decision. A second Approver pressing after Bob gets "Approved by Bob" too. | STUB, `raw/l5-replay.txt`, `check.sh`. LAB, `test_a_replayed_callback_records_nothing_twice` counts the decision rows. |
| Q7 | Are an expired and a withdrawn request refused with their words? | Yes. "Nobody answered in time" and "Withdrawn before an answer", the words `orchestration/teams.py:251 _decided` already uses. A replaced version gets "Changed before an answer". | STUB, `raw/l9-expired.txt`, `raw/l10-withdrawn.txt`. LAB, the expiry and withdrawn tests. |
| Q8 | What does the other path, Universal Actions with a bot, cost? | An app registration with a secret, an Azure Bot (its free tier covers Teams), the Teams channel on it, a Teams app package the tenant must allow, installing it for each Approver and in the team, and about twice the platform code. It gives one channel card with per-person buttons, a Microsoft-signed identity and cards that refresh for everyone. | DOC for the per-person views and the 60-person limit. DESIGN for the steps and the code. |
| Q9 | Does the flow need a paid licence? | Probably, in Power Automate. Microsoft's [HTTP connectors module](https://learn.microsoft.com/en-us/training/modules/http-connectors/1-introduction) calls it "The Premium HTTP connection". The flow needs that action to call back. In Azure Logic Apps the same definition uses a built-in HTTP action billed per run. | DOC. Confirmed by the team lead at step 2. |

## The chosen path

```
platform-api                         Power Automate flow (one run per Approver)        Teams
------------                         ------------------------------------------        -----
deploy request waits
  for each eligible Approver:
    make a ticket, keep its hash
    POST {recipient, card, ticket} -> When an HTTP request is received
                                       Post adaptive card and wait for a response  ->  Bob's chat with the Flow bot
                                                                                       Bob presses Approve and deploy
                                       (the card turns into "Your answer went to
                                        AI Workflow Builder.")                     <-
  POST /internal/v1/teams/decisions <- HTTP: {ticket, submitActionId, responder,
    checks, then decide()               responseTime}, header X-Wab-Flow-Key
    answer {verdict, answer}        ->  Post message in a chat, the answer's words ->  "Approved by Bob. It goes live once its real test passes."
  the channel gets its card through the Workflows webhook, with Open in AI Workflow Builder only
```

- **Who gets the card.** Each person on the People list who is an Approver and not a party to the version. A party gets no card in their chat. The channel's card has Open in AI Workflow Builder only.
- **Where the callback address lives.** In the flow's own setting, never in the request. Whoever can start the flow can't make it send the flow key somewhere else.
- **Secure inputs and outputs** on the trigger and on the HTTP action keep the ticket and the flow key out of the flow's run history.
- **Timeout.** The flow waits 9 days, longer than a request's expiry of two working days (ADR 0024). A press after the expiry still reaches platform-api, which answers "Nobody answered in time". A press after the flow ended shows Teams' own error and reaches nobody.
- **What the Approver reads after the press.** The card turns into the flow's fixed update message, and the flow then posts platform-api's answer in the same chat. The answer's words come from platform-api, so the page and the card say the same thing.

## The callback route, for DG8

`POST /internal/v1/teams/decisions`. It is not a signed-in route, because the caller is the flow, not a person.

**The ticket.** `secrets.token_urlsafe(32)`, made when platform-api starts the flow for one Approver. platform-api keeps a row keyed by the ticket's SHA-256 with the request, the person, their email and Entra object id, the version's digest, when it was made, and, once used, when and with which verdict. A signed ticket was the first design. It was dropped because refusing a replay needs this row anyway, and a signature then adds a second secret and a parser for text from outside and buys nothing.

**The body from the flow.**

```json
{
  "ticket": "<the ticket>",
  "submitActionId": "approve_and_deploy",
  "responder": {"objectId": "...", "tenantId": "...", "email": "...", "userPrincipalName": "...", "displayName": "..."},
  "responseTime": "2026-12-03T09:20:00Z"
}
```

**The checks, in order.** Each refuses and stops. One table holds every verdict, its status and its words (`harness/callback.py`).

| # | Check | Verdict | Status | What the Approver reads |
|---|---|---|---|---|
| 1 | The `X-Wab-Flow-Key` header equals the flow key (constant-time compare). | `unsigned` | 401 | "AI Workflow Builder couldn’t check this answer. Open it there to decide." |
| 2 | The ticket's hash is in the store. | `unknown_ticket` | 401 | the same |
| 3 | `responder.tenantId` is the team's tenant. | `wrong_tenant` | 403 | the same |
| 4 | The responder is on the People list, by Entra object id when someone has it bound, else by email or user name, only among people with no Entra account bound yet. | `unknown_person` | 403 | "You aren’t on AI Workflow Builder’s People list." |
| 5 | That person is the ticket's person. | `wrong_person` | 403 | "This card was sent to someone else." |
| 6 | The ticket is unused. | `replay` | 409 | the request's state now, and nothing is done |
| 7 | `submitActionId` is `approve_and_deploy`. | `other` | 409 | "Open it in AI Workflow Builder to see where it stands." |
| 8 | The gate decides, with the person and their roles now, the next step, approve, the ticket's digest and the time now. Then the ticket is marked used with the gate's verdict, in the same transaction. | below | | |

What `decide` returns, and the verdict:

| The gate says | Verdict | Status | What the Approver reads |
|---|---|---|---|
| Recorded | `approved` | 200 | "Approved by Bob. It goes live once its real test passes." |
| Already recorded, the same person and verdict | `already` | 200 | "You approved this already." |
| Refused, own work | `own_work` | 403 | "You can’t approve this, because it is your own work." |
| Refused, not an Approver | `not_an_approver` | 403 | "Only an Approver can approve this." |
| Refused, not open, and the request was withdrawn | `withdrawn` | 409 | "Withdrawn before an answer" |
| Refused, not open, and it expired or its time is past | `expired` | 409 | "Nobody answered in time" |
| Refused, not open, and a new version replaced it | `replaced` | 409 | "Changed before an answer" |
| Refused, not open, and someone decided it | `decided` | 409 | "Approved by Carol" or "Declined by Carol" |
| Refused, stale digest | `stale` | 409 | "This version changed. Open it in AI Workflow Builder to see the new one." |
| Anything else, such as no such request | `other` | 409 | "Open it in AI Workflow Builder to see where it stands." |

The words for withdrawn, expired, replaced and decided are the ones the channel card and the page already use (`orchestration/teams.py:251 _decided`), so one source says each state.

**When a ticket is used up.** Only a call that passes checks 1 to 7 uses it, whatever the gate then answers. Checks 3 to 5 leave it unused, so a forged call with the wrong person can't spend Bob's card (`check.sh`, "Bob's own card still works after those calls"). Teams lets a wait-for-response card be sent once (DOC), so a second call with a used ticket is a retry or a forgery. The flow's HTTP action retries when an answer is lost, and the refusal then carries the state's words, so the Approver still reads the truth.

**Who can forge an answer.** Anyone who can read both the flow key and a live ticket. The flow key is in the flow's settings, and the tickets only in the trigger's input, hidden by secure inputs. So the people who can edit the flow in the tenant can forge a press as any Approver they hold a ticket for. That is the same trust ADR 0061 gives the platform's n8n login. The bot path removes it (Paths compared).

**What the log keeps (P3).** The decision row names the person the callback resolved. The ticket row names who was asked in Teams and when. DG8 adds an activity event "decided in Teams" with the person and the first characters of the ticket's hash.

## Paths compared

| | Workflows webhook as today | One flow run per Approver (chosen) | Universal Actions with a bot |
|---|---|---|---|
| Can a press reach our API | No (DOC) | Yes, through the flow's HTTP action | Yes, Teams sends the bot an invoke |
| Who sees Approve and deploy | Nobody | Each eligible Approver, in their own chat | Eligible Approvers in the channel card, through `refresh.userIds`, at most 60 people (DOC) |
| Who the presser is | Nobody | Teams' responder, passed on by the flow | `from.aadObjectId` in a request Microsoft signs |
| Who can forge a press | Nobody | Whoever can edit the flow | Nobody without the bot's secret and Microsoft's signature |
| Other Approvers' cards after one decides | Not relevant | Stay pressable until the flow ends. A press gets "Approved by Bob" | Refresh for everyone |
| Licence | None | Power Automate premium for the HTTP action, or a Logic App | None for Power Automate. Azure Bot's free tier covers Teams |
| What the team lead creates | Nothing new | One flow, a flow key, and a premium licence or a Logic App | An app registration and secret, an Azure Bot, the Teams channel on it, a Teams app package, its approval in the Teams admin centre, and installing it for each Approver and in the team |
| Platform code | None | One outbound post per Approver, one route, one ticket table | The same route's checks, plus Microsoft's token checks, conversation set-up per Approver, sending and updating cards, and the refresh invoke |
| Reaches a private network later (DevNet) | Outbound only | Needs an inbound HTTPS route from Microsoft's cloud | Needs an inbound HTTPS route from Microsoft's cloud |

A fourth path was set aside. The flow would write the answer to a SharePoint list, which is a standard connector, and platform-api would read the list through Microsoft Graph. It avoids the premium licence but needs an app registration with admin consent anyway, and adds polling delay.

## Steps for the team lead

These need the team's tenant, so they are the team lead's (`AGENTS.md`). Use yourself and one teammate as Approvers, never the sponsor. Each step says what it proves. Save what you see as `raw/tenant-<step>.png` or `raw/tenant-<step>.txt` in this folder.

1. **Check that Teams allows the Workflows app.** In the Teams admin centre, open Teams apps, then Manage apps, and find Workflows. Its status must be Allowed. This proves the Flow bot can post in a chat. The connector reference says these actions need it.
2. **Choose where the flow runs.** In make.powerautomate.com, start a new instant cloud flow and add the HTTP action. If the designer marks it Premium and your licence has no premium, pick one of three. Start a Power Automate premium trial for your account, use a developer environment, or build the same three actions as an Azure Logic App (Consumption) in the team's Azure subscription, where HTTP is built in. This proves which host the tenant allows. Tell the team which one, because DG8's ADR names it.
3. **Make a flow key for the try.** Run `openssl rand -base64 32` and keep the value in your password manager. Use it only for this try. DG8 gets a new one in Key Vault as `TEAMS_DECISION_FLOW_KEY`.
4. **Create the trigger.** Add "When an HTTP request is received" and set "Who can trigger the flow" to Anyone. Paste the request body schema from `flow-definition.json` (`triggers.manual.inputs.schema`). In its Settings, turn on Secure inputs and Secure outputs. Save, and copy the trigger's address. The address is a secret, because it carries its own signature.
5. **Add "Post adaptive card and wait for a response"** (Microsoft Teams). Post as Flow bot, in Chat with Flow bot. Recipient is the trigger's `recipient`. Message is the expression `string(triggerBody()?['card'])`. Update message is "Your answer went to AI Workflow Builder.". Should update card is Yes. In Settings, set the timeout to `P9D`.
6. **Add "HTTP".** Method POST. URI is the tunnel's address from step 8 followed by `/internal/v1/teams/decisions`. Headers are `Content-Type: application/json` and `X-Wab-Flow-Key` with the key from step 3. Body is `actions.Send_the_answer.inputs.body` from `flow-definition.json`. In Settings, turn on Secure inputs and Secure outputs, and set the retry policy to exponential, 3 times, `PT5S`. While you type the expressions, check that the expression list offers no `hmac`. That confirms Q4.
7. **Add "Post message in a chat or channel"** (Microsoft Teams). Post as Flow bot, in Chat with Flow bot, to the trigger's `recipient`. Message is the expression `coalesce(body('Send_the_answer')?['answer'], 'AI Workflow Builder couldn’t record your answer. Open it there to decide.')`. Under "Configure run after", tick succeeded, failed and timed out for Send_the_answer. Save. Open "Peek code" on each action and compare its keys with `flow-definition.json`. Write down any key that differs, because DG8 copies the designer's version.
8. **Run the practice stub as the callback.** DG8 isn't deployed, so the stub stands in for platform-api. Write a People file with yourself and the teammate, such as `[{"id":"lead","email":"<your email>","display":"<your name>","operator":true,"approver":true,"oid":null}]` with a second entry for the teammate. Start the stub with `TEAMS_DECISION_FLOW_KEY='<key>' platform-api/.venv/bin/python docs/evidence/prototypes/p12-teams-approve-and-deploy/harness/stub.py 8123 --people people.json --tenant <your tenant id>`. It listens on `127.0.0.1:8123`, so open a temporary HTTPS tunnel to it, such as a cloudflared quick tunnel.
9. **Send yourself a card.** Run `curl -s -X POST localhost:8123/platform/start-body -H 'Content-Type: application/json' -d '{"to":"<your email>","name":"Close stale GitLab issues","parties":["<teammate id>"]}' > start.json`, then `curl -X POST '<trigger address>' -H 'Content-Type: application/json' -d @start.json`. This proves that the card arrives in your own chat with the Flow bot, with Approve and deploy and Open in AI Workflow Builder, and that Teams draws the card's rich text at version 1.4. Save a screenshot.
10. **Press Approve and deploy.** This proves four things. The card turns into the update message. The chat then shows "Approved by <your name>. It goes live once its real test passes.". The stub's `GET localhost:8123/log` shows `verdict=approved` with your id. The run history of Post_card_and_wait shows `responder.objectId`, `responder.tenantId`, `responder.email`, `responder.userPrincipalName`, and `submitActionId` with the value `approve_and_deploy`. To read them, turn off Secure outputs for that one run, then turn it back on. Save the field names.
11. **Try what only Teams can show.** Press the same card again, and expect Teams to refuse a second submit. Send a card to the teammate, have them forward it to you, and press the forwarded copy. Expect Teams to refuse, or the stub to log `wrong_person`. Post the Submit card from `raw/l2-submit.txt` to a test channel through the webhook check flow in `infra/README.md` (Secrets) and press it. Expect the error Q1 quotes.
12. **Time five presses.** Send and press five cards. The stub's log prints `press_to_arrival_ms` for each, which is the stub's arrival time minus Teams' `responseTime`. DG8's tenant budget is 10 seconds at p95.
13. **Clean up.** Turn the flow off, stop the stub and the tunnel, and throw away the flow key from step 3.

## Round trip

The metric is the time from the press to the recorded decision. The tenant leg, from Teams through the flow to platform-api, is not measured, because nothing ran in the tenant.

| Probe | What it times | n | p50 | p95 | max |
|---|---|---|---|---|---|
| Practice copy (`harness/perf_stub.sh`, `raw/perf-stub.txt`) | The practice flow's press, over local HTTP to the callback, `check()` and trunk's `approvals.decide`, until the request shows Bob's decision | 20 | 2.6 ms | 3.2 ms | 3.3 ms |
| Lab, Teams press (`harness/lab_test.py`, `raw/perf-lab.txt`) | The prototype route in platform-api's own app with the real `SetUpApprovals.decide`, until a `SELECT` sees the decision row | 20 | 7.6 ms | 26.3 ms | 127.1 ms |
| Lab, trunk's baseline (same file) | Trunk's approval page route, `POST /api/v1/setup-approvals/{id}/decisions` as Bob, until a `SELECT` sees the row | 20 | 31.2 ms | 50.7 ms | 152.6 ms |

- The two lab probes ran as 20 interleaved pairs, taking turns going first, on a throwaway PostgreSQL, at a load average of 35 on 16 cores. The first call of each probe is the slow, cold one.
- **Why the Teams press is faster than the page in the lab.** This is inferred from the code, not profiled. The page goes through `builder/drafted_workflows.py:1443 DraftedWorkflows.decide`, which first checks whether the draft is held (`_held_now`) and builds the page's view after the gate. The prototype route calls `SetUpApprovals.decide` directly and skips both. DG8's route must go through the same entry point as the page (What DG8 must change, item 6), so expect it to cost about what the page costs.
- Three earlier runs of the lab probe, at load averages of 32 to 61, gave Teams p95s of 8.1, 44.2 and 135.5 ms and page p95s of 25.8, 147.0 and 61.4 ms. At a load average near 60, both probes had single stalls of 2.6 to 3.0 seconds, once in the same pair, and none at 32 or 35. Other sessions shared the machine's CPU, so the stalls point at the machine, not at either path. They were not profiled.
- **Against the budgets.** DG8's practice budget, 2 seconds at p95, holds with room. The practice copy's p95 is 3.2 ms, and the worst lab p95 in four runs is 135.5 ms. The tenant budget, 10 seconds at p95, stays unproven until the team lead runs steps 10 and 12. Trunk has no Teams decision, so the page's p95 of 50.7 ms is trunk's side.

## What DG8 must change

DG8's plan section assumes "a signed callback route". These are the changes the spike found, roughly in DG8's own file order.

1. **An ADR first.** The flow, or a Logic App, is an external service in the team's tenant, and the callback is a new way into the approval gate. `AGENTS.md` asks for an ADR before such code lands. ADR 0061 says the Teams card decides, but not through what, nor who can then forge a press. Amend ADR 0036 or write a new ADR naming the host the team lead chose in step 2, the flow key, the ticket, and the trust in whoever can edit the flow.
2. **`orchestration/teams.py`.** Add `Submit` (`Action.Submit`, `id` `approve_and_deploy`, `title` "Approve and deploy") beside `OpenUrl`, and let `AdaptiveCard.actions` hold either, by `type`. Add `deploy_card(notice, may_decide)`. The channel copy passes `may_decide=False`. Keep untrusted text in `TextRun` through `inert`, as `harness/cards.py` does. Regenerate `contracts/openapi.json` and the fixtures, so the Portal's `CardSubmit` type exists.
3. **A per-Approver delivery, beside the channel's webhook.** A new adapter posts `{recipient, card, ticket}` to `TEAMS_DECISION_FLOW_URL` once for each eligible Approver. Make it one job per pair of request and person, keyed by our own request id and the person, so a retried announce never posts Bob twice and never makes a second live ticket for him (unique on request and person). The channel keeps `TeamsWorkflowsWebhook` with Open in AI Workflow Builder only. With `TEAMS_DECISION_FLOW_URL` unset, nobody gets a chat card, and the channel card says to open the page. Nothing pretends to work (principle 5).
4. **A ticket table.** A migration for `orchestration.teams_tickets`: the ticket's SHA-256 as the key, the request, the person, their email and object id, the digest, made at, used at, and the verdict. Store no ticket in clear.
5. **`orchestration/teams_decisions_http.py`.** `POST /internal/v1/teams/decisions` with the checks in the order above, the body size guard every route has, and the verdict table as one `Mapping`, not a chain of `if`s. The email match covers only a person with no Entra account bound yet, as sign-in's `bind` does. A wider match let another Entra account with Bob's email pass as Bob, and a `check.sh` case now refuses it.
6. **The same entry point as the page, in one transaction.** The route must call the function the deploy approval page's Approve calls, not the gate below it. On trunk the page goes through `DraftedWorkflows.decide`, which checks whether the draft is held before the gate. The prototype skipped that, so a Teams press could approve what the page would hold. DG4's deploy approval will have its own page entry point, and DG8 calls that one. Marking the ticket used and recording the decision happen in one transaction. The stub and the lab do them one after the other, and a concurrent press was not tested.
7. **`platform_api/settings.py`.** `TEAMS_DECISION_FLOW_URL` (secret), `TEAMS_DECISION_FLOW_KEY` (secret) and `TEAMS_TENANT_ID`. No ticket key, since tickets are not signed. Key Vault and Terraform names are the team lead's (infra).
8. **`deploy/compose.yaml`, the practice copy.** The practice stub plays the flow. Approve and deploy in the practice panel builds the same body the flow sends, with the signed-in person as the responder, and posts it with a practice flow key to platform-api's own route. So the practice copy runs the same checks as the tenant, and the plan's lanes 4 to 8 test the real route.
9. **Words.** The new ones go to the team lead to confirm: "Your answer went to AI Workflow Builder.", "Approved by Bob. It goes live once its real test passes.", "You approved this already.", "You aren’t on AI Workflow Builder’s People list.", "This card was sent to someone else.", "You can’t approve this, because it is your own work.", "Only an Approver can approve this.", "This version changed. Open it in AI Workflow Builder to see the new one.", "AI Workflow Builder couldn’t check this answer. Open it there to decide.", "AI Workflow Builder couldn’t record your answer. Open it there to decide." and "Open it in AI Workflow Builder to see where it stands.". The rest reuse `_decided`. The sketch README's "Approved by Bob, and deployed to live" stays the draft card's words once the deploy finished, and the channel's outcome card.
10. **Tests.** `test_teams_decisions.py` covers each row of both tables, a second Approver pressing after the first (`decided`), a forged wrong-person call that leaves the real card usable, and two presses at once. `tests/invariants/test_no_self_approval.py` adds the Teams route to its decision routes (P4). `test_actions_logged.py` adds a row for a decision in Teams (P3).
11. **The plan's own words.** DG8's "The callback checks the signature" becomes "checks the flow key and the ticket", and lane 6's "bad signature" becomes "a wrong flow key, and a ticket the platform never made". The budgets stand.

## Safety properties

- **P4, an Approver never approves their own deploy.** The callback never decides by itself. It resolves the person and calls the gate, which refuses a party as own work and an Operator who isn't an Approver (STUB and LAB). A party gets no chat card in the first place. Checked by `check.sh` cases `party` and `not an approver`, and by the lab's own-work and not-an-Approver tests.
- **P3, every action is logged with who did it.** The decision row names the resolved person, as on the page (LAB, the row's `by` is `bob`). The ticket row names who was asked in Teams.
- **P1, P2 and P5** are not touched. The callback records a decision only. The deploy that follows is DG4's.

## Open points

- **Which host.** Power Automate with a premium licence, or an Azure Logic App. The team lead decides at step 2, and DG8's ADR names it.
- **The responder's field names** come from community-posted run outputs, not from Microsoft's connector reference, which calls the outputs dynamic. Step 10 confirms them.
- **The designer's parameter keys** in `flow-definition.json` (`body/body/recipient/to` and the like) are written as exported flows show them. Step 7 compares them with "Peek code".
- **Stale buttons.** After Bob approves, Dan's chat card still shows Approve and deploy until the flow ends. Dan's press answers "Approved by Bob". The bot path would refresh it.
- **Flow bot limits.** Microsoft lists 25 Flow bot calls per connection in 5 minutes (DOC). Each deploy request costs one post per eligible Approver and one answer per press. With three Approvers that is about four deploy requests in 5 minutes. Enough for this team. A larger team needs the bot path or several connections.
- **DevNet.** Both paths need an inbound HTTPS route from Microsoft's cloud to platform-api. Inside DevNet that may not exist. Ask NCS with the other DevNet questions.
