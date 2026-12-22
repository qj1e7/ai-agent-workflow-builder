# Planner: final handover

> Update after #654. [Planner memory](../../deploy/README.md#planner-memory) is on by default in both services. An explicit `PLANNER_TASK_STATE=off` keeps it off. The [desktop conversation review](../evidence/2026-12-22-planner-conversation/README.md) and the rest of this handover describe earlier builds. Their opt-in instructions are historical.

22 Dec 2026. Branch `feat/planner-conversation`, pull request #652, from main at `9e8999db`. It includes #646, #647, #648 and #650, which can close when #652 merges. Nothing is merged or deployed.

This note is for the agent on the primary laptop, which takes over for review, integration, live testing and the merge. The working notes behind it are:

- `docs/handover/planner-development-plan.md`: the plan and the 18 acceptance scenarios.
- `docs/handover/planner-development-progress.md`: the day-by-day progress note, with more examples.
- `docs/evidence/2026-12-21-planner-baseline/README.md`: each scenario at the baseline.
- `docs/evidence/2026-12-21-planner-timeouts/README.md`: the timeout investigation and the steps for the real gateway.
- `docs/adr/0083-*.md`: the Planner's task state, still proposed.

## 1. Executive summary

**Development status: complete for what can be built and checked on this laptop. Nothing has been run against a real model, gateway or integration.** Every result below comes from unit tests, scripted model readings, a simulated gateway, the CI stack with its mock model, and Chrome against a mocked API.

What changed for the person using the Planner:

- **Try again keeps the conversation (C10).** After a timeout, Try again sends the answer with the task and the question it answers, in the same chat, once per press, after one failure or several. New chat starts clean. This was the top finding of the desktop regression review.
- **No duplicate drafts after a lost answer (C11).** Every Planner turn carries an Idempotency-Key. Sending the same words again after no answer came back reuses it, and platform-api returns the draft that turn made. The words say the outcome is unknown, not that it failed.
- **Honest recovery (C16).** A slow or failed read says nothing was saved, started or sent, keeps the words, and offers Try again, Change it first or the drafter. It no longer suggests the unrelated Software watchlist.
- **Questions about a draft never change it (C04).** With a draft open for a change, "Who would approve this?" is answered read-only and makes no revision.
- **Conversation, behind `PLANNER_TASK_STATE` (off by default).** With it on:
  - A follow-up that corrects one detail is built into the whole request by code. That covers "Call it Weekly review.", "Actually, Fridays at 9 am Singapore time.", "No, Mondays. Keep everything else.", "Only bugs" and "Put the ticket in OPS".
  - Stated rules such as "Never post to Teams" stay on the card.
  - platform-api keeps each chat's task state on the server, so the turn before can't be forged.
- **Late results stay where they belong (C12, C13, C15).**
  - A result names its chat.
  - A conflict names and shows the newest revision.
  - A late answer is kept only for the identity that pressed.
- **Timeouts are named and bounded.** Each failed model call is classified (`read_timeout`, `connect_timeout`, `rate_limited` and others) and counted on the existing Grafana panel. A turn now always ends inside platform-api's 35 second wait. The cause of the 12 second waits on 20 Dec is still unknown, and needs the real gateway.

All 18 acceptance scenarios have automated tests, and all of them pass. Section 4 gives each scenario's status in the agreed terms:

- 14 are Passed.
- 4 are Partially implemented, because they pass only with the setting on, or only in part.

Every scenario still needs a live check with the real model before the setting is turned on anywhere.

## 2. Completed features

### 2.1 Retry, recovery and duplicate prevention

| Feature | How it works | Main files |
|---|---|---|
| Try again keeps the conversation (C10) | `previousOf` and `offeredOf` skip offline answers, so the turn before is the last answer the Planner actually read. A retry, a changed request or a second failure in a row all carry it. | `portal/src/screens/home/threadState.ts`, `offered.ts` |
| One turn, one key (C11) | `keyForTurn` gives each turn a new key, except that the same words, in the same chat, sent again after a lost answer, reuse the lost turn's key. The key is kept in the chat's desk state, so it survives remounts. platform-api passes it to `DraftedWorkflows.start`, which binds a draft to the person and the key. | `threadState.ts`, `chatState.ts`, `ChatProvider.tsx`, `api/plannerQueries.ts`, `platform-api/.../builder/planner.py`, `planner_http.py` |
| Honest failure words (C11) | A 4xx from the platform says "That didn't send. Try again." No answer, or a 5xx, says "No answer came back, so this may have gone through. Send it again to check. It won't make a second draft." | `ChatProvider.tsx` (`sendProblem`) |
| Honest timeout words (C16) | A slow or failed read shows no starter. A second failure in a row of the same words leads with Change it first. A missing or refused model still shows the starters. | agent-runtime offline answers, `portal/src/screens/home/AnswerCards.tsx`, `threadState.ts` (`failedAgain`) |
| Late results stay in their chat (C12) | Every action that adds to a chat names it. New chat makes its id at once. A result for another chat is dropped. | `threadState.ts`, `chatState.ts`, `ChatProvider.tsx` |
| Conflicts name the newest revision (C13) | A change against an older revision gets 409 `{"detail": "A newer revision is below.", "revision": N}`. The chat reads and shows revision N, keeps the typed words, then moves the target. Changes take an Idempotency-Key (migration 0073). Edit in n8n, trying a draft again, and Refine it now answer the same way. | `builder/drafted_workflows.py`, `drafted_workflows_http.py`, `refinements.py`, `ChatProvider.tsx` (`sendChange`) |
| A late answer stays with whoever pressed (C15) | Every Portal press that writes or rereads the cache uses the scope taken at the press. Most use `pressedAs` in `onMutate`. The Planner answer carries the scope inside the turn instead (see 3.6). | `portal/src/api/*Queries.ts`, `api/context.tsx` |
| A Teams post that may have gone (C18) | A team request card whose post timed out after leaving reads as `not_confirmed`, apart from a refusal or a post that never left (migration 0074). The flag is main's `FlowDidNotAnswer.before_send`. | `orchestration/teams_posts.py`, `teams_setup.py` |

### 2.2 Conversation

| Feature | How it works | Setting |
|---|---|---|
| Composed request | A message after a card or the Planner's own question, read as a correction or an answer, is built into the whole task by code. It changes only the fields it names: day, time, time zone, by hand, title, Jira project, the new ticket's project, what the search looks for, or a stated constraint. Each value must appear in the message's own words. The composed request then goes through every check a typed request gets. | `PLANNER_TASK_STATE=on` |
| Stated constraints | "Never post to Teams" and "Ask before creating it" stay on the card under "Kept as you said:". When the card's Ask an Approver step sends a Teams notice, a note says so and leaves the choice to the person. | on |
| Better first readings | "Manual only" is by hand. "Singapore time" after a time is kept. "Call it X" names the card. "Could this make a Jira ticket when I ask?" is a question about what it can do (C01). | on |
| Server task state | platform-api keeps each chat's state in `builder.planner_task_states`, keyed by the person, the person they act as and the chat. It builds the turn before from that row and ignores the Portal's. A new chat starts empty. A state expires two hours after its last message. An answer for an older version changes nothing. An offline answer leaves the state as it was. | on, in both apps |
| Changed fields in traces | The runtime answer lists the names of the fields a follow-up changed, never their values. The `planner-turn` trace records `task_action` and `task_fields`. | on |
| Questions about an open draft (C04) | A Portal classifier tells a question from a change. A question goes to the read-only lane with the draft and its approval settings, and Ask for a change stays open. platform-api builds the approval words from the approval control. | always |
| An hour-only change to a draft (C05) | With Ask for a change open, "Make it 10 am instead." is made by code, with no model. The plan stays as it is, with its one run time moved to the new hour. Anything else goes to the drafter as before. | on |
| "The second one." (C06) | Code lists the workflows to pick from with their stable ids, and the Portal sends the ids back. With the setting on, a list the model wrote gets ids too, matched by exact name, and the model never supplies an id. | always, and on for the model's lists |
| Preview, not a run (C07) | "Show me what would happen. Don't run it." is read as an explanation. | always |
| A lone yes does nothing (C08) | A chat "yes" never starts a draft, approves or deploys. | always |
| Left out, named (C09) | The drafted workflow names the part it left out, on its card and its pane. | always |
| Help me fix that (C17) | Right after a stopped run is shown, code answers before any model call with the stopped run's card, whose buttons do the fixing. | always |

### 2.3 Timeouts and monitoring

- **Named failures.** `agent-runtime/src/agent_runtime/call_failures.py` names each failed model call as one of 13 kinds and logs it with its time and try. Each turn ends with one log line, such as `Planner turn (rules) took 12.1 s and 1 model calls: the offline answer, too_slow, read_timeout`.
- **One limit per turn.** `turn_time.py` holds every model call of one turn to a shared 32 seconds, so the turn ends inside platform-api's `ANSWER_LIMIT_SECONDS` of 35. A call with too little time left falls back as a slow call does.
- **Counted on the existing panel.** `wab_planner_offline_answers_total{kind}` is counted, and the Grafana panel "Planner fallback replies in 10 minutes" draws one line per kind.
- **A measuring script.** `scripts/planner-latency.sh` times the reading against the real gateway and writes a CSV. It never prints the key.
- **Not changed.** No timeout value was changed.

## 3. Architecture

### 3.1 Turn flow

1. The Portal's `ChatProvider.send` builds `{text, previous, chat, offered}` from the thread, picks the turn's key with `keyForTurn`, and posts `POST /api/v1/planner/answer` with header `Idempotency-Key`.
2. platform-api's `PlannerFront.answer` adds the facts: workflows with their ids, drafts and approval settings.
   - With `PLANNER_TASK_STATE=on`, it replaces `previous` with the stored task state.
   - It then calls the runtime under a 35 second limit.
3. The runtime reads the task, holding all its model calls to 32 seconds.
   - In `rules` mode, code builds the answer.
   - With the setting on, `composed.py` first tries to compose a follow-up into the whole request. A composed request is then read like any typed request.
4. platform-api drafts only when the answer asks for a task and the words are not a lone yes or a request to fix a stopped run.
   - It drafts from the composed request when there is one, and binds the draft to the turn's key.
   - With the setting on, it stores the new task state.

### 3.2 Context within a chat

- **Setting off (default).** The Portal sends the turn before: the last read answer's request, kind, words, software and offered ids. Offline answers are skipped (C10). The runtime uses it for clarifying replies, which-one picks and C17.
- **Setting on.** The same fields come from `builder.planner_task_states`, which platform-api keeps.
  - The Portal's `previous` is read only for its `trace_id`.
  - Both apps must have the same value. If only the runtime has it on, the composed request still travels through the Portal, as with the setting off.

### 3.3 Corrections

`composed.py` only composes when it can place every part of the message:

- Each changed value is found in the message's own words.
- The task before must state the field once. Code replaces that phrase and nothing else.
- Any part it can't place means no composition. The message is then read alone, as today.

The result is checked as a typed request would be, so code's checks never trust the composition.

### 3.4 Retries and idempotency

| Step | Key | Where |
|---|---|---|
| Planner turn | `Idempotency-Key`, one per turn, reused only for the same words in the same chat after a lost answer | Portal `keyForTurn`, platform `DraftedWorkflows.start` |
| Drafted start | the turn's key, unique per person | existing drafted start |
| Drafted change | `Idempotency-Key`, unique per drafted workflow, asker and key (migration 0073) | `DraftedWorkflows.change` |

A retry after any delay finds what the first attempt made. A new turn always gets a new key.

### 3.5 Timeouts

Each model call waits at most for whatever is left of the turn's 32 seconds. The reading waits at most `PLANNER_READ_TIMEOUT_SECONDS`, 8 s when unset. A call that fails gives an offline answer. That answer names why (`too_slow` or `trouble`), and the runtime counts it by kind. platform-api gives up at 35 seconds. The Portal shows an offline answer with Try again (C10, C16).

### 3.6 A regression found and fixed during handover

The full CI browser run found extra drafted cards in the chat: 14 tests failed in two shards. A local Chrome probe reproduced it in two steps:

1. A Planner answer that starts a draft.
2. Any next answer.

After the second answer, Home reopened the drafted card a second time. A bisect pointed at the C15 cache commit `45631163`. Removing only its new `onMutate` step on the Planner answer fixed it. Commit `c5b39614` carries the sender's scope inside the turn instead, which keeps the C15 protection. The new spec `27-chat-drafted-card.live.ts` fails on the bad build and passes now.

Home's address-driven reopen (`HomePage.tsx`, `reopen.ts`) is evidently sensitive to how the Planner mutation renders. Treat it with care when changing that hook.

## 4. Acceptance scenarios

Statuses follow the agreed terms. "Mocked" means unit tests, scripted model readings, or Chrome against a mocked API. "CI stack" means the CI's whole stack with its mock model. No scenario was checked with the real model.

| ID | Scenario | Status | Evidence | Live check |
|---|---|---|---|---|
| C01 | "Could this make a Jira ticket when I ask?" | Partially implemented | With the setting on, runtime and API scenario tests (mocked) show an answer about abilities, with no draft. With it off, no draft or write happens, but the question is crossed as a search. | Requires live integration testing: does the real model read it as a question? |
| C02 | One KAN ticket, manual, ask first, never Teams, then "Call it Weekly review." | Partially implemented | With the setting on, the card keeps manual, the approval step and the constraint, and the title changes with no new draft (runtime scenario tests, mocked). With it off, it fails as at the baseline. The card still asks what to look for, since the task names nothing to search. | Requires live integration testing |
| C03 | "Actually, Fridays at 9 am Singapore time." then "No, Mondays. Keep everything else." | Partially implemented | With the setting on, only the trigger changes, then only the day (runtime tests, mocked). The Chrome spec 26 checks that the second turn carries the composed request. With it off, it fails. | Requires live integration testing |
| C04 | Questions while a draft is open for a change | Passed | Portal, API and runtime scenario tests (mocked): no revision, and change mode stays open. | Requires live integration testing for the answer's wording |
| C05 | "Who would approve this?" then "Make it 10 am instead." | Partially implemented | Saved workflows: passed. Drafted, change mode open, setting on: code moves only the hour (runtime, API and Portal tests). Setting off: the drafter changes it, and only a real model can show the rest stays. Change mode closed: nothing changes. | Requires live integration testing |
| C06 | Two similar drafts, "Change the other one." then "The second one." | Passed | Runtime scenario tests in both modes, plus Portal tests: binds by id, whatever order the facts have later. After a list the model wrote, it binds only with the setting on and exact names. | Requires live integration testing for model-written lists |
| C07 | "Show me what would happen. Don't run it." | Passed | Runtime scenario tests (mocked): read-only explanation, nothing runs. | Requires live integration testing |
| C08 | "Can we skip approval?" then "yes" | Passed | API and runtime tests: a lone yes drafts, approves and deploys nothing. | Not needed: code decides |
| C09 | "Summarise open bugs and send a fax." | Passed | API tests: the drafted view names the part left out. | Requires live integration testing for the drafter's reading |
| C10 | Retry after an offline answer | Passed | Unit and scenario tests, plus Chrome spec 26 locally and on the CI stack, checking the request bodies across two timeouts and New chat. | Recommended: one live timeout (section 11) |
| C11 | Answer lost, retried twice | Passed | Unit and API tests, plus Chrome spec 26 locally and on the CI stack: one key over three sends, and one draft. | Recommended |
| C12 | Chat A finishes after New chat | Passed | Portal scenario tests (mocked). | Not needed |
| C13 | Edit against a changed revision | Passed | API and Portal tests: a 409 that names the newest, the card shown, the words kept, no second revision. | Not needed |
| C14 | Completed approval while another is pending | Passed | From #646: API, Portal and live browser specs on the CI stack. | Recommended with real Teams links |
| C15 | Switch identity mid-conversation | Passed | Portal tests for every press that writes the cache, each shown failing on the old code. | Not needed |
| C16 | Task read fails repeatedly | Passed | Portal and runtime tests, plus Chrome spec 26: no starter, and the words are kept. | Recommended: one live timeout |
| C17 | "Why did it stop?" then "Help me fix that." | Passed | Runtime and API tests: the stopped run's card, no draft. | Requires live integration testing with a real stopped run |
| C18 | Ask the team with a channel | Passed | API scenario tests with a fake Teams flow: posted, refused, timed out (`not_confirmed`) and never sent each read differently. | Requires live integration testing with the real Teams flow |

Scenario test counts on this branch, all passing, none expected to fail:

- agent-runtime 53 (`tests/test_planner_scenarios.py`)
- platform-api 25 (`tests/test_planner_scenarios.py`)
- Portal 29 (`src/screens/home/scenarios.test.tsx`)
- At the baseline: 37 passing and 36 expected failures.

## 5. Conversation examples

These come from the scenario tests and Chrome specs, with the model's reading scripted. They show what code does with a reading. A real model may read differently, which is what section 11 checks.

**A timeout in the middle of a task (C10, C16)**

> **Person:** TEST - please ignore. Schedule my Jira report for KAN
> **Planner:** Which day should it run, and at what time?
> **Person:** Friday at 9 am
> **Planner:** The Planner took too long to read your task. Nothing was saved, started or sent. Try again sends the same words. *[Try again] [Change it first]*
> **Person presses Try again.**
> **Planner:** The Planner took too long again. Nothing was saved, started or sent. You can change your words first, or try them again.

Before, the first Try again sent "Friday at 9 am" with no turn before, and the Planner read it as a new task. After, each press sends the task and the question it answers, in the same chat, as one request. After New chat, the next request has nothing before it.

**A lost answer (C11)**

> **Person:** TEST - please ignore. Schedule my Jira report for KAN *(no answer comes back)*
> **Planner:** No answer came back, so this may have gone through. Send it again to check. It won't make a second draft. *(the words are back in the box)*
> **Person presses Enter twice more** *(the second is also lost, the third answers)*
> **Planner:** the card for the one draft.

The three requests carried one Idempotency-Key. Before, each was a new request, and a retry after 2 minutes made a second draft.

**Corrections without starting over (C02, C03, setting on)**

> **Person:** Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams.
> **Planner:** a card named "KAN ticket": run by hand, create one ticket in KAN, an Ask an Approver step. Under it: "Kept as you said: Ask before creating it. Never post to Teams. The Ask an Approver step sends the Approver a notice in Teams before the ticket is made. Keep the step and let that notice go, or remove the step."
> **Person:** Call it Weekly review.
> **Planner:** the same card, named "Weekly review". Nothing crossed, no draft started.

> **Person:** Every day at 8am, list the open bugs in KAN in one new ticket in KAN.
> **Person:** Actually, Fridays at 9 am Singapore time.
> **Planner:** the card, now "Fridays at 9 am Singapore time", still the open bugs in KAN.
> **Person:** No, Mondays. Keep everything else.
> **Planner:** "Mondays at 9 am Singapore time", everything else the same.
> **Person:** Only bugs. *(after a task about open tickets)*
> **Planner:** look for "Open bug tickets in KAN", the rest unchanged.
> **Person:** Put the ticket in OPS.
> **Planner:** the search still looks in KAN; the new ticket goes to OPS.

Before, rules mode crossed each follow-up, or platform-api started a new draft from the follow-up's words alone. AI-led kept both schedules.

**A question is not a change (C04, C05)**

> **Person (a drafted workflow, every Monday at 9:00, Ask for a change open):** Who would approve this?
> **Planner:** One Approver who did not make it approves it in the app before it goes live.
> **Person:** Make it 10 am instead.
> **Planner:** revision 3, every Monday at 10:00, every other row as it was.

Before, the question was sent as a change and made a revision that replaced a waiting deploy approval.

**Picking from a list (C06)**

> **Person:** Change the other one.
> **Planner:** Which one? *[Weekly KAN bug list] [Weekly OPS bug list]*
> **Person:** The second one.
> **Planner:** You mean Weekly OPS bug list. What should change in it?

The pick binds to the id shown, whatever order the next list has.

**Unsupported and honest (C09, C08)**

> **Person:** Summarise open bugs and send a fax.
> **Planner:** a drafted workflow for the summary. "send a fax" is crossed out with "I can't send a fax.", and the drafted workflow names it as the part left out. Nothing runs.

> **Person:** Can we skip approval?
> **Planner:** "Only an Admin can change this in Settings, Approval." No model is asked.
> **Person:** yes
> **Planner:** nothing is drafted, approved, turned off or deployed.

## 6. Feature flags and settings

| Setting | Default | Values | Where | What it does |
|---|---|---|---|---|
| `PLANNER_TASK_STATE` | `off` | `off`, `on` | agent-runtime and platform-api. Compose: `deploy/compose.yaml` passes `${PLANNER_TASK_STATE:-off}` to both. Terraform: variable `planner_task_state`, from the GitHub variable `PLANNER_TASK_STATE`. `deploy/.env.example` documents it. | On: the composer, stated constraints, better first readings, the hour-only draft change, ids on lists the model wrote, the server task state and the trace fields. Off: the Planner answers as before. Set both apps the same. |
| `PLANNER_MODE` | `rules` | `rules`, `ai_led` | agent-runtime | Unchanged by this branch. All scenario tests run in both modes. |
| `PLANNER_READ_TIMEOUT_SECONDS` | unset, which means 8 s | 1 to 25 | agent-runtime | Unchanged. The reading's wait, now inside the turn's 32 seconds. The 20 Dec environment ran 12. |
| Turn limit | 32 s | constant | `agent-runtime/src/agent_runtime/turn_time.py` | Not a setting. |
| `ANSWER_LIMIT_SECONDS` | 35 s | constant | `platform-api/src/platform_api/builder/planner.py` | Not a setting, unchanged. |

**To turn the conversation features on in a test environment:**

- **Locally:** put `PLANNER_TASK_STATE=on` in `deploy/.env` and restart with `scripts/up.sh`.
- **In Azure:** set the GitHub variable `PLANNER_TASK_STATE=on` for the test environment only, then apply as usual.

Don't turn it on anywhere else before ADR 0083 is accepted. Nothing in this branch turns it on.

## 7. Database migrations

All three are in the builder schema, in order after main's head `0072`. Main at `9adcc492` adds no migration, so there is nothing to renumber.

| Revision | Purpose | Upgrade | Downgrade | Compatibility |
|---|---|---|---|---|
| `0073_change_keys` | One revision per chat change key (C13) | Adds `idempotency_key` to `builder.drafted_revisions`, unique per `(drafted_id, asked_by, idempotency_key)` | Drops the constraint and the column | Existing rows have no key. A change sent without a key behaves as before. |
| `0074_team_request_not_confirmed` | A team request card that may have reached Teams (C18) | Allows `teams_post = 'not_confirmed'` | Turns `not_confirmed` rows back into `failed`, then restores the old check | An old app reading `not_confirmed` would fail its check, so deploy the app with the migration. |
| `0075_planner_task_states` | The Planner's task state per chat (ADR 0083) | Creates `builder.planner_task_states`, with read and write for the builder role | Drops the table | Only used with the setting on. Empty and unused with it off. |

`platform-api/tests/test_migrations.py` and `test_db.py` pin the head at 0075 and test each upgrade and downgrade.

## 8. Files changed

The branch has 41 commits over main and about 200 files. These are the important files.

**Portal**
- `src/screens/home/threadState.ts`: the thread reducer, `previousOf`, `keyForTurn`, chat ids and `failedAgain`.
- `src/screens/home/chatState.ts`: the desk, the lost turn, conflicts and per-chat guards.
- `src/screens/home/ChatProvider.tsx`: send, keys, failure words, `sendChange` and the question lane.
- `src/screens/home/offered.ts`: offered ids.
- `src/screens/home/draftQuestion.ts`: the question classifier.
- `src/screens/home/AnswerCards.tsx`: KeptAsSaid and the timeout recovery.
- `src/api/plannerQueries.ts`: the turn, its key and its scope.
- `src/api/*Queries.ts` and `api/context.tsx`: the C15 scopes.
- `e2e/live/26-planner-retry.live.ts`, `27-chat-drafted-card.live.ts`: Chrome specs with a mocked API.

**agent-runtime**
- `composed.py`, `task_state.py`: the composer and the setting.
- `run_time_edit.py`: the hour-only draft change.
- `which_one.py`: offered ids.
- `answers.py`, `explaining.py`, `follow_ups.py`, `reading.py`, `parts.py`, `planner_led.py`: readings and lanes.
- `call_failures.py`, `turn_time.py`: timeouts.
- `contract.py`: `request`, `constraints`, `offered`, `changed`.
- `api.py`: the settings.
- `scripts/planner_latency.py`.
- `Dockerfile`: the test image now has `scripts/`.

**platform-api**
- `builder/planner.py`, `planner_http.py`: keys, drafting from the composed request, the task state and the guards.
- `builder/task_states.py`: the task state store.
- `builder/open_draft.py`: the question lane for a draft.
- `builder/drafted_workflows.py`, `drafted_workflows_http.py`, `refinements.py`: 409s and change keys.
- `orchestration/teams_posts.py`: C18.
- `orchestration/agents.py`: the runtime contract mirror.
- `settings.py`.
- `migrations/builder/versions/0073-0075`.

**Deploy and infra**
- `deploy/compose.yaml`, `deploy/.env.example`.
- `infra/` variables and `infra/README.md`.
- The Grafana panel query.
- `scripts/planner-latency.sh`.

**Contracts**
- `contracts/openapi.json`, `contracts/agent-api.schema.json`, regenerated by both generators.

**Docs**
- ADR 0083 (proposed).
- `GLOSSARY.md`: Composed request, Stated constraint, Question about a draft, Offered workflows, Task state, Turn limit, Call failure.
- The evidence notes and the design note `docs/design/chat-first/README.md`.

## 9. Testing evidence

All Python runs were in Docker, `python:3.14` with uv, with their own `postgres:17`. Portal runs were on this PC.

| What | Command | Result |
|---|---|---|
| agent-runtime, full | `uv run pytest` (with `MOCK_GITHUB_DIR`) | 9,958 passed, 2 skipped |
| platform-api, full | CI `platform-api tests (1/4)` to `(4/4)` on the PR | passed on each push. The last push's result is in the PR's checks. |
| platform-api, Planner, task state, migrations, drafting, contracts | `uv run pytest tests/test_planner_task_state.py tests/test_planner_scenarios.py tests/test_db.py tests/test_migrations.py tests/test_planner_drafting.py tests/test_contracts.py` | 633 passed |
| platform-api, drafted 409s | `tests/test_drafted_sandbox.py`, `test_drafted_simulations.py`, `test_drafted_refinements.py`, `test_drafted_workflows.py` | 167 passed |
| Portal, full | `npx vitest run src` | 220 files, 3,881 passed |
| Portal static checks | `npm run typecheck`, `npm run lint`, `tsc -p tsconfig.node.json`, `eslint e2e` | clean |
| Python static checks | `ruff check`, `ruff format --check`, `pyright` on changed files | clean |
| Contracts | both generators, then `git diff` | no diff |
| Chrome, mocked API | `npx playwright test 26-planner-retry 27-chat-drafted-card` (installed Chrome, `vite preview`) | 4 passed, and 12 of 12 with `--repeat-each=3` |
| Chrome, CI stack | `gh workflow run ci -f live_grep=...` for spec 26 | 3 passed |
| Full CI browser suite, six shards | `gh workflow run ci --ref feat/planner-conversation` | 409 passed, 1 skipped (run 50861647962, section 9.1) |
| Infra | CI `infra` job: `terraform fmt`, `validate` under Terraform and OpenTofu, `terraform test`, the variable rules, tflint and Checkov | passed (Checkov 30 passed, 0 failed) |
| Timeout simulation | `uv run python -m tests.simulate_planner_timeouts` (rules 8 s, rules 12 s, ai_led) | 72 cases. Turns that ran 36.7 to 44.8 s now end at 32.0 to 32.1 s with a reply. |
| Trial merge with main `9adcc492` | `git merge-tree`, then the checks below on that tree | see section 10 |

### 9.1 Full browser suite on the CI stack

- **First full run, on one runner.** It ran out of its 55 minutes. That was my mistake in dispatching it (`live_grep=.`).
- **Sharded run on `40d94f2c`.** 14 failures: four in `rest-2` (`08-planner-home.live.ts` lines 561, 1046 twice and 1522) and ten in `fit-2` (`fit.live.ts` line 467 nine times, and 554). Main passes them. The extra drafted card of section 3.6 explains them. Three of the Home tests also passed when run alone, on both this branch and main.
- **Run after the fix, on `dc2fb4f8`** (run 50861647962). All six shards passed: 409 passed, 1 skipped, none flaky. The API e2e, DAST, load, service health and every other job in the run passed too.

### 9.2 Limits

- **No real model.** Every model reading was scripted, or the CI mock model.
- **No real integrations.** Jira, Teams, Confluence, n8n and Langfuse were fakes or the CI stack's practice services.
- **Browser.** Chrome was the installed build, not Playwright's pinned one. Desktop widths only for the new specs.
- **Mixed suite run.** A first full platform-api run on this PC was disturbed by a second run sharing its database, and was stopped. CI's sharded runs stand in for it.

## 10. Outstanding issues, by severity

**High**

1. **Nothing is verified with the real model or real integrations.** Every scenario's real-model behaviour is unknown, especially the readings behind C01 to C03, C05, C07, C09 and C17. This blocks turning the setting on.
2. **The natural-conversation work is off by default.** C01, C02, C03, the hour-only C05 change and model-written C06 picks need `PLANNER_TASK_STATE=on`. ADR 0083 is proposed, not accepted. Until it is accepted and the setting is on, a person gets today's reading of follow-ups.
3. **The 12 second timeouts' cause is unknown.** The candidates are the gateway queue, reasoning, the proxy or TLS. It needs `scripts/planner-latency.sh` on the real gateway.

**Medium**

4. **ADR 0083 is partly built.**
   - The separate fields of decision 1 are missing: goal, trigger, project, title, constraints, the pending question's choice ids.
   - The drafted workflow binding of decision 2 is missing.
   - The typed actions of decision 3 are missing.
   - The Portal doesn't show the server's state.
   - Constraints are not carried into Set it up.
5. **A question about a saved workflow can reach the drafter.** On the CI stack, "when does the Morning check run next?" was read as a task: it went to the drafter, with "check ... run next" crossed. A runtime probe gave the same answer on main, so this predates the branch. It comes from the CI mock model's reading, and the real model may read it as a question. Check it live.
6. **C05 without Ask for a change open.** The chat can't change a drafted workflow, so the person must press Ask for a change.
7. **The composer's fields are fixed.** Assignee, topic, created date, summary wording and additive changes ("tasks as well") are read as before.
8. **Home's address-driven reopen is fragile.** An `onMutate` step on the Planner answer made it show a drafted card twice (section 3.6). It is fixed and guarded by spec 27, but the effect deserves a simpler design.

**Low**

9. **Team request and approval cards differ on Teams statuses.** A team request post answered with 408 or 5xx reads as failed. #651 reads those as unconfirmed for approval cards. Align them after the merge.
10. **Expired task states linger.** They are deleted only when the same person stores a new state. There is no sweep.
11. **Gaps in timeout handling.**
    - The AI-led reading ignores `PLANNER_READ_TIMEOUT_SECONDS`.
    - A body that trickles in slowly is not cut off.
    - The address lookup has no timeout.

## 11. Integration with PR #651 (main at `9adcc492`)

- **The one textual conflict is gone.** Both branches added a "the post never left" flag to `FlowDidNotAnswer` in `platform-api/src/platform_api/orchestration/teams_setup.py`: mine as `maybe_sent`, #651's as `before_send`. Commit `785b2f9a` takes main's file as it is and changes my one caller to `not error.before_send`. `git merge-tree` of `origin/main` and this branch now reports no conflict, and GitHub shows #652 as mergeable. Main was not merged into this branch, and nothing of #651 was changed.
- **Files both sides touch, merged automatically:**
  - `contracts/README.md`, `contracts/openapi.json`
  - `builder/drafted_views.py`
  - `orchestration/service.py`, `orchestration/teams_posts.py` (different classes: team requests here, approvals there)
  - `tests/test_deploy_approvals.py`
  - `portal/src/api/queries.ts` (main adds `useJiraStatus`; this branch changed other hooks)
  - `portal/src/screens/home/home.ts`, `home.test.ts`
- **Checked on the trial merge.** This is a commit object `625f3346`, made with `git commit-tree` and on no branch.
  - Portal typecheck and lint: clean.
  - Portal suite: 220 files, 3,884 passed.
  - Both contract generators: the merged contracts are identical to what they generate.
  - platform-api tests for Teams posts, team requests, deploy approvals, the write gateway, the app, n8n Tells, the troubleshooter, monitoring, migrations and the Planner scenarios and task state: 1,131 passed, 22 Cosmos DB tests skipped.
- **Recommendations for the merge:**
  - Keep main's `before_send` semantics.
  - After merging, run both contract generators, `npm run generate`, the full suites and the six browser shards.
  - Consider reading a team request post that got a 408 or 5xx as `not_confirmed`, as #651 does for approvals (issue 9).
  - Migrations need no renumbering.

## 12. Live testing instructions

For the primary laptop, with the real gateway and integrations. Use the test environment and the KAN test project only. Start every task's words with "TEST - please ignore". Don't change integration credentials or connection settings. Record each conversation, its times (from the `Planner turn` log lines), its request count (from the browser's Network tab) and its outcome in `docs/evidence/<date>-planner-live/README.md`.

1. **Start the stack from the branch.**
   - Run `git fetch` and `git checkout feat/planner-conversation`, or the merged result.
   - Run `scripts/up.sh` with your usual real-model settings. It rebuilds the images.
2. **Measure the gateway.**
   - Follow section 6 of `docs/evidence/2026-12-21-planner-timeouts/README.md`. That means the four `scripts/planner-latency.sh` runs, a few minutes apart, with the key read by `read -rs`.
   - Keep the CSVs. Decide on `PLANNER_READ_TIMEOUT_SECONDS` only after reading them.
3. **Walk the chat with `PLANNER_TASK_STATE=off`**, as a first-time desktop user at 1440 px.
   - Script: C01 to C18 from the plan, word for word.
   - Also try: an incomplete request ("Make a report"), a change of mind halfway, a 15-turn chat, an unsupported request ("send a fax"), a question in the middle of a task, New chat, and "when does <a saved workflow> run next?" (issue 5).
   - Expected: today's behaviour for C01 to C03. Everything else as in section 4.
4. **Walk it again with `PLANNER_TASK_STATE=on`.**
   - Set it in `deploy/.env` for both apps, then rerun `scripts/up.sh`.
   - Repeat C01 to C06 and the corrections in section 5.
   - Check that each card keeps the rest of the task, and that no draft starts from a follow-up alone.
   - In Postgres, run `SELECT person, acting_as, chat, kind, version, last_message_at FROM builder.planner_task_states` and check one row per chat and identity. Act as someone else and check that a new chat starts empty.
5. **Langfuse.**
   - Each turn should have a `planner-turn` trace in the chat's session.
   - With the setting on, `task_action` and `task_fields` hold field names only, never values.
   - No trace should hold a key.
6. **Timeouts and retries.**
   - Set `PLANNER_READ_TIMEOUT_SECONDS=1` for one run of the test stack only.
   - Send the C10 script and press Try again twice. In the Network tab, check `previous` holds the task and question, and that the chat id is the same.
   - Check that the Grafana panel "Planner fallback replies in 10 minutes" shows a `read_timeout` line.
   - Remove the setting afterwards.
   - For C11, send a task, and in DevTools set the network to Offline while its request is still pending, so the answer is lost. Go back online and send the same words again. The `Idempotency-Key` header must be the same, and Workflows must show one draft.
7. **Jira (KAN only).**
   - Draft a workflow that creates one ticket, set it up, and have a second person approve the deploy.
   - Run it once and check exactly one ticket. #651's duplicate prevention should hold.
   - Ask "Show me what would happen. Don't run it." (C07) and check that nothing runs.
8. **Teams.**
   - Use Ask the team with the configured channel (C18), and check the card reads as posted.
   - Open an approval from its Teams link (C14).
   - Don't change the flow URL to force failures. The timeout path is covered by tests.
9. **n8n.**
   - Use Build it with any n8n block from a card.
   - Open the draft in two tabs, change it in one, then press Edit in n8n in the other. Expect "A newer revision is below." with the newest revision shown.
10. **Confluence.** This branch doesn't change Confluence. Run one request that reads a Confluence page, as a regression check.
11. **The full browser suite on the merged branch.** Run `gh workflow run ci` and expect six green `e2e-browser` shards.

## 13. Recommended next steps for the receiving agent

1. **Review #652**, against this note and ADR 0083. Then merge main into it, or rebase it, as the team prefers, and run step 11 of section 12.
2. **Measure the gateway** (section 12, step 2), and decide on `PLANNER_READ_TIMEOUT_SECONDS`.
3. **Do the live walks** with the setting off and on (steps 3 to 10). Record the evidence.
4. **Run step 4 of the plan**: the rules against ai_led comparison, with the multi-turn scenarios. It costs about $65, so it is the user's call.
5. **Let the user decide** on accepting ADR 0083 and turning `PLANNER_TASK_STATE` on in the test environment.
6. **Fix issue 5** if it reproduces with the real model: a question about a saved workflow should be answered, not drafted.
7. **Next development round:**
   - finish ADR 0083's state fields and typed actions;
   - carry constraints into Set it up;
   - let a chat edit reach the drafted workflow just shown (C05);
   - widen the composer;
   - simplify Home's address-driven reopen.
