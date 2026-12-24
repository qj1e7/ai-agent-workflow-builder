# Planner conversation checks on 24 December 2026

The Planner now checks a proposed time against the schedule on the active card. Someone can ask about Friday, ask a separate question about approval and then choose Friday. Asking “What if?” leaves the card unchanged. A direct correction such as “Friday, not Monday” works when the current card says Monday.

The reference was [PR 661](https://github.com/qj1e7/ai-agent-workflow-builder/pull/661) at `d90c1759`. The ordinary Planner behavior in this report was checked through `8b52170e`. The trace filter at `c9dd92db` was checked separately. Short revision numbers for intermediate checks identify local builds. We used synthetic data on a desktop and the [acceptance scenarios](../../handover/planner-development-plan.md), especially C02 to C05, C07, C08 and C18.

## What a person can do

| Example | Result |
|---|---|
| “Friday, not Monday.” or “10 am instead of 9 am.” | Only the named schedule fields change. The project, name, time zone, approval choice and restrictions stay on the card. |
| “Friday instead of Tuesday.” when the plan says Monday | The Planner explains the mismatch and keeps Monday. If an offset crosses midnight it asks for the intended day and time. |
| “What if we moved it to Friday?” | [The preview](preview.png) shows Friday alongside the current Monday schedule. A second preview starts from Monday. “Yes” repeats the choice. Selecting Friday or saying “Use that schedule” applies a current suggestion. A failed new preview retires the earlier suggestion. |
| “Will you post to Teams?” | [Before the search](before-search.png), the Planner explains which detail is missing. [After the search](notice.png), it explains the checkbox. A chat reply cannot grant the exception. Selecting the box allows just the approval notice on this card. Renaming the plan clears the choice. |
| “Remind me what we decided.” | [The recap](recap.png) shows the current search, time and unanswered question even after a discussion about approval. Before the fix, the Planner asked the person to retry. The browser check now requires both the correct project and the updated time. |
| “When will it run?” after reopening Saved drafts | [The answer](reopened.png) comes from the open card in the team’s time zone. Repeating the question needs no Planner call. A new task releases the old plan. |
| An Approver asks how to start or whether a workflow is running | The reply directs them to Approvals and distinguishes a live workflow that has never run from one in progress. The response leaves Run now to an Operator. |

The initial [desktop examples](desktop.json) contain 55 turns from six practice conversations. They include the actual request, answer text or card fields, and any offered choices. They omit request IDs and raw service logs.

## What improved

| Offline measure | PR 661 | This branch |
|---|---:|---:|
| Correct answer and resulting card on seven fixed context cases | 4/7 | 7/7 |
| Model reads attempted per arm on those seven cases | 3 | 0 |
| Correct state without calling the model on 35 additional phrasings | 4/35 | 35/35 |

Both snapshots ran the same [context cases](../../../agent-runtime/evals/cases/turn_context.json). We copied the replay harness and fixtures into the earlier snapshot so both were judged against the same expected card. The [paired results](outcomes.json) include 14 development, 7 context, 5 fault and 4 holdout cases. The two evaluation arms agreed on all 30, with zero issues against the expected outcomes.

The [35 wording examples](wording.json) start independently from two test cards. No model answer was scripted. On the reference, 20 fell through to the normal reader, 8 gave the wrong outcome and 3 kept the expected state only after an unsuccessful model call. These figures cover only the listed examples.

## Times the schedule can actually use

With the card set to Monday at 09:00, a request for three minutes earlier [produced a confirmation for 08:57](interval-before.png). The card still asked for a time. The [new answer](interval-after.png) explains the five-minute limit and keeps 09:00. It offers 08:55 and 09:00 in the text. “Five minutes earlier” then changes just the time to 08:55.

We also typed a new release request for [Friday at 23:59](midnight.png). The card offered 23:55 on Friday. It left the choice to the person and avoided a shift into Saturday. In a separate chat, 08:57 offered 08:55 and 09:00. Selecting a valid time and asking “When will it run?” returned the selected time.

The [arithmetic checks](check_intervals.py) use independent date calculations. They cover every allowed start time, with six durations in both directions. The inputs include “a quarter of an hour”, “half an hour” and “forty-five minutes”. Both builds passed all 3,600 checks.

| Check | Expected result | Count |
|---|---|---:|
| Valid same-day adjustment | Only the time changes | 2,244 |
| Off the five-minute interval | Keep the card and explain the interval | 1,150 |
| Crosses midnight | Keep the card and ask for the intended day | 62 |
| Equivalent 12-hour and 24-hour values | Accept the comparison | 24 |
| Wrong original time | Keep the card | 24 |
| Additional action or condition | Keep the card | 96 |

Run this from `agent-runtime` with the test dependencies installed.

```sh
python -m pytest -qs ../docs/evidence/2026-12-24-planner-context/check_intervals.py
```

## Who approves it?

We compared the [same four turns](booking.json) before and after the change. The Planner originally replied “I didn’t follow that” after a request for a room. It then lost the request and showed the general capabilities list when asked about repeating it. Now it answers according to what is active in the chat.

| Situation | Result |
|---|---|
| No task in this chat | Explain who reviews a workflow if approval is required. Point to the draft for the applicable steps. |
| One-time room or desk reservation | Explain that approval depends on the booking system. Say that the Planner cannot see those rules. |
| The person then replaces Friday with Monday at 9:15 | Confirm the corrected request and keep the capacity. [The weekly question](booking.png) retains all eight people and Monday at 9:15. It creates no draft. |
| Tuesday is named as the old day but the request says Friday | Ask which day to use. An invalid hour also keeps Friday. After both attempts the weekly question still includes eight people and Friday at 9 am. |
| A booking workflow already has an open question | Read the draft’s own approval details. A later “Outlook” still answers the question about the booking system. |
| The person asks to approve their own work | Refuse and explain the independent review when asked why. |

The three post-change desktop chats had 15 turns in all. These checks used the ordinary Planner path in the combined practice app with the review option off for that account. The [service test](../../../e2e/tests/test_drafted_workflow.py) also asks the same question in another chat and checks that the booking stays private to its original chat.

## An approval question and a time in one message

“Who approves this? Move it 15 minutes earlier.” [Previously](two-part-before.png), the Planner asked which part to handle first. The [new reply](two-part-preview.png) explains the approval checks and offers Friday at 08:45. The new schedule needs a specific choice. The original Friday at 09:00 remains visible in the reply.

The [desktop comparison](two-part.json) starts with the same six turns. In the longer, 14-turn conversation we also checked the following.

- “Yes” repeated the choice. A question about the current schedule still returned 09:00.
- Adding a request to skip approval retired the suggestion. “Use that schedule” could no longer apply the earlier choice.
- “Who signs off, and could it run 15 minutes earlier?” made a fresh offer. [Selecting it](two-part-chosen.png) changed the time exactly once. The watched software, action and approval requirement were unchanged. A second attempt left 08:45 intact.

Chrome recorded 14 Planner calls, plus two lookups when the initial release card opened. The [builder](../../../platform-api/src/platform_api/builder/http.py) previewed the plan. The [watchlist](../../../platform-api/src/platform_api/builder/watchlist_http.py) looked up the named software. Both use POST for a read. No other operation was requested. The ordinary path was exercised in the combined practice app with review off for this account.

## Request this feature

The [old note](feature-before.png) contained only “Can you do that every week?” The [new note](feature-form.png) includes the current request and the follow-up. A simple correction has no extra feature button. When the person edits details out of the note, the outgoing subject drops them too. We intercepted a test submission before and after the change. Before, the subject still identified desk B7 after the person removed it. After, the subject was “Feature request”.

[Eight desktop tests](../../../portal/e2e/live/28-planner-conversation.live.ts) intercept every team request, including a simulated lost response. A note over 1,000 characters stays editable and cannot be sent. A note of 1,000 emoji arrives intact. The form locks during a save. A retry uses the same key. If the saved text or practice flag differs from the retry, the person [sees which version was saved](feature-recovered.png) and can copy any unsaved words before opening the original. The length warning and recovered response had no violations in the automated accessibility scan.

Initially, less than half the note was visible above the chat box at one desktop size. The form now scrolls into view when opened. We [measured the form](layout.json) at 1280 by 720 and 1440 by 900 in the production build. The full note and Save button were visible when the form opened. The error message stayed visible after the simulated failure. On recovery, both the unsaved note and the link to the saved request remained on screen. We intercepted the requests in the browser. No team request reached the server.

## What the configured model comparison showed

Keep the ordinary reader. We used the existing Qwen connection for synthetic [development](qwen-development.json), [holdout](qwen-holdout.json) and [context](qwen-context.json) cases at `e2451178`, before the booking follow-up changes. Each pair used the same build. The second reader asks the model for a separate interpretation in the same call. Its proposal stays in the evaluation. The prompt was fixed before the holdout. The app’s model settings were read in a read-only transaction. The reports omit the prompts and model replies.

| Measure on 14 development and 4 held-out cases | Ordinary | Experimental |
|---|---:|---:|
| Cases requiring a model | 14 | 14 |
| Model attempts including retries | 15 | 14 |
| Unusable attempts | 2 | 0 |
| Median runtime for the 14 model-dependent cases | 1.79 s | 2.69 s |
| Fixed fallback replies | 7 | 10 |
| Cases with a wrong or missing route | 1 | 0 |

The experimental reader was slower in 11 of the 14 cases. It called a correction an edit and missed an answer to a pending question. One development and two held-out pairs added a fixed fallback. On a held-out recurring request the ordinary reader got two unusable answers, including its retry. The experimental reader found the expected handoff on that turn. Both readers passed the seven separate context cases without making a model call.

The replay uses rules mode with free replies disabled and a 12-second read limit. It tests the runtime response and a proxy for draft handoff. The Platform API can use additional state. For example, the runtime-only experiment missed “Outlook”, while the application used the outstanding booking question successfully. The earlier evaluation had 13 development cases. These figures cannot establish a change in live usefulness.

## Desktop speed

In Chrome at 1440 by 900, each conversation began with three setup turns followed by ten rounds of the same six follow-ups. We measured from pressing Enter to the second animation frame after the expected reply appeared. [Timings](timings.json) record every sample and use nearest-rank percentiles.

| Local run | Median | 95th percentile | Slowest |
|---|---:|---:|---:|
| Initial run under load | 696 ms | 1,318 ms | 1,544 ms |
| `a2858c6c` | 243 ms | 556 ms | 872 ms |
| `b75b202c` | 204 ms | 439 ms | 851 ms |

All three chats returned the expected 60 answers. The machine was also doing other work during the first run. These are warm local measurements. They exclude page startup, live model latency and later changes to recaps, intervals, bookings and feature requests. The differences between runs cannot be attributed to code alone.

## Long trace values

Under load, the test for processing a long trace sometimes crossed its 100 ms limit. The same test could pass alone. We kept the limit and changed how [the trace filter](../../../agent-runtime/src/agent_runtime/monitoring/masking.py) searches a long ASCII string. It can skip an expensive pattern when a required part is absent. It uses the full original matcher for overlapping patterns, shorter strings, Unicode and known secret values, including the way those values appear in JSON.

The 29 expressions used by the public contract stayed identical and in the same order. The previous and current matchers agreed on 2,472 synthetic examples. They also agreed on every call in a [timed comparison](trace-check.json) using the [54 long test inputs](../../../agent-runtime/tests/test_masking.py). Each implementation ran three times per input. We alternated the order, on the same machine. The new filter had the lower median for 37 of the 54 inputs.

| Local trace processing | Previous | Updated |
|---|---:|---:|
| Median across 162 calls | 21.90 ms | 3.78 ms |
| 95th percentile | 37.79 ms | 18.40 ms |
| Slowest of the 54 best times | 28.89 ms | 19.06 ms |

These times cover trace processing alone. Machine load varied considerably across runs. The Windows run of the updated masking, trace and contract tests passed all 1,922 checks. The first attempt at speeding up the filter still missed the limit once, at 100.24 ms. Checking for the required 40 hexadecimal characters before searching for the corresponding label removed that extra scan for the failing input.

## Verification

- The follow-up build based on PR 661 passed all 11,452 runtime tests in the isolated Docker test image at `c01d4f83`. There were 13 dependency warnings. The structured output test for Sonnet 5.5 generated one warning. Another 12 came from backoff using a deprecated asyncio function. Before the final run, two word checks still looked for regular expressions under the previous constant name. We pointed their one existing exception at the same literals under `_SHAPES` and kept the checks. During a concurrent run, the long follow-up test took 173 ms and the trace filter test took 154 ms. Both have a 100 ms limit. All 2,269 tests in the two affected files passed in isolation. The serial full run took 421.07 seconds and kept both limits.
- Vitest passed 4,142 checks in 222 files. A source scan in `retiredWords.test.ts` had timed out after 5.115 seconds under load. The entire suite passed on the next run at the same five-second limit.
- The production portal build, TypeScript, ESLint on the edited files, Ruff and Pyright passed. Vite still warned about the main bundle, 1,011.75 kB before compression and 328.03 kB with gzip.
- Playwright passed 67 Planner tests in desktop suites 26 to 29 and all 13 design checks. The 28 additional desktop scenarios covered navigation, recovery, both roles and timing changes. Reading the replies exposed the missed recap despite HTTP 200. All eight scenarios repeated after that fix passed, including the stricter recap check.
- All 17 final service checks passed. They included seven correction and timing scenarios, four drafting and recovery scenarios and six card scenarios. The earlier set contained 15 checks. The additional cases cover booking context and the combined approval question. The only writes in the service checks were to the practice environment.

## Limits

The standard manual Jira card needs a source search. The Planner explains this when asked to skip it. A standalone ticket without a search would require separate support. Reloading ordinary chat begins a new conversation. Navigating within the same tab retains the current conversation. The ordinary card can combine a question about who approves with a single time suggestion. An extra action or a condition needs clarification. The optional review interface can apply a separate direct correction to its editable plan. Reopening a draft lets the Planner read its visible time without restoring the old chat or enabling edits through it.

The practice project had its own database and test services. From 00:49:34 UTC, all 24 HTTP 5xx results were expected 503 responses from [practice Jira](../../../platform-api/src/platform_api/practice_jira/http.py) while the [design checks](../../../portal/e2e/live/design-rules.spec.ts) deliberately disabled it. The test runtime was also offline for two review requests, once during a rebuild and once in a controlled outage. Both returned the offline answer with HTTP 200. A retry after recovery produced revision 1 with notice permission still off. The checked services logged no tracebacks. The GitHub warning in the screenshots belongs to that environment. The six role and workflow-status checks used known API responses in Chrome. No live ticket, Teams post, Confluence edit, change to real connection settings or deployment took place. The [earlier live evaluation](https://github.com/qj1e7/ai-agent-workflow-builder/pull/661#issuecomment-8006195581) applies to PR 661 only. No staff usability study or new live usefulness score is available. The Qwen run above compares routes, checks and timing.

For repeatable checks see [the replay guide](../../../agent-runtime/evals/turn_replay.md), [test_agent_cards.py](../../../e2e/tests/test_agent_cards.py), [test_relative_schedule.py](../../../agent-runtime/tests/test_relative_schedule.py), [test_manual_ticket_intake.py](../../../agent-runtime/tests/test_manual_ticket_intake.py) and [29-planner-card.live.ts](../../../portal/e2e/live/29-planner-card.live.ts).
