# Planner desktop handover, 22 December 2026

## Decision

Keep the visual design. Keep `PLANNER_TASK_STATE` off by default and the existing 12-second reading limit. The real model followed the title and day corrections with the flag on. A question between corrections still broke the task. No production rollout or change to an existing installation was made.

Tested the combined tree of [#652](https://github.com/qj1e7/ai-agent-workflow-builder/pull/652) and [#651](https://github.com/qj1e7/ai-agent-workflow-builder/pull/651) on `866be1d5`, then rebuilt the changed services to test the fixes below. The [main workflow](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50870259111) includes six browser partitions with a scripted gateway. The live checks used Chrome at 1440 × 860 on Windows, separate Compose services and fresh application data, rules mode and the configured Qwen 3.5 model. All times are seconds.

## What changed after reproducing failures

- **C11, lost draft response.** A keyed retry previously reached the model before looking up the draft. If the model was offline, it told the user nothing was saved even though the draft existed. Two separate turns with identical wording could also reopen one another's draft during the two-minute fallback. Both regression tests failed before the fix. The Planner now checks the Operator's saved turn first. A keyed request matches its own turn. Clients without a key keep the previous short deduplication window. On the rebuilt stack, dropping the first two responses after the server answered gave three requests with one chat and key, one runtime reading, one draft and the same result on both retries. The test used a Tuesday KAN summary. An existing draft can be recovered without another model trace.
- **C12, New chat.** With four unfinished cards, immediately sending a question after New chat sent it under the old chat ID. The network returned an answer, but the new conversation was empty. The box now stays read-only while those saves finish. The button says “Saving drafts…” and the next message starts in the new chat. Covered by a delayed save in `portal/e2e/live/26-planner-retry.live.ts`. Saving each intermediate card still leaves several nearly identical rows. Grouping them needs a product decision about which cards represent separate work.
- **C18, uncertain delivery.** Five new cases returned `failed` for HTTP 408, 500, 502, 503 and 504. The app now reports `not_confirmed` for a timeout response or a server error. HTTP 400, 403 and 429 remain failures. A timed-out post must be checked before resending.
- **Windows test.** The former 500 ms deadline expired before Windows reported a refused connection. Only that local socket test now allows up to five seconds for refusal. The deliberately unanswered connection still uses 500 ms. All 18 timeout tests passed.

## Conversation checks

[Turn-by-turn desktop observations](turns.md) include the messages, user-visible response category, request count and wall time. Repeated wording can be much faster. Initial passes used the configured Planner but inherited the image's default n8n drafter. That drafter returned `model_not_found`. These passes measure routing only. We then matched the installed drafter model, repeated the walk and verified successful n8n drafting. An initial probe without the configured private-host list was rejected locally, with no gateway calls. All measurements below use the configured address policy.

| Scenario | Desktop observation |
| --- | --- |
| C01 | The required “TEST - please ignore” prefix as a separate sentence was treated as a task the app could not do. Moving the label to the opening turn allowed the unmodified capability question to return the capabilities list with no draft. This was still a generic answer. |
| C02–C03 | With the option off, the title follow-up routed to another draft. With the option on, the exact request in an established chat kept KAN, manual start, approval and the Teams restriction through a rename. Friday became Monday at 09:00 Singapore time. The card explained the conflict with Teams approval notices. It also asked which tickets to find for a summary, although the request was simply for one ticket. |
| C04–C05 | In ordinary chat, “Who would approve this?” returned “Nothing needs you right now.” The follow-up about creating a ticket pointed to Workflows. A 10 am correction produced an unusable model response. In **Ask for a change** on an actual n8n draft, both questions got read-only answers, with the correct draft ID. The revision remained 1. |
| C06 | The clean environment had no eligible active workflows. The ambiguous selection did not bind a second one. Stable choices need the automated fixture with two eligible targets. |
| C07–C09 | Preview offered an explanation and ran nothing. The policy question was refused and “yes” took no action. The fax request was marked unsupported but still started a partial draft. No fax, ticket or deployment occurred. |
| C10, C16 | After a real clarification, the one-second test limit forced three HTTP 200 offline responses. Original follow-up and two clicks each made one request. All kept the same chat, original task and question. Runtime readings were 1.2, 1.1 and 1.1. The retry text changed on repeated failure. Restored the normal limit. |
| C11–C12 | See the recovery checks above. The full 15-turn exchange is in the turn log. |
| C13 | Two tabs opened revision 1. The first change got 202. The stale tab's change got 409 and showed revision 2. Edit in n8n was unavailable for this test account, so this used Ask for a change. |
| C14–C15, C17 | Covered by automated tests. No second human approver, cross-account live action or real stopped run was simulated on a connected system. |
| C18 | One explicitly labelled live test. Ask the team showed the Teams notice before submission. Save and notify Teams returned 201, the record showed `posted_to_teams=true` and `practice=false`, and Following up opened it. This is flow acknowledgment. We did not independently inspect the recipient's Teams client. |
| Saved workflow question | The question about the next run returned the workflows answer and did not create a draft. The isolated stack had no deployed workflow with that name, so the exact saved-workflow issue remains unverified. |

## Gateway results

The four runs used the repository's `agent-runtime/scripts/planner_latency.py` functions with the application model connection. We spaced the runs by two minutes and added the test label to the task prompts. Tiny requests used the script's short probe. CSVs omit gateway request identifiers. These are gateway request times. The Portal also pays for verification, fallback calls, persistence and network overhead.

| Probe | Answered | Median | p90 | Maximum | Over 12 s |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Varied readings, 60 s limit](normal.csv) | 20/20 | 4.44 | 30.99 | 42.12 | 5 |
| [Tiny probe](tiny.csv) | 10/10 | 0.58 | 1.46 | 1.78 | 0 |
| [Varied readings, 12 s limit](short.csv) | 7/10 | 6.36 | 12.10 | 12.13 | 3 |
| [Repeated wording](same.csv) | 10/10 | 0.49 | 5.24 | 14.28 | 1 |

A 31-second reading would consume almost the entire 32-second turn budget. The short probe was consistently fast. Compare structured response size and generation time before changing the limit. The small sample and repeated wording cannot establish a caching mechanism or a service-level objective.

## Integrations, limitations and next work

- The Jira adapter read KAN using a test label. No matching ticket was found. The Confluence adapter read one permitted page. No page content was exported. A live Jira creation through a new workflow would require deployment and another person's approval. Neither was performed.
- Langfuse's legacy trace list returned 410. The observations endpoint returned 200 and matched all 40 initial Planner turns in 15 sessions. Eighteen carried `task_action`. No composed fields appeared on these initial attempts. Only public project identification appeared in the metadata check for the two Langfuse credentials. Do not infer a complete trace-content audit from that check.
- The first local API selection passed 848 tests with 53 skips. A focused rerun passed 152 tests after the changes. The Windows runtime environment needed the time-zone database package for local tests. Repository dependencies did not change.
- The paid model comparison, Grafana dashboard inspection, live approval links, approved Jira write and an actual n8n editor conflict remain outside this evidence. Preserve the existing approval gate.
- Next, keep the current task and draft target through read-only side questions. Carry constraints into setup, verify the selected revision and make the Teams conflict explicit before any write. Compare the same conversations in both planning modes before changing defaults. See the [development plan](../../handover/planner-development-plan.md) and [handover](../../handover/planner-final-handover.md).
