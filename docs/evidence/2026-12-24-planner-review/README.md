# Conversational Planner review

24 December 2026, Singapore. Local practice run on the feature branch based
on main at `d90c1759`. See the [operating instructions and cases C19 to C33](../../handover/planner-development-plan.md#conversational-plan-review)
and [ADR 0086](../../adr/0086-the-planner-asks-for-endorsement-before-it-creates-a-draft.md).

## What we checked

A browser, the Portal, Platform API, Agent Runtime, PostgreSQL and local
n8n instance used the practice systems. The services ran the source on this
branch and the Vite production build. We used the rules reader, a scripted
model and practice integrations. Activity stayed in PostgreSQL. The comparison used no
live model, cloud resource, real ticket system or human participant.

For the comparison, the server offered review to Carol and the original
flow to Alice. The local E2E configuration selects those accounts. The
normal Compose configuration offers review to all Operators. Outside Compose,
the API requires an explicit opt-in.

| Check | Observation |
| --- | --- |
| Minimal release request | “Check Kubernetes releases.” asks for the outcome. It does not select a Jira action, approval or time. |
| Several details together | One reply supplied the project, action, approval, weekday cadence and 9. Only am or pm remained open. With 9 am in the original request, the review opens immediately. |
| Correction | Monday replaced weekdays and retained 09:00, the source, project and approval. The old review could no longer create a draft. Manual mode cleared the clock. |
| Optional tools | Escape returned focus and preserved unsent words. The time picker started empty. After reload, the same plan resumed only when requested. |
| Review | A typed confirmation caused no creation call. Unsent text disabled the button. The current review identified an existing check of the same source and project when one was present. |
| Constraints | A major-release filter survived edits and a side question. A no-post instruction required explicit permission for just the approval notice. An edit cleared that permission. |
| Lost reply | The server saved a draft and the browser lost the response. After a reload and a simulated pause in enrollment, one explicit status check reused the key. The use case list grew by one, its state was `draft`, and `next_run_at` was null. Ticket and Teams counts were unchanged. |
| Recurring Jira reminder | The Planner asked for the title without requesting a release repository. After endorsement, the existing drafter prepared one inactive reminder. No ticket or notification was sent. |
| Negative tests | PostgreSQL-backed tests exercised concurrent requests, stale edits, different identities, expired reviews, failure before commit, schedule repair and recovery after stopping rollout. A mismatched generated schedule stopped before simulation. |
| Natural follow-up | “I’d like a ticket in the MOCK project” left approval open. “Yes please, and run it every weekday at 9 am” resolved both approval and timing. “Change it to Friday at the same time” retained 09:00 and approval. |
| Stop and recover | Browser coverage overrides only the enrollment response after commit. A separate API test switches off enrollment, checks that an unconsumed review cannot start, then checks recovery of an earlier receipt and refusal for another Operator. |

## Design checks

See the [design principles](../../design/ai-native-principles.md) and
[review layout](../../design/direction-b/planner-review.md).

| Principles | Checks |
| --- | --- |
| 1 to 3. Begin with the request and one decision | Type on Home. See one question with **Why ask?** and an optional plan. A single primary action appears on the checked review. Start with all the details to bypass further questions. |
| 4 and 5. Surface matches and limits | Verify the repository and project. A bare 9, an unknown repository, an unsupported filter or a restriction cannot silently become a ready plan. Compare the review with the resulting inactive draft. |
| 6 and 7. Preserve approval and report actual state | Distinguish ticket approval, its Teams notice, and a deployment decision. A lost receipt shows an unknown result. Inspect the saved draft, its schedule and the counts at the practice systems. |
| 8 to 10. Show progress and leave the Operator in control | Check busy, stale, resume, refresh and lost-response states. Try a side question, manual scheduling, editing with text waiting in the box and an optional lookup. Check that an exception for one approval notice disappears on edit. |
| 11. Accessible interaction | Tab to the helper and press Escape. Check focus returns. Verify both actions fit at 390 × 844 including a related use case. Automated axe scans of the desktop and phone reviews reported zero violations. These scans do not test the experience of a screen reader user. |
| 12. Measure the work | The local measurements below cover requests and waits. No participant completed a task for this run. |

## Results

| Area | Evidence |
| --- | --- |
| Agent Runtime | 1,706 checks in the Planner, answer, composition, discovery, contract, conversation, task state and wording suites passed. They include 113 discovery tests. Ruff and Pyright found no issues in the changed files. |
| Platform API | All 822 selected checks passed in a single run, including contracts, migrations, metrics, rollout settings and all five discovery suites. The 618-case Planner compatibility selection and all 1,019 API safety checks passed. Ruff, formatting, Pyright and all seven import contracts passed. |
| Portal | All 4,166 tests in 224 files passed in one run with a single worker. The focused chat and recovery selection passed all 135 cases. The production build passed. Vite warned about the large main chunk. The resulting entry script was 1,031 kB before compression and 334 kB with gzip. |
| Browser | All seven new scenarios, 59 earlier conversation stories, the general drafting approval-threshold scenario and the 13 design-rule cases passed. The latter exercise the original behavior with enrollment turned off for Alice. The new scenarios use Carol. |
| Practice services | All 44 tests of the GitHub fixture passed. Seven end-to-end safety checks passed on the standalone stack. The remaining sandbox copy case passed with a linked simulation. The isolation check covered 60 local addresses and verified the sandbox held no real credentials and could only use mock systems. |
| API contracts and CI | Generating contracts changed only the agent and OpenAPI schemas. The test assignment covered 15,998 API tests in four groups with no omissions or duplicates. This checks assignment only. All five checks for the readiness script passed with local fixtures in Linux. |

When the suites ran concurrently, a synthetic Jira timing check exceeded
two seconds and four Portal source scans took over five seconds. The 40
API metrics cases and 115 Portal source checks passed on their own.
A second Portal run with two workers passed 4,165 tests. The wording scan
still exceeded five seconds. The final runs kept the same limits and used
one Portal worker. API and Portal ran in sequence.

These checks cover examples and specific failure conditions. They do not
establish a completion rate for real Operators. Release announcements without
a ticket and success posts following a ticket remain blocked. Endorsing a general
review gives permission to start drafting. An Operator must check the resulting
steps before use.

## How to reproduce

Use a disposable practice stack. Start with migration 0078, a configured mock
model, the standard practice project and no existing Redis release check. Keep
the default E2E enrollment while measuring. Commands run in the named
component directory with dependencies installed. The live specs use the
repository’s browser fixtures.

| Component | Commands or selection |
| --- | --- |
| Agent Runtime | `uv run pytest -q tests/test_discovery.py tests/test_discovery_contract.py`. Includes both configured reading modes, quoted suggestions, constraints, ordering, side questions and refusal cases. |
| Platform API | `uv run pytest -q tests/test_contracts.py tests/test_curly_apostrophes.py tests/test_metrics_page.py tests/test_metrics_cause.py tests/test_discovery_http.py tests/test_discovery_checks.py tests/test_discovery_effects.py tests/test_discovery_store.py tests/test_discovery_creation.py tests/test_migrations.py tests/test_settings.py`. Use disposable PostgreSQL. |
| Contract checks | From Agent Runtime run `uv run python -m agent_runtime.contracts ../contracts`, then from Platform API run `uv run python -m platform_api.contracts ../contracts`. Check `git diff -- contracts` from the root. |
| Portal | `npm run build` and `npm test -- --maxWorkers=1 --pool=threads`. For the focused selection use `npm test -- src/screens/home/PlanView.test.tsx src/screens/home/scenarios.test.tsx src/api/plannerSession.test.ts`. |
| Live browser | Set `BASE_URL` to the loopback practice Portal. From Portal run `npx playwright test -c e2e/live/playwright.config.ts 30-planner-discovery.live.ts`. This run used installed Chrome, one worker, en-SG, Singapore time and a 16-second assertion timeout. Save screenshots and accessibility reports under `portal/e2e/out/live`. |
| Compatibility | The same command with `26-planner-retry.live.ts 27-chat-drafted-card.live.ts 28-planner-conversation.live.ts 29-planner-card.live.ts` exercises the earlier contract. The cases use controlled replies. Run `17-ask-above.live.ts --grep ASK-ABOVE-usual` against the practice services for general drafting. |
| Design rules | Run `npx playwright test -c e2e/live/playwright.config.ts design-rules.spec.ts` on a separate practice stack. It changes the availability of practice Jira and the configured model for some cases. |
| Safety | From Platform API run `uv run pytest -q tests/invariants`. In the practice E2E runner use `pytest -q -rs tests/test_invariants.py`. The sandbox copy case requires a linked simulation. Follow `scripts/e2e.sh` with `E2E_SIMULATION=on` for that case and the isolation check. |

## Timing method

The timing run preceded the final changes for conversational requests and
receipt recovery after a stop. We ran the seven live browser scenarios
on the resulting build. The following timings describe the measured build.

From Portal run `node e2e/measure-planner-review.ts --practice http://localhost:39180 --samples 30`.
The script accepts loopback only. One round warms the browser, followed by
30 measured rounds. Order alternates. Each path starts in a new browser
context. Measurements begin on Enter and finish two frames after the
expected UI and its checked details are visible. Both paths use the same
Redis repository, no matching existing workflow and the same practice stack.
The script allows read requests, conversation turns and the old card’s
source and plan lookups. It denies all other traffic, including drafting.
No measurements include operator thinking time.

The baseline is time to a visible setup card. The new first question is
the comparable first response. Time for the follow-up ends at a review
after the remaining details were supplied. A complete request reaches
the same review in one turn. These outcomes have different amounts of
work. No inference about how often people complete a task follows from
these timings.

## Observed response times

The [30 samples per step](timings.json) are in milliseconds. The table uses
nearest ranks 15 and 29, so p50 is the lower median. The two-turn row adds
both waits in each round before calculating the percentiles.

| From sending a message to the visible result | p50 | p95 |
| --- | ---: | ---: |
| Original setup card, sparse request | 2,520 ms | 3,883 ms |
| First question, same sparse request | 1,541 ms | 2,973 ms |
| Review after supplying the remaining details | 1,414 ms | 3,363 ms |
| Both turns together, excluding time to answer | 3,218 ms | 5,525 ms |
| Review from a complete request | 1,691 ms | 4,245 ms |

The first question appeared sooner than the card in 25 out of 30 rounds.
Its p95 was 23% lower. A complete request reached review with a p95 9.3%
above the card. There was no comparable full legacy task in this test.
This machine also ran other checks, which can change the slower samples.
The 124 answers and 62 legacy lookups include warm-up. There were zero
attempts to draft or contact another site.

The extra round trip and the time to type another answer are real costs.
Let Operators provide several details together. Before extending the pilot,
repeat this with the target model, measure calls and cost, and have people
try their own requests. Compare completion, time to an accurate inactive
draft, repeated questions, corrections and restarts. This run supplies no
production latency, cost or usability estimate.
