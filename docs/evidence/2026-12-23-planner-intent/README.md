# Planner intent and recovery on desktop

23 December 2026 · Local review of changes based on `16437410`

The original request was “book me a meeting room for friday”. The response now says
“I can’t reserve a room from this chat. For Friday, check your usual booking system
or ask whoever manages meeting rooms.” The optional button says “Request this
feature”. No booking connection is implied.

[Decision](../../adr/0085-the-planner-distinguishes-a-single-action-from-a-workflow.md) ·
[Product comparison and follow-up plan](../../handover/planner-conversation-quality.md)

## What was tested

The test app ran the production Portal build in Chrome at 1440 × 900 with
Singapore time, the Platform API, the agent runtime, a temporary PostgreSQL
database and isolated practice systems. The live model checks used the existing
Qwen configuration. The controlled integration checks used the repository's
test model. During model checks the browser blocked external requests and every write
except the Planner answer endpoint. The feature form submission in Playwright was
intercepted locally. No Teams message, Jira change, Confluence write, booking
or deployment was made.

| Check | Evidence |
|---|---|
| Direct intent | Both Planner modes answer a single room request without a model call. A weekday can be a date. “Every Monday” is a schedule. A manual request stays manual. [Intent tests](../../../agent-runtime/tests/test_immediate_requests.py) |
| A question between instructions | The server keeps the booking while the person asks whether it can repeat. Only the following instruction starts a draft. The controlled test reads the final state, checks the task and missing information, and verifies deployment is unavailable. [Integration test](../../../e2e/tests/test_drafted_workflow.py) |
| Concise replies | A reply or verification failure keeps the reviewed fallback. The guard still rejects invented actions. The Planner only offers an example when it matches the subject, role and available capabilities. [Reply tests](../../../agent-runtime/tests/test_free_reply.py) and [guard tests](../../../agent-runtime/tests/test_reply_guard.py) |
| Feature request | Unknown requests have no inferred Jira system. Real ticket evidence still identifies Jira. The intercepted form carries the user's request as the capability. Opening the form sends nothing. [Desktop tests](../../../portal/e2e/live/28-planner-conversation.live.ts) |
| Work in progress | A whole-task refusal is suppressed on the way to drafting. Specific exclusions are retained. A lost status response offers “Check again” and only repeats the read. “Edit request” restores words without submitting or replacing existing text. [Handoff tests](../../../platform-api/tests/test_planner_drafting.py) and [card tests](../../../portal/src/screens/drafted/DraftedCard.test.tsx) |
| Failure | A model timeout, drafting time limit, interrupted draft or service outage has a specific message. Failed edits preserve the prior working draft. A failure without details tells the user what to include. [Draft tests](../../../platform-api/tests/test_drafted_workflows.py) |
| Evaluation | The local replay of `cant-01` and `cant-18` produced the text and button. The `room-workflow` control was pending. A wrong handoff fails the gate even when the underlying answer type is allowed. The judge gets no internal type or progress title. [Route tests](../../../agent-runtime/tests/test_eval_reply.py) and [judge tests](../../../agent-runtime/tests/test_eval_judge.py) |

## What the timings mean

The [previous CI run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51207391258)
recorded the progress heading as the answer and received three scores of
1 out of 5 for this case. That result cannot establish the quality of the
eventual draft. The previous three local desktop observations of the original
question took around 19.5, 8.7 and 8.9 seconds to get a response. During this
change, the first three desktop replays returned responses in 582, 628 and
466 ms. Runtime logs reported zero model calls for all three.

The samples above measure Enter to the HTTP response. They are small local
observations and do not establish a service level. The two 30-chat samples
below include displaying the result. The runtime logs for the final sample
showed zero model calls for the warm-up and all 30 measured turns.

| Task | Result on this desktop |
|---|---|
| [Single request](one-off.png) | [First 30 fresh chats](one-off-timing.json) after one warm-up. Median 197.5 ms, p95 394 ms and range 106–500 ms from Enter to the second animation frame with the answer and button. |
| Repeat on the final build | [Another 30 fresh chats](one-off-final.json) while the runtime suite ran. Median 308.5 ms, p95 642 ms and range 168–972 ms. Across the two samples all 60 gave the expected text with no draft request. |
| Other phrasing | Six alternatives included a desk, a conference room with a time, “Do you support booking meeting rooms?” and a two-sentence request. All returned replies. Enter to the HTTP response took 239–440 ms in the first pass and 123–320 ms in the second. |
| [Recurring task](booking-system.png) | After the single request, the user asked “Can you do that every week?” and then said “Actually, every Monday”. The answer asked which booking system to use. [Edit request](edit-request.png) restored “Book a meeting room every Monday”. The date from the first message was gone. The three turns and the missing-detail check needed zero model calls. |
| Permission | An Approver without the Operator role got a description of the limit and a suggestion to ask an Operator. No draft started. |

During this work one [intermediate build timed out](draft-timeout.png)
after about 138 seconds on the recurring request. The resulting card offered
a way to recover. The current build recognises a booking task with a missing
system before spending time on a model. A named system, another task step or a
restriction still goes through the full drafting checks.

Chrome also spent about two seconds waiting to read a result that was ready.
The first follow-up status check now runs after 400 ms. Later checks and
approval and deployment polling keep their usual interval. All checks only
read status. [Three new browser sessions per version](recurring-timing.json)
measured 2.270, 2.265 and 2.201 seconds before this change and 0.821, 1.725
and 0.602 seconds afterwards. This measures the third Enter to the visible
question and edit button. The machine was running other tests too. These
small samples describe local behaviour and cannot predict provider latency.
In a subsequent run during the runtime tests, the first check was too early.
The final status arrived about 2.64 seconds after Enter on the third read.

## A fast follow-up used to lose Enter

A saved-draft browser test timed out twice at different points. In a separate
reproduction, Chrome delivered the new text while the box was editable. Home
made it read-only 50 ms later as the address caught up with an earlier card.
Enter landed 27 ms into that lock. No change request went out. The temporary
“Opening your draft…” status exposed the same problem even if a test didn't
type in the affected frame. It occurred with motion reduced as well.

Home now remembers the card throughout the address change. Clearing the
address leaves the box alone. Opening a genuine link still holds the first
question until the correct card arrives. The [browser regression](../../../portal/e2e/live/27-chat-drafted-card.live.ts)
observes temporary status messages, and [unit tests](../../../portal/src/screens/home/reopen.test.ts)
cover a late address, an intervening reply and a fresh link. The retry test
checks both the revision and the request key. After the change, 20 consecutive replays passed in desktop Chrome. Ten used
normal motion, six used reduced motion and four used a longer transition.
The application tests kept their original time limits.

## Beyond reservations

“Please call a taxi for me right now” exposed a different problem. When
the safety check rejected generated text, the [earlier fallback](one-time-before.png)
repeated the request and asked which app to use. The new fallback gives a
direct next step for a single immediate action. It applies only when the
whole message is accounted for and there is no specific system or restriction
to explain. It keeps the existing checks on generated answers.
The [four failure cases](../../../agent-runtime/tests/test_free_reply.py)
cover a writer outage and a rejection by the verifier for two different
kinds of requests. The [final live replay](one-time-after.png) showed “I can’t
do that from this chat. Try the app you normally use or contact the service
directly.” The runtime recorded `claims_unbuilt` in both runs. This confirms
the check still ran. The live model needed two calls on the final replay.

## Regression and limits

* All 10,869 Linux runtime tests passed with 13 dependency warnings. An earlier
  run alongside the app and browser tests missed one timing threshold. One
  input in the unchanged [masking test](../../../agent-runtime/tests/test_masking.py)
  took 122 ms against a 100 ms limit. All 1,737 tests in that file passed
  separately, followed by the full suite with the same limit and image.
* The Planner and drafting API run passed 230 tests. A separate overlapping API run
  covering contracts, the runtime client, drafting and conversation state
  passed 650. The two end-to-end scenarios passed against local PostgreSQL
  and practice services. Cosmos DB and production deployments were outside
  this review.
* All 4,107 Portal tests passed in 222 files. On a previous run alongside
  browser tests, both checks in the wording scan exceeded five seconds.
  The separate rerun passed with the original limits. The final Chrome run
  passed 55 of 55 across the retry, draft, conversation and card suites.
* The production build passed with the existing warning about output chunks
  over 500 kB. Type checks and lint passed for the changes.
* The isolated Windows service-start test originally failed with
  `WinError 10106`. The test now gives its child process the Windows
  `SystemRoot` value needed to initialise networking. It passed, including
  in the checkout run of 212 tests covering the six cases missing from the
  initial Linux test image.
* The live model and the offline checks answer different questions. The
  external CI judge was not rerun. A service with no configured model
  still shows Home's connection setup screen. An unfamiliar request
  can still need a model call. In a separate “Please call a taxi for me right
  now” trial the reading timed out after 12.8 seconds and the app offered
  “Try again” and “Change it first”. No taxi was requested.
* The red GitHub banner on the screenshots refers to the disposable practice
  connection. It was kept separate from the real integrations. Phone views
  were outside this desktop review.
