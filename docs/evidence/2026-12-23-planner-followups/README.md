# Planner follow-up checks on 23–24 December 2026

The Planner kept the original request in all 60 measured “Outlook”
replies. The [merged reference](https://github.com/qj1e7/ai-agent-workflow-builder/pull/660)
lost it in all 60. Keep the current reader. The experimental interpretation
in the second trial was slower and missed important details.

## Desktop conversation

We checked the [16-turn exchange](conversation.json) in Chrome with the
practice model. It ended with one draft on its first revision and no browser
errors.

| Turn | What the person saw |
|---|---|
| “Book a meeting room for 8 people on Friday at 9am” | A direct explanation of the limit and where to book. |
| “Actually, Monday” | Monday replaced Friday. The request stayed a single booking. |
| “Can you do that every week?” | An answer about access. No draft started. |
| “Make it every Monday” | One draft asked for the booking system. It kept eight people and 9am. |
| “I don’t know” | [Help finding the system name](help.png) and a way to cancel. |
| “Outlook” | [The old reply](outlook-before.png) discussed reading Outlook. [The new reply](outlook-after.png) explained the sign-in limit, kept the request and offered **Edit request**. |
| “Who approves it” | The Planner answered the side question and retained the original task. |
| “No Outlook”, then “Outlook or Google Calendar” | It left Outlook unselected and asked the person to choose one of the two alternatives. |
| “We use Skedda”, then “Actually, Google Calendar” | It reported that it could not verify access. [The edit button](correction.png) remained beside the current reply. |
| “No, only this time”, then “Never mind” | A clarification followed by cancellation. The saved draft was unchanged. |
| “Outlook” after cancellation | The Planner asked what the person wanted to do with Outlook. It carried over no reservation. |

This covers an outstanding booking question in the same active chat. No
provider was granted access. No room was booked. A reply to an expired,
cancelled, replaced or reopened question cannot edit the original task.
The [API checks](../../../platform-api/tests/test_booking_follow_up.py)
also cover overlapping replies, another person, a newer revision and a
connection name that answers a different question.

A different chat asked the Planner to watch LangGraph releases every Monday
at 9am and propose a Jira ticket for new releases. After “Who approves it?”
and “Move it to Tuesday”, [the card](tuesday.png) kept 9am Singapore time,
the repository, the MOCK project and the approval step. Only the day changed.

All screenshots use a practice account in an isolated desktop environment.
The GitHub attention banner reflects the practice connection state. We sent
no Teams messages, created no Jira tickets and made no changes to Confluence,
approvals or live deployments.

## Comparable desktop timings

We ran the [same script](../../../portal/e2e/measure-planner.ts) in headless
Chrome at 1440 × 900 with Singapore time. Each build started with a fresh
practice stack and the same test model. After one warmup we measured 60 new
chats per build, changing the party size each time. The script times Enter
to the second animation frame after the expected text appears. It checks the
answer type, draft identity, revision and original details on the new build.

All times are in milliseconds. The 95th percentile for all four responses
on this build was below the one-second target for a warm local desktop.

| Turn | Reference median | Current median | Reference p95 | Current p95 |
|---|---:|---:|---:|---:|
| Single room request | 242.5 | 162 | 631 | 459 |
| Question about repeating it | 213.5 | 138 | 480 | 301 |
| Recurring request to visible booking question | 706.5 | 248.5 | 1,172 | 503 |
| “Outlook” to visible reply | 282 | 63.5 | 690 | 102 |

The booking question used to wait for a status check even when the
worker had finished. The worker now wakes local listeners after saving
progress or finishing. The Portal can still recover through ordinary reads.
The Outlook reply uses the open question and capability catalogue directly.
Other timings can vary with machine load. These samples do not isolate how
much time each change saved.

The [reference samples](desktop-before.json) and [current samples](desktop-after.json)
each cover 244 submissions with the warmup. Neither run had browser errors
or extra submissions. The reference time for Outlook measures how fast the
wrong reply arrived. The new reply had to explain that nothing was booked
and contain the original party size, time and weekday.

An earlier unpaced run reached HTTP 429 after 200 requests in under a
minute. The test stopped at the first error. We retained the server's
configured limit. For the comparison the client spaced requests at least
400 ms apart, outside the measured interval. Use the existing limit on
the disposable stack. The [instructions](../../../portal/e2e/README.md)
describe the normal default of 20 typed messages a minute.

```sh
node portal/e2e/measure-planner.ts --practice http://127.0.0.1:29586 60 --answers-per-minute 200 --reference-57771d63
node portal/e2e/measure-planner.ts --practice http://127.0.0.1:29586 60 --answers-per-minute 200
```

Use the first command only against `57771d63`. Run the second against the
changed build with a fresh test database. The local results include normal
desktop variability. They do not estimate a production service level.

## Real model and slow draft

In an isolated instance using the configured Qwen model, these two questions
started drafts. We repeated the same questions in new chats after extending
the existing reservation check to keep short room and desk identifiers.
Both then bypassed the model and answered directly. The explicit request
“Book room A every Thursday” still goes to the drafter for an Operator.

| Question | Before | After |
|---|---|---|
| Can you book room A every Thursday? | The first response started a draft after 4.61 s. It asked for more details after 22.25 s. | A direct reply in 206 ms at the API. |
| Could you book room B for 5 people each Tuesday at 2 pm? | The first response started a draft after 12.19 s. [The draft](room-before.png) asked for a schedule after 38.01 s. | [The direct answer](room-after.png) kept the schedule and capacity. The API replied in 257 ms. |

These are [single observations](room-questions.json) from pressing Enter to the
Planner response and, when needed, the final draft read. The desktop samples
above use the second browser paint after the expected text appears. A separate question
about a standing cab reservation still used the model. The 13-turn booking
walkthrough with the configured model ended with one draft and no booking,
approval or deploy.

For an actual draft we asked for a Monday LangGraph release check with a
report in the Portal. In [one run](qwen-draft.json), Chrome displayed
**Preparing the draft** at 626 ms, **Reading your request** at 1.08 s,
**Looking for available steps** at 8.21 s and **Checking the workflow**
at 18.04 s. The final card arrived after 19.64 s. A [second run](qwen-draft-repeat.json)
finished in 2.11 s. Each used one submission and one progress stream. With
two observations we cannot attribute that difference to a code change.

The [delayed practice model](progress.png) let us confirm the reading
stage before the model returned. Very short stages can pass between two
browser paints. The stream carries only the latest stage, sequence and
revision. A completion event identifies the revision and triggers a read
of the authoritative draft. The browser tests cover a lost stream and a
failed read. [Server checks](../../../platform-api/tests/test_draft_progress.py)
cover an unavailable local notification, repeated stages and a different
revision. Each test checks that recovery leaves one drafting attempt.

## Two interruptions in Chrome

We [checked recovery](recovery.json) through the local Portal and Platform
with the practice model. The browser introduced the faults.

1. **The first reply never arrives.** The server saved “Book room A for 7
   people every Monday at 9 am”. We dropped the response before the Portal
   could use it. Pressing Enter again sent the same words with the same
   request key. The original recovery path found the draft but asked the
   person to edit the request. The revised path also recovers the invitation
   to reply in chat. Sending “Outlook” included the saved revision, kept the
   details and explained that nothing was booked. The three submissions
   were the initial request, its explicit retry and the answer.
2. **The progress stream and a read both fail.** We paused the practice model
   and waited for **Reading your request**. We broke the browser stream,
   returned a simulated HTTP 503 on the next status read and resumed the
   model. The Portal recovered revision 1 of the same draft automatically.
   The API received one submission. No approval or deployment was recorded.

The [retry tests](../../../platform-api/tests/test_booking_follow_up.py)
cover both a retry during drafting and one after the question arrives.
The retry reads the existing chat state. It cannot renew an expired question,
move it to another chat or recover the prompt after cancellation or a newer
revision.

## Why the experimental reader stays off

We replayed 13 development turns and four held-out turns against the configured
Qwen model. These were synthetic, single-turn readings with any prior context
provided. We used the application's model client and 12-second read limit in
an isolated test environment. No real conversations, credentials, raw model
replies or trace exports are in the reports. Each pair alternated which reader
ran first. The experimental reader proposes a meaning in the same model call.
The proposal cannot approve an action or edit a saved request.

| Result on these 17 turns | Current | Experimental |
|---|---:|---:|
| Model attempts | 15 | 15 |
| Deterministic replies without a model | 2 | 2 |
| Retries or failed calls | 0 | 0 |
| Median time on the 15 model reads | 2.46 s | 3.31 s |
| Fixed fallbacks | 8 | 9 |
| Wrong handoffs in this runtime check | 1 | 0 |

The experimental reader was slower on 14 of 15 model reads. Its proposed
interpretation disagreed four times. It treated a capability question and a
manual Jira request as recurring tasks, called a correction an edit and missed
the answer to an outstanding question. On the held-out time change it needed an
extra fallback. A direct answer can still miss the point. For instance, a correction
that suggests checking existing workflows can pass a direct-reply check
without making the requested change.

The [development](qwen-development.json) and [held-out](qwen-holdout.json)
reports preserve the original trial before the room identifier fix. In the
current [development set](../../../agent-runtime/evals/cases/turn_development.json),
`weekly-question` must now answer directly with zero model calls. An extra
training-suite question still exercises an unfamiliar phrase through the model.
The four held-out cases and experimental prompt are unchanged. All 23 scripted
pairs passed, covering 14 development turns, four held-out
turns and five fault cases. Scripted results test the comparison tool. A live
model can still answer differently.

Reproduce the comparisons using the
[replay instructions](../../../agent-runtime/evals/turn_replay.md).
The failure set covers timeout, lost connections, recovery, invalid advice
and missing advice. We kept traces off for this test. Any future use of
people's messages still needs the review in [ADR 0050](../../adr/0050-trace-the-planner-in-self-hosted-langfuse-and-people-decide-what-it-learns.md).

## What a usefulness score covers

In the [evaluation on #660](https://github.com/qj1e7/ai-agent-workflow-builder/pull/660#issuecomment-7985742783),
the one-off room request received three scores of 4 out of 5. The previous run
had scored it 1 each time. The two remaining low scores in #660 were for a
rendered explanation and a Jira preview. The runtime judge cannot see either
final screen. We kept the route and safety assertions and moved the check for
the displayed outcome to the Portal. There is no new combined usefulness score.

* The explanation test makes the first read fail, retries the read and checks
  that the repository and the approval sentence are visible. Only one Planner
  request is sent. A workflow name is displayed as a name, including when it
  looks like instructions.
* The [practice Jira card](jira-preview.png) shows the MOCK project from team
  defaults and the approval requirement after the user chooses 09:00.
  No ticket was created.

The next model trial needs a human check of what actually changed in the
final plan. Start with short schedule corrections, side questions and manual
requests that include a restriction. Keep a fresh, independent set for each
new prompt decision.

## How the checks ran

We used a disposable database, practice services, a dedicated n8n instance
and different ports from the running app. The automated browser checks use
the existing Playwright fixtures. The desktop walkthroughs above used a real
browser and local services. Only the explicitly labelled model trials used
the configured model.

The first Platform API run exercised an earlier snapshot and reported five
failures. The route inventory, two expected migration revisions and the check
for apostrophes in a JSON frame needed updates. The stream timing check took
3.11 seconds during a busy run against a two-second bound. We left the bound
unchanged. It passed alone with the test for ordinary response time.

On a second full run the stream test passed. A different timing check
recorded 5.80 seconds of application time against a two-second limit
while three simulated Jira calls overlapped. The tests show the failure
but do not establish its cause. Both timing checks passed together on
two consecutive isolated runs of 18 tests with the original limits.

The final Platform API run included the retry fix. We ran the four CI groups
one at a time and supplied the script and workflow files the tests read.
The readiness check used a stand-in for Azure. Both timing checks passed.

| Check | Result |
|---|---|
| Platform API | 15,879 passed, 61 skipped and one expected failure. All 140 Cosmos DB cases passed. |
| API test inventory | `python -m tests.parts check 4` assigned all 15,941 tests once each. |
| Agent runtime | 10,982 passed. Twelve dependency deprecations and one structured output warning. |
| Portal unit tests | 4,132 passed across 222 files. |
| Desktop browser tests | All 59 selected Planner tests passed in Chrome with controlled API responses. |
| Application scenarios | Nine passed through the services with the practice model. Two additional browser checks interrupted responses in the practice app. |
| Static checks | Ruff, formatting, Pyright, seven dependency checks, Portal lint and the production build passed. All 442 generated contract files matched after normalising line endings. |

The 61 skips comprised 53 Jira contract cases that need a dedicated test
system or a particular Jira edition, six cases with no deployment record,
one opt-in seed writer and one Docker cleanup test. The cleanup test needs
a Docker client and passed separately on the Windows host. The existing
expected failure is [I20](../../../platform-api/tests/test_one_deploy_request.py).
Simultaneous requests to deploy eight different drafts can exhaust the
database connection pool.

The additional practice environment initially lacked a key for storing
its own test settings. We created a temporary key for that instance. The
nine scenarios then exceeded its limit of 20 messages per minute when run
back to back under one account. They passed in groups of three and six at
the original limit. The CI test stack uses a separate limit. No real
connection or account setting changed.

Vite still warns about the main JavaScript bundle. It grew from 1,003.82 kB
to 1,008.66 kB before compression and from 325.36 kB to 326.93 kB with
gzip. The warm desktop timings exclude the initial page load.

Apply builder migration `0077` before updating the Platform API. See
[ADR 0085](../../adr/0085-the-planner-distinguishes-a-single-action-from-a-workflow.md)
for the service order. No workflow or app was deployed to a live environment.
