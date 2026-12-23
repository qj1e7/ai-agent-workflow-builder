# Planner desktop regression, 23 December 2026

The approval request now survives all 20 read-only questions. The Planner keeps the report, schedule and delivery instructions together through the 18 conversations in [the replay](replay.json). Preparing a reminder takes an explicit press. It leaves an unpublished draft.

## Scope and setup

The baseline was `6d44d601`. I used desktop Chrome with a production Portal build, the Platform API and agent runtime from this branch, a disposable PostgreSQL database and practice systems. The Planner used the configured Qwen 3.5 model in rules mode with task memory on. The automated conversation tests also exercised rules and AI-led modes.

There was no live deployment, Teams message, Jira write or Confluence change. The connection warning on Home was a practice fixture for T18. The separate approval test used a controlled answer provider and a second Operator so it could assert database state after each browser action. The scripted browser suite used intercepted responses to reproduce delays and failures. The practice API logged its enabled Act as setting and that the daily n8n self-test had not arrived at startup. There were no runtime errors in the final replay.

## Approval first

1. Open revision 2 and choose **Ask for a change**. In another session, request approval of revision 2.
2. Send the 20 questions in `approval.questions`. Chrome sent the selected draft ID on each Planner read. There were zero change requests. The API checked that the same approval ID was waiting on revision 2 after each read.
3. Send **Move it to 10 am.** from the original editor. The API returned 409. The Portal explained the change in approval status and kept the words in the box. The approval was still waiting. No new revision or drafting job appeared.
4. On editable drafts, the API accepted all eight explicit edits in `approval.edits`. A separate comparison checked consistency between the Portal and API on 844 distinct phrases. They agreed on all of them. The individual examples also check the expected intent.

An API client replacing a waiting request deliberately must supply the reviewed `replace_approval_id`. The Portal never adds one to a stale edit. The API also checks the draft, revision, decision state and edit intent. See [ADR 0084](../../adr/0084-an-edit-must-identify-the-pending-approval-it-would-replace.md) and [the API regression cases](../../../platform-api/tests/test_drafted_workflows.py).

The [approval conflict in Chrome](approval-conflict.png) shows the pending revision beside the retained edit. The repeated answer above the editor came from the test provider. This case checks routing and database state. The 18 conversations check the Planner’s answers.

## What changed

| Review item | Result and verification |
| --- | --- |
| P01 · Approval | Questions stay read-only in the editor and on the API. A later “don’t change anything” cancels an apparent edit. Tests cover a stale ID, a decision already made, a repeated key and failed inserts or cancellations. |
| P02 · Follow-ups | T02, T04 and T11–T14 kept the Jira report in MOCK. A request to send it to Teams did not start a release checker or send a message. Explicitly starting over still clears the plan. |
| P03 · Schedule memory | T05 used Enter on **Every weekday** and **9:00**. T06 used typing. Both kept the same source and weekday when the hour changed to 10 am. Tests also cover an unfinished time, a delayed save and a failed correction. |
| P04 · Corrections | In T01 a hypothetical Friday left Monday intact. Tuesday and Wednesday kept the hour, title and source. T07 kept the colon in the ticket title. T11 resolved an ambiguous hour after a side question. |
| P05 · Open draft | All eight T09 and T10 questions used the open draft ID. The checked summary included both the absence of posts and the possible Jira write. Close, New chat, switching drafts and changing accounts release the old target. |
| P06 · Recurring tickets | T07 and T08 took a title, schedule and project without a ticket search. A missing project blocks handoff. The title and optional description must each fit on one line. The T08 draft had only Friday at 9 and MOCK as filled settings, no per-run approval step and one required Approver to go live. |
| P07 · Delivery | Chat and the **Destination** editor explain supported choices. **Explain the plan here** describes the plan. A request to keep it private suppresses the setup and drafting actions. This card cannot post on a schedule to chat or a Teams channel. |
| P08 · Conversation | T03 explored options without drafting. T15 offered two different examples. T16 showed the seven-day interpretation as a suggestion. T17 explained the release case. T18 named where to check the single connection problem. |
| P09 · Slow answers | The eight-second message explains how to leave and return. A timeout keeps the plan or draft target and supports retry with the same key. Timing separates feedback, answers and completed drafts. |
| P10 · Temporary failures | A forced 503 on `/planner/check-part` blocked setup. **Retry check** submitted the identical destination text and the real endpoint returned 200. Tests reject late validation of an older value. |
| P11 · Accessible editors | Chrome exposed one named group, linked button and focused textbox for each of Watch, Then and Destination. Enter opened the editor and Escape returned focus. Axe reported zero violations in the tested main regions. |
| P12 · Unicode | The Portal and API accepted 1,999 and 2,000 code points after trimming. The 2,001-character paste stayed intact and unsent. The boundary cases included 🛠. |

## Confirming the Jira preview

A successful HTTP status can hide a failed plan. An earlier replay of T13 and T14 returned `200` from `/api/v1/builder/plan` with `decision: model_problem`. The model supplied inputs and omitted the ordered steps. The prompt now explicitly asks for those steps. The validator still rejects an incomplete answer. See [the runtime regression](../../../agent-runtime/tests/test_drafting.py).

In T13 and T14, both previews returned `new_agent` for MOCK, with a Jira search and one ticket proposal. Neither had missing tools or card problems. **Set it up** became available. The separate GitHub example in T17 returned `use_one` for the saved version checker. A separate browser test injects that version checker into the Jira report. The Portal keeps the report and offers **Try again**. A matching second response restores setup.

For a single Jira report with a confirmed search project, the preview checks the tools, their order and any project the agent supplies. The Operator still reviews what the steps say. These checks cannot prove that arbitrary prose implements every filter.

For a separate end-to-end check I repeated T13, named the report “TEST - please ignore: Weekly bug report” and selected **New Jira ticket in MOCK** in the Destination editor. **Set it up** returned HTTP 201 and a `can_run` safety grade. A new read of the [saved report](jira-report.png) returned version 1, state `draft`, Monday at 09:00 and no next run. Its layout included **Ask an Approver** before **Create ticket** and a **Nothing to change** branch. The grade says the layout can run. This test stopped before deployment or any ticket creation.

In the [reminder screenshot](weekly-reminder.png) the workflow name ends in 5 after repeated tests. I checked the saved proposal in PostgreSQL. Its title was exactly “Weekly housekeeping” and its Jira project was MOCK.

## Time to a visible answer

Chrome recorded local User Timing entries with a route and duration. No question text, account or draft ID is attached. The table shows milliseconds and uses nearest-rank percentiles. There were 106 Planner answers and one explicit draft handoff. A completion is measured from the same button press as its acknowledgement.

| Browser event or answer route | Count | Median | 95th percentile | Maximum |
| --- | ---: | ---: | ---: | ---: |
| First waiting feedback | 106 | 11 | 33 | 711 |
| First response | 107 | 440 | 1207 | 2812 |
| First usable content | 107 | 440 | 1396 | 2867 |
| Completed draft | 1 | 2866 | 2866 | 2866 |
| `reply` | 56 | 436 | 1610 | 2812 |
| `setup_card` | 39 | 403 | 1107 | 1111 |
| `draft_started` | 1 | 595 | 595 | 595 |
| `question` | 8 | 782 | 1207 | 1207 |
| `abilities` | 1 | 123 | 123 | 123 |
| `decided` | 1 | 55 | 55 | 55 |
| `needs_me` | 1 | 721 | 721 | 721 |

Usable content excludes an offline response, a generic failure to understand and the acknowledgement that drafting started. An answer or a specific clarification qualifies. The replay checks its meaning separately. No first response crossed 10 seconds in this run. Chrome recorded 575 API requests, zero unexpected HTTP errors and zero console warnings or errors.

For a separate delay test I held the reply, opened Workflows and returned to Home. The original answer appeared after 9.66 seconds and the Planner received one request. A scripted timeout also preserved the active task, key and unsent next question.

## Regression coverage

| Check | Outcome |
| --- | --- |
| Agent runtime, full pytest suite | 10,754 passed with the repository mock model and eval workflow mounted read-only. The 13 warnings came from the structured output and retry dependencies. |
| Platform API, 48 pytest files against PostgreSQL | 2,270 passed and one existing expected failure. Includes 11 local invariant files. |
| Portal, complete Vitest suite | 4,091 passed in 222 files. |
| Desktop Chrome, Playwright specs 26 to 29 | 49 passed on one worker. Includes the same-revision approval conflict and delayed retries. |
| Static and build checks | Ruff lint and format, Pyright, seven import boundaries, ESLint, TypeScript and the production build passed. The exported schemas match the checked files after normalising line endings. |

The expected failure is [I20](../../../platform-api/tests/test_one_deploy_request.py). Eight simultaneous deploy requests on different drafts can exhaust the builder connection pool. That test remains marked as a strict expected failure. No Cosmos DB emulator or live integration suite ran. Vite flagged the main JavaScript chunk at about 1 MB after minification.

For developer verification, run the full runtime suite with `uv run pytest` in the Linux test environment. The API selection covers the Planner, draft, approval, deployment, settings and contract tests plus local invariants. Run `npm test -- --maxWorkers=2`, `npm run lint` and `npm run build` from `portal` with the locked dependencies installed.

## Repeating the checks

Use the practice environment. Open a fresh browser context for each conversation. Keep the same desktop user, wait for a reply before the next turn and follow each `check` in [replay.json](replay.json). T05 adds one keyboard selection to the 105 written turns. Only T08 prepares a draft during these 18 conversations. Open that same draft for T09 and T10. Leave the draft unpublished. Check for unexpected requests in the Network panel. In T13, T14 and T17 also inspect the decision and steps returned by `POST /api/v1/builder/plan`.

For the approval race, use two Operators on a disposable draft. In the editor session inspect the changes endpoint and re-read the pending approval after every turn. The API tests also reject a question submitted directly to the change endpoint even when the caller knows the current approval ID.

The repository contains the automated checks in these locations.

- [Planner and reminder conversations](../../../agent-runtime/tests/test_planner_desktop.py) and [handoff to the drafter](../../../agent-runtime/tests/test_reminders.py)
- [Draft changes and approval races](../../../platform-api/tests/test_drafted_workflows.py), [current draft facts](../../../platform-api/tests/test_open_draft.py) and [the saved plan](../../../platform-api/tests/test_planner_task_state.py)
- [Chat state and retries](../../../portal/src/screens/home/scenarios.test.tsx), [desktop conversations](../../../portal/e2e/live/28-planner-conversation.live.ts) and [card interactions](../../../portal/e2e/live/29-planner-card.live.ts)

The desktop tests used one Chrome worker and a local Vite server. For an equivalent run with the repository’s Playwright config and Chromium, start Vite in `portal` with `npm run dev -- --host 127.0.0.1 --port 19174 --strictPort`. Run the following in a second PowerShell window in `portal`. These four specs intercept application calls. The broader live suite can write to connected systems.

```powershell
$env:BASE_URL = 'http://127.0.0.1:19174'
npx playwright test --config e2e/live/playwright.config.ts 26-planner-retry 27-chat-drafted-card 28-planner-conversation 29-planner-card --workers=1
```

## Limitations

- The approval replay verified the pending request, revision, absence of a drafting job and preserved input. The two database contexts commit separately. Tests cover a competing decision and exceptions while staging either operation. Crash recovery between those commits was outside the exercise.
- The browser checks covered keyboard navigation and Chrome’s accessibility tree. They did not include a human screen-reader session or mobile devices.
- The deliberate 409, injected 503 and rate-limit response are separate from the normal replay. The 503 retry returned 200, and the paced reminder test completed with the existing rate limit.
- These are local measurements with practice data. Model load, connection latency and the mix of prompts will change them.
