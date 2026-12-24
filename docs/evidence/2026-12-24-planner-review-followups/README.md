# Planner follow-ups during review

These checks cover the optional Planner review flow together with the [ordinary conversation changes](../2026-12-24-planner-context/README.md). [PR 662](https://github.com/qj1e7/ai-agent-workflow-builder/pull/662) landed on main as `9a634968`. Its files matched the version at `e4033861` used to check the changes here. The first 27 desktop turns used the review feature at `4363f2dd` plus the conversation changes through `490b97bf`. The later changes from PR 662 were documentation and Platform API tests. We included them in the combined test run. The rollout controls stayed in place. On desktop, the control reads **Chat + plan** while the Planner still needs details. It changes to **Chat + review** when the plan is ready. The short revision numbers for intermediate checks refer to local builds. The handoff contains their combined result.

A clean source merge and passing unit tests initially hid three broken conversations. Asking about a Teams post, correcting the day and applying a relative time could all follow the review path before they reached the ordinary card reader. We reproduced the problem with the services together, then tested the same requests with review enabled and disabled.

## What changed

| Conversation | Result |
|---|---|
| “Will you post to Teams?” during a manual Jira request | The answer respects the restriction already on the plan. The reply sends nothing and cannot grant an exception. |
| “Could it run 15 minutes earlier?” | The [preview](preview.png) offers 08:45. Monday at 09:00 remains the current schedule. |
| “Use that schedule.” | The latest valid preview in this conversation can be applied once. Selecting it produces a new review and clears the earlier notice choice. A repeat asks for the intended time. |
| “Remind me what we decided.” | The [recap](recap.png) retains Weekly review, MOCK, Monday at 08:45, the approval request and the restriction on Teams posts. |
| “Who approves this? Move it 15 minutes earlier.” | The [same reply](approval.png) covers the approval question and the checked time change. The Teams notice stays blocked. |
| “Move it half an hour earlier.” followed by “Friday, not Monday.” | The [reminder](reminder.png) confirms Friday at 08:30 and asks for the missing ticket title. A stale reference to 09:00 in between leaves 08:30 intact. |

The [four desktop conversations](conversations.json) record 27 turns in Chrome at 1440 by 900. Each step includes the visible question and answer, day, time, revision, any preview and whether the review was open. The examples omit identifiers. The checks compared the underlying IDs while running. All 27 turns passed without browser errors, external writes or unexpected requests. The first three conversations cover 19 turns. The final eight cover the combined question below.

## When a person asks two things

“Who approves this, and could it run 15 minutes earlier?” used to lose one part of the question. The [new answer](question.png) explains the approval step and previews 08:45 alongside 09:00. The active time and revision stay unchanged. A separate, direct correction such as “Move it 15 minutes earlier” after an approval question can change the review. The ordinary card offers a choice first.

In both Planner modes a test exposed another problem. “Who approves it? Move it to Friday and post to Teams.” took the edit path even though it included another action. The [corrected response](blocked.png) keeps Monday at 09:00, removes the earlier suggestion and leaves the question about a Teams notice open. A later “Use that schedule” asks for the intended time. Only a fresh offer and its selection advanced the test review from revision 1 to 2. No one allowed the notice.

During development, a new helper hid the routine that answers a pending approval question. Three regression cases failed, including “Yes, every weekday at 9 am.” We separated the two routines. All 347 targeted checks then passed, including those three.

## When the runtime is offline

While the runtime was starting, the Platform API logged a connection error at 01:33:59 UTC. The reply used HTTP 200 with the answer type `offline`. We then repeated the interruption deliberately by stopping only the test runtime. The [offline reply](offline.png) said nothing was saved, started or sent. Once the health check passed, we selected **Try again**. The [result](retried.png) showed Monday at 09:00 and still asked for permission to send the approval notice.

The [two requests](recovery.json) used the same words and chat. The returned plan was at revision 1, with the notice disabled. Only the two Planner calls were submitted. This check counts the first reply as an interruption even though its HTTP status indicated success.

## What a preview can do

A preview can propose one day and time. The runtime checks the request against the current plan. The Platform API checks the current revision and the review it belongs to. The browser uses the existing schedule choice action. A choice does not authorize a notice, create a ticket or make a workflow live. The only new wire data is an optional schedule preview. This compatibility change adds no table or approval permission.

Stale, cancelled, unrelated or unavailable suggestions cannot be applied by typing “Use that schedule.” A lost response gets the same payload and key on retry. The browser check dropped the first response after the service handled it. The saved plan advanced one revision. The old choice disappeared. The original Teams exception stayed cleared.

## Questions that sound like choices

A follow-up check used no model responses. “Will you post to Teams” fell through to the model when we left off the question mark. “Please apply the proposed schedule” worked through the review button code but fell through in ordinary chat. In the review path, repeating it without an active offer could register an unresolved instruction. We now use the same question and schedule phrases in both runtime paths.

[Three desktop conversations](follow-ups.json) cover the revised behavior and the earlier result on resume. They add 30 steps, including **Resume planning**. The first five were about Teams, the next 13 used the ordinary card, and the last 12 used review. All used Chrome on the practice services. We blocked requests to outside services.

- Four variations on the Teams question returned the same answer. Until the person chooses a Jira search, the Planner explains why it cannot offer a notice exception.
- “Can we run this on Monday instead of Friday?” checked Friday against the card before offering Monday. [“The first one?”](choice-question.png) asked for clarification. The same happened when the person repeated the exact proposed time with a question mark.
- [“No, keep the current schedule”](declined.png) removed the choice. The next “Please apply the proposed schedule” had no effect. Only a new preview and an explicit selection changed Friday to Monday. The Jira action and approval requirement stayed the same.
- In review, “Can we run this on Friday instead of Tuesday?” identified a stale day. The actual plan still said Monday. A fresh comparison with Monday offered Friday. Only the explicit selection changed the review from revision 1 to revision 2. No chat reply changed the permission to send a notice.

The focused tests first found 14 failures on the ordinary path and four in the review tests. After the fixes all 102 passed. A larger run of 1,365 Planner tests passed on the combined runtime at `3ec7312a`. These counts overlap.

## What comes back after a reload

The [original screen](resume-before.png) asked for permission to send a Teams notice immediately after **Resume planning**. The server had the plan, but returned an empty message. The person had to open another view to check the action and time. The [updated screen](resume-after.png) shows the checked Kubernetes repository, Jira project, Friday at 09:00, the request for approval and the restriction on Teams.

Reloading sent no planning request. Choosing **Resume planning** sent one refresh for the current conversation. It kept the plan at revision 2, left the Teams box clear and showed no old suggestion. A separate test proposed Friday without selecting it. After reload, the resumed message showed the original Monday and omitted Friday. The [API test](../../../platform-api/tests/test_discovery_http.py) also checks a repeat request and a case where the person already permitted the notice for that plan.

The server builds the recap from the stored plan and current checks. If a detail still needs checking, the reply describes only what is known. The chat transcript is not restored. Resuming a plan creates no draft, workflow or ticket. It sends no Teams message.

## When several requests need approval

[PR 663](https://github.com/qj1e7/ai-agent-workflow-builder/pull/663) added two browser test changes on main at `ba7ee036`. Both are in the base for these follow-ups. The test for a decline shows just one request on Home so that it can check that card. We also opened the full queue with no response filtering.

With two requests in the practice system, Bob opened Carol’s older request while Alice’s was still waiting. Selecting a reason sent no decision. Confirming **Decline** sent one decision for Carol’s request. The server kept Alice’s approval steps unchanged. We reopened Alice’s card and checked the requester, status and available action.

With four requests, we asked “What waits for me?” from the same role. Three cards appeared. Declining the first one left it in the conversation as a record. The [earlier answer](queue-before.png) lost the link to the fourth request, offered no primary action and still said the displayed requests needed approval. It subtracted all three cards from the three remaining requests, even though one card had a decision.

The [corrected answer](queue-after.png) counts the current requests. It uses the approval ID when available so a different request for the same run can still be reached. **View all 3 requests** opens [the list](queue-list.png). We opened it with Enter and checked [the fourth request](queue-detail.png) against its server ID. Only the initial decline sent a decision. The other three requests stayed pending.

Each card in a group now names the workflow and requester. That text also describes its button to a screen reader. The first open request has the primary **Review and decide** button. On a [1280 by 720 desktop](queue-short.png) the first layout put part of that button behind the message box. The final layout uses the space to the left of the button for the workflow and requester. At both desktop sizes the queue button and the next review button were fully visible. We checked the top and bottom of each control for overlap. The accessibility scan found no violations in either queue state.

The [observations](approval-queue.json) include the before and after counts, the two-request check and control positions. We repeated the four-request scenario with new synthetic requests, so the names and IDs differ between captures. The first two-request attempt followed a test that deliberately disconnected the practice model. We reconnected the mock. We also corrected the test to pick a decline reason offered for that kind of request. Neither attempt submitted a decision.

The [card tests](../../../portal/src/screens/home/ApprovalCards.test.tsx) cover a hidden fourth request, a later request on the same run and a partial page. The [conversation tests](../../../portal/src/screens/home/AnswerCards.test.tsx) also check the lead sentence after a decision, button descriptions and a requester whose earlier request is no longer waiting. There are no changes to eligibility, approval policy or the endpoint that records decisions.

## When another approver acts first

The [desktop tests](../../../portal/e2e/live/31-planner-approvals.live.ts) use four synthetic requests and a simulated clock. The queue refresh after 15 seconds was enough to update the count. The old card still said “Needs your approval” and offered **Review and decide** for at least another 18 seconds. Both the remote decision and failure tests reproduced that stale button on the old bundle.

The card now checks the specific request once when it disappears from the queue. This matters because an item can also move to a different page. The tests cover a confirmed decline, an HTTP 503 during the check followed by **Try again**, and a request that is still open on another page. When confirmation fails, the card hides the stale action and gives no verdict. In both successful cases a second queue refresh made no extra request for the approval. The tests intercepted the API and recorded no decisions. They complement the practice service checks above.

We then used [two independent Chrome sessions](approval-queue.json) for the same practice Approver with four new requests. Both sessions used the running services and the real clock. The second sent one decline. The first sent no decision, reread only that approval and displayed the result 13.069 seconds after the confirmation click. This is a single observation within the Home refresh interval. Refresh time will vary. The three other approvals were unchanged. We used Enter to open the full queue and checked the fourth request at its own ID. The controls were visible at both desktop sizes. No browser request left the practice environment.

The two-session run produced 239 Portal log lines, 443 Platform API lines and 61 runtime lines. There were three setup warnings and no HTTP 5xx responses, logged errors or tracebacks. The internal Ask route can return HTTP 409 during setup because a test stops at the approval step. The [call service](../../../platform-api/src/platform_api/orchestration/n8n_call_service.py) and [test outcome](../../../platform-api/src/platform_api/orchestration/n8n_calls.py) define this behavior.

## Verification

| Check | Evidence |
|---|---|
| Runtime | All 11,655 runtime tests passed in 495.74 seconds at `56b7a468`, with 13 dependency warnings. Under concurrent load, one trace timing check took 214 ms against a 100 ms limit and the two-port service test did not start in time. All 2,303 checks in the affected files and follow-up reader tests passed in isolation. The limits were unchanged. The isolated test image included the branch’s contract fixtures, CI configuration and local test services. |
| Planner comparison | All 30 scripted pairs, 35 additional phrasings and 3,600 schedule checks passed. The configured Qwen comparison in the [ordinary report](../2026-12-24-planner-context/README.md) compared the standard and experimental readers on synthetic inputs. |
| Platform API | All 508 selected tests passed in 142.04 seconds against an isolated database at `7b8852b0`, including the app, database, live change paths and discovery suites. One earlier run under load passed 507 checks and timed out after 60 seconds loading the Uvicorn logging test in a child process. The repeat used the original timeout. A separate run of 62 review tests covered stale revisions, side answers and preserving the saved review. The runs overlap. They did not use Cosmos DB. |
| Service boundaries | All 17 checks passed with the practice model at `3ec7312a`. All passed again at `74dd2d95` after the change to the resume message. The checks included seven corrections and previews, four conversations about drafts and six card flows. |
| Portal | Vitest passed 4,185 checks in 224 files in 139.35 seconds at `fe865859`. All 175 checks in the four focused files passed separately. TypeScript, lint on the changed files and the production build passed. Vite reported the existing large-bundle warning, 1,036.39 kB before compression and 336.06 kB with gzip. |
| Desktop | All nine selected desktop scenarios in [suite 30](../../../portal/e2e/live/30-planner-discovery.live.ts) passed. The schedule preview had zero automated WCAG 2.2 AA violations. All 67 Planner scenarios in suites 26 through 29 passed. A temporary development checkout had blocked a font loaded through a directory link. The production build packaged the font and served it without that error. |
| Approvals | All five Approver role checks, five decision and threshold checks, and three queue and recovery tests passed. All 13 checks in the desktop design suite passed. Together with the 67 ordinary and nine review scenarios, that is 102 distinct passing tests on the final production build. The separate practice sessions above are outside that count. |
| Contracts | The 476 generated artifacts matched after updating [the agent contract](../../../contracts/agent-api.schema.json) and [the public API contract](../../../contracts/openapi.json). |

## What the logs showed

These runs used a separate database and local service doubles on a network isolated from the real connections. We changed no real connection settings. Three recurring setup warnings concerned Act as, the daily self-test waiting for its first result and n8n reconciliation removing an unrecognized practice key.

| Test window on 24 December, UTC | Observations |
|---|---|
| First desktop checks from 00:49:34 | [Practice Jira](../../../platform-api/src/platform_api/practice_jira/http.py) returned 24 expected HTTP 503 responses during the [outage tests](../../../portal/e2e/live/design-rules.spec.ts). Of those, 22 were project list requests and two were account checks. There were no other HTTP 5xx responses or tracebacks. The API also logged two pairs of warnings for the separate runtime interruptions at 01:33:59 and 01:36:02. |
| Resume checks from 02:43:20 | We checked 470 Portal, 519 Platform API and 284 runtime lines. We saw the three setup warnings and no HTTP 5xx responses, logged errors or tracebacks. |
| Two and four requests | We read 118 lines from the last Portal container, 2,076 from the Platform API and 873 from the runtime. We saw the three setup warnings and no HTTP 5xx responses, logged errors or tracebacks. |
| Earlier run of the 13 design tests with approval requests | The only HTTP 5xx responses came from the practice Jira outage. They covered 124 searches, 22 requests for projects and two account checks. The Platform API logged 41 warnings about the outage plus the three setup warnings. |
| Final role, approval, review and design checks | We read 2,192 Portal, 2,901 Platform API and 435 runtime lines. There were no logged errors or tracebacks. All 150 HTTP 5xx responses came from practice Jira, with 124 searches, 23 requests for projects and three account checks. There were 41 warnings about the outage plus the three setup warnings. |

The [watchlist](../../../platform-api/src/platform_api/orchestration/watch_store.py) checks whether tickets are done. The [Jira adapter](../../../platform-api/src/platform_api/orchestration/jira_rest.py) permits up to three attempts for reads on HTTP 503. The design tests visit multiple pages and switch the practice service off twice. Measure retries for a single user before changing that policy.

## Rollout

Follow [the peer review notes](../2026-12-24-planner-review/README.md) for the review feature. Builder migrations `0077` and `0078` must be present before starting the Platform API from the combined version on main, even if Chat + review is off for an account. The follow-up fixes add no migration. Keep the current approval policy and reader settings. No deployment or live approval was part of these checks.
