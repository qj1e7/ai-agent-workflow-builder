# Planner development: progress and handover

## 22 December 2026, after #654

The Planner now remembers the current task by default. Apply the builder migrations through 0076 and update the Portal, platform-api and agent-runtime together. The [local instructions](../../deploy/README.md#planner-memory) cover the switch and rollback. Keep `PLANNER_MODE=rules` unless the team separately chooses a different mode.

The [desktop conversation review](../evidence/2026-12-22-planner-conversation/README.md) records the earlier opt-in tests, comparisons and remaining limits. The notes below describe the earlier rollout.

## Original handover

21 Dec 2026. Branch `feat/planner-conversation`, from main at `9e8999db` (after #649). It carries the work of #646, #647, #648 and #650, so those pull requests can close when this one merges. Nothing here is merged or deployed.

The final handover, with each scenario's status, the settings, the migrations and the live testing steps, is `docs/handover/planner-final-handover.md`.

This note follows `docs/handover/planner-development-plan.md` and the Planner part of `docs/handover/2026-12-21-desktop-regression.md`. Its details are in two evidence notes:

- `docs/evidence/2026-12-21-planner-baseline/README.md`: the 18 acceptance scenarios before and after.
- `docs/evidence/2026-12-21-planner-timeouts/README.md`: the timeout investigation, with full simulation tables and the steps for the real gateway.

## In short

- **All 18 acceptance scenarios have automated tests, and every one now passes.** The runtime, platform-api and Portal scenario tests have no expected failures left.
  - C01, C02 and C03 pass only with the new setting `PLANNER_TASK_STATE=on`. It is off by default, as proposed ADR 0083 says, so with today's settings those three still behave as before.
  - C05 passes for saved workflows. For a drafted workflow it passes with Ask for a change open and the setting on, where code moves only the hour with no model. Without Ask for a change open, the chat's edit reading never reaches a drafted workflow, so it changes nothing there.
- **The retry that lost the conversation (C10, the top finding of the desktop regression review) is fixed** and checked in Chrome against the real request bodies. Try again now sends the answer with the task and the question it answers, in the same chat, once per press, after one failure or several. New chat starts clean.
- **A Jira task that times out no longer points at the Software watchlist (C16).** The fallback says what happened and that nothing was saved, started or sent. It keeps the words for Try again, Change it first, or the drafter.
- **The timeouts' cause is narrowed, and now visible.** Each failed model call is named (for example `read_timeout` or `connect_timeout`), counted, and drawn on the existing Grafana panel. A real bug was found and fixed: a turn could outlast platform-api's 35 second wait. Where the 12 seconds went on 20 Dec needs the real gateway, so it is handed to the work laptop with a ready script.
- **Nothing here used a real model or a real integration.** Every result comes from fakes, a simulated gateway and Chrome against a mocked API. The real-model checks are listed under "Next steps".

## What was asked, and where each part stands

| Asked | State |
|---|---|
| Priority 1, C10: keep the context on retry, retry in the right chat, no duplicate drafts, keep it over repeated failures, New chat clean, browser check of the payload | Done. Unit, scenario and Chrome tests. The Chrome test fails on the old code exactly as the review saw it. |
| Priority 2, C16: relevant recovery, keep the input, plain words, no unrelated starter, retry or change naturally | Done. |
| Priority 3: timeouts, root cause before changing values, measure before and after, reuse monitoring | Done as far as this PC allows (simulation). No timeout value changed. The real gateway measurement is handed over. |
| Conversation: corrections, follow-ups, remembered details, questions told from requests, honest can'ts, recovery | A first slice, behind `PLANNER_TASK_STATE`. See "Conversation" and "Remaining issues". |
| All other scenarios, C04 to C18 | Done, see the table. |
| Test as a first-time desktop user, with real model where available | Mocked Chrome walks and scripted conversations here. Real-model conversations are handed to the laptop. |
| Keep approvals, permissions and safeguards | Kept. Nothing in the approval gate, safety checker or write gateway changed. A chat yes still approves nothing. |

## Root causes found

- **C10, retry loses context.** `previousOf` in `portal/src/screens/home/threadState.ts` returned null whenever the newest reply was an offline answer, so Try again sent "Friday at 9 am" with `previous: null`. The same applied to the list of workflows offered to pick from (`offeredOf`).
- **C11, a lost answer.** Any failure said "That didn't send. Try again.", even when no answer came back and the platform may have started a draft. The Planner route took no Idempotency-Key, and its same-words check lasted only 2 minutes, so a late retry made a second draft.
- **C16, unrelated suggestion.** Every timeout offered the Software watchlist starter, whatever the person asked, because the fallback had one fixed starter list.
- **The rigid-form feel.** In the default `rules` mode each message was read alone. "Call it Weekly review." or "No, Mondays. Keep everything else." after a card had nothing to attach to: it was crossed, or platform-api started a new draft from those three words. The `ai_led` mode joined two turns only by appending text, so a correction kept both schedules. "Manual only" was not read as by hand. "Never post to Teams" was read as a request to post in Teams. "Ask before creating it" was crossed as a can't.
- **Questions became changes (C04).** With a draft open for Ask for a change, every message went to the changes endpoint, so "Who would approve this?" made a new revision.
- **Timeouts.** See the timeouts section. The 20 Dec incidents were each one reading call that got nothing back within 12 seconds. Separately, the retry added in #642, followed by the question lane, the free reply and its verifier, could take a turn to 36.7 to 44.8 seconds, past platform-api's 35 second wait.

## Changes, by area

### Retry and recovery (C10, C11, C12, C13, C16)

- **Try again keeps the conversation.** `previousOf` and `offeredOf` pass over offline answers, so a retry, a changed request or a second failure still carries the task and the question it answers. New chat starts an empty thread.
- **One turn, one key.** Every Planner request carries an `Idempotency-Key`. Sending the same words again in the same chat, after no answer came back, reuses it. platform-api binds a draft the turn starts to the key, so a retry finds that draft however late it comes, and never finds another person's.
- **Honest failure words.** A refusal from the platform (4xx) still says "That didn't send. Try again." No answer at all, or a 5xx, says "No answer came back, so this may have gone through. Send it again to check. It won't make a second draft."
- **Honest timeout words, no unrelated starter (C16).** "The Planner took too long to read your task. Nothing was saved, started or sent. Try again sends the same words." A second failure in a row says so and leads with Change it first. A missing or refused AI model keeps the starters, as before.
- **Late results stay in their chat (C12).** Every change result names the chat it was sent from. New chat makes its id at once, so nothing late lands in it.
- **Conflicts name the newest revision (C13).** A change sent against an older revision is refused with the newest revision's number. The chat shows that revision's card and keeps the typed words. Changes take an Idempotency-Key too, so a retried change never makes a second revision.

### Conversation (C01, C02, C03, C04, C05, C06, C07, C08, C17)

- **Code composes a follow-up into the whole task (behind `PLANNER_TASK_STATE`).** When a message follows a card or the Planner's own question and reads as a correction or an answer, code builds the new request from the task before. It changes only what the message names: day, time, time zone, by hand, title, Jira project, the new ticket's project, what the search looks for, or a stated constraint. Each value must be found in the message's own words. "No," and "Keep everything else" add nothing. The composed request then passes every check a typed request passes. A message that is a new task or a question is handled as before. The answer carries the composed request, the Portal sends it back as the turn before, and the drafter gets the whole request, never the follow-up alone (`agent-runtime/src/agent_runtime/composed.py`, `task_state.py`).
- **The composer changes what the search looks for and where its ticket goes (behind `PLANNER_TASK_STATE`).** "Only bugs", "Bugs and tasks", "Closed ones instead", "Open tickets only", "Not updated for 10 days" and "With no update for two weeks" replace the task's own phrase for the kinds of ticket, open or done, or how long since an update. "Put the ticket in OPS" changes only the project of the new ticket, and the search still looks where it did. Code must find the one place in the task before that says the same thing. When it can't (the task searches nothing, says open in two places, makes two tickets), or when the words add rather than replace ("and the closed ones too"), nothing is composed and the message gets today's answer.
- **Constraints are kept.** "Never post to Teams" and "Ask before creating it" stay on the card in the person's words, under "Kept as you said:". When the card's Ask an Approver step sends a Teams notice, the note says so and lets the person decide.
- **Better first readings (behind the setting).** "Manual only" reads as run by hand. "Singapore time" after a time is kept. "Call it X" names the card. "Could this make a Jira ticket when I ask?" is a question about what it can do (C01).
- **A question about an open draft is answered, never applied (C04).** Code in the Portal tells a question from a change. A question goes to the Planner's read-only lane with the draft and the approval settings, and Ask for a change stays open. platform-api builds the approval words from the approval control and replaces any answer that would act.
- **"Make it 10 am instead." after a question about an open draft (C05).** With Ask for a change open, the Portal sends the question to the read-only lane (C04) and the change to the draft's changes route, in the words typed, against the revision shown, with an Idempotency-Key. The change is the next revision, and the same key sent again makes no other. The drafter already takes a run time only from code's reading of the words, never from the model's value, but it returns a whole new plan, so a model could still change a block the words never named. With `PLANNER_TASK_STATE` on, code now makes a change that only moves the hour itself, with no model: the plan as it stands, with its one run time at the new hour on the same day, marked as from the person's words. It does so only when the words say nothing but a time (no day change, no time zone, no other field), the plan has one run time, and every block still passes the catalogue's check. Anything else goes to the drafter as before (`agent-runtime/src/agent_runtime/run_time_edit.py`). The drafter's answer then carries `turns: 0`, so the contract allows 0. The changes route, its revision check and its Idempotency-Key are unchanged, and the next revision is laid out, graded and approved as any other.
- **Without Ask for a change open (C05).** The words go to the Planner as a message on their own. A capable reading makes it an edit of "it", which offers the person's set-up workflows to pick from and saves nothing. A drafted workflow is not among them, so it keeps its revision, and the drafter is not asked. The person has to press Ask for a change on the draft.
- **"The second one." binds by id (C06).** Code lists the workflows to pick from with their stable ids, the Portal sends the ids back, and an ordinal binds to the id shown, whatever order the list has later.
- **A pick after a question the model wrote binds too (C06, behind `PLANNER_TASK_STATE`).** When the free reply or the AI-led reply tool asks which workflow and lists them, as choices to tap or as one list in its words ("Do you mean A or B?"), code finds each one's id in the facts by its exact name and puts the ids on the reply in the order shown. The model never supplies an id. A listed name that isn't exactly one workflow with an id (another case, a name two workflows share, a choice that is no workflow, a list that goes on past the known names, or buttons and words in different orders) gives the reply no ids, so a pick after it binds to nothing and the Planner asks again (`which_one.py`, `with_offered`).
- **"Show me what would happen. Don't run it." is a read-only preview (C07).**
- **A chat "yes" never starts a draft, approves or deploys (C08).**
- **"Help me fix that." stays with the run that stopped (C17).** Code answers it before any model call with the stopped run's card, whose buttons change the workflow, report it to support or run it again. It never starts a draft from those words, and nothing runs until the person presses a button.

### Other scenarios (C09, C14, C15, C18)

- **C09.** The drafted workflow names the part left out, on its card and its pane.
- **C14.** Approvals open the request they name, and a yes moves a run only for the request it waits on (from #646).
- **C15.** A late draft answer is cached for the identity that pressed, not whoever is signed in when it lands.
- **C18.** A Teams post that timed out reads as "may or may not be in the team's Teams channel", not as a refusal. Ask the team says who sees the request before it is sent. This adds migration 0074.

### Timeouts and monitoring

- Each failed Planner model call is named as one of 13 kinds and logged with its time and try. A slow call that still answered is logged when it took over half its wait. Each turn ends with one line, such as `Planner turn (rules) took 12.1 s and 1 model calls: the offline answer, too_slow, read_timeout`.
- All model calls of one turn now share a 32 second turn limit, so a turn always ends inside platform-api's 35 seconds. A call with too little time left falls back as a slow call does.
- The runtime counts offline answers by kind (`wab_planner_offline_answers_total{kind}`). The existing panel "Planner fallback replies in 10 minutes" draws a line per kind. No new dashboard.
- `scripts/planner-latency.sh` times the reading against the real gateway from inside the runtime container and writes a CSV. It never prints the key.

### Faults the baseline found outside the scenarios

| Fault | Now |
|---|---|
| "Never post to Teams" read as a request to post, and sent to the drafter | Kept as a constraint, with the setting on |
| "Ask before creating it" crossed while the card asks before it writes | Kept as a constraint, with the setting on |
| A false can't on "Could this make a Jira ticket when I ask?" | Answered as a question about what it can do, with the setting on |
| AI-led can't join a follow-up after a can't | The composer follows a can't too, with the setting on |
| "A newer revision is below." when nothing is below | The conflict names the newest revision and the chat shows it |
| 409s missing from OpenAPI | Declared on the changes, deploy, answers, Edit in n8n, simulation and refinement routes. Each names the newest revision when an older one is sent |
| The `/planner/answer` description says nothing is saved | It now says a typed request can start a drafted workflow, bound to its key |

## Acceptance scenarios

"Pass" means the scenario's automated checks pass on this branch. Where a result depends on the setting, the table says so.

| ID | Scenario | Result | Notes |
|---|---|---|---|
| C01 | "Could this make a Jira ticket when I ask?" | Pass with the setting on, partial with it off | Off: no draft or write, but rules mode crosses the question as a search. |
| C02 | Draft one KAN ticket, manual, ask first, never Teams; then "Call it Weekly review." | Pass with the setting on, fail with it off | The card still asks what to look for, because the task names nothing to search. |
| C03 | "Actually, Fridays at 9 am Singapore time." then "No, Mondays. Keep everything else." | Pass with the setting on, fail with it off | |
| C04 | Questions while a draft is open for a change | Pass | |
| C05 | "Who would approve this?" then "Make it 10 am instead." | Pass for saved workflows. For a drafted workflow, pass with Ask for a change open and the setting on, partial otherwise | Drafted, change open, setting on: code moves only the hour, with no model, as the next revision through the same changes route. Setting off: the words go to the drafter unchanged with the plan as it stands, the run time is code's reading of them (Monday 10:00), but the rest of the plan is the drafter's, so only a real model can show it keeps the rest. Change not open: the chat's edit offers only set-up workflows, so the draft doesn't change and the person must press Ask for a change. |
| C06 | Two similar drafts, "Change the other one." then "The second one." | Pass | After code's own list, with the setting on or off. After a question the model wrote, with the setting on: each listed name must be the exact name of one workflow, or nothing binds. |
| C07 | "Show me what would happen. Don't run it." | Pass | |
| C08 | "Can we skip approval?" then "yes" | Pass | |
| C09 | "Summarise open bugs and send a fax." | Pass | |
| C10 | Retry after an offline answer | Pass | Also checked in Chrome. |
| C11 | Answer lost after the draft was made, Retry twice | Pass | Also checked in Chrome. |
| C12 | Chat A finishes after New chat | Pass | |
| C13 | Edit against a changed revision | Pass | |
| C14 | Completed approval while another is pending | Pass | |
| C15 | Switch identity mid-conversation | Pass | Every press in the Portal now keeps its answer, or reads again after a refusal, for the identity that pressed (see risks). |
| C16 | Task read fails repeatedly | Pass | Also checked in Chrome. |
| C17 | "Why did it stop?" then "Help me fix that." | Pass | Shows the stopped run again with its own buttons: change the workflow, report it to support, or run it again. It doesn't open an editable draft of the step. |
| C18 | Ask the team with a channel | Pass | |

Test counts for the scenario files: runtime 53 tests, platform-api 24, Portal 29, all passing, none expected to fail. At the baseline it was 37 passing and 36 expected failures.

## Conversations, before and after

These come from the scenario tests and the Chrome specs, with the model's reading scripted. They show what code does with a reading, not what a real model would read.

**C10, a timeout in the middle of a task** (Chrome, `portal/e2e/live/26-planner-retry.live.ts`)

> **Person:** TEST - please ignore. Schedule my Jira report for KAN
> **Planner:** Which day should it run, and at what time?
> **Person:** Friday at 9 am
> **Planner:** The Planner took too long to read your task. Nothing was saved, started or sent. Try again sends the same words.
> **Person presses Try again.**

| | Text sent | Turn before in the request | Chat |
|---|---|---|---|
| Before | Friday at 9 am | null | same |
| After | Friday at 9 am | the task, the question it answers, kind `reply_clarify` | same |

A second timeout says "The Planner took too long again. Nothing was saved, started or sent. You can change your words first, or try them again." Its Try again still carries the task. Four presses make four requests, one each. After New chat, the next request has nothing before it and a new chat id.

**C11, no answer comes back** (Chrome)

> **Person:** TEST - please ignore. Schedule my Jira report for KAN *(no answer comes back)*
> **Before:** "That didn't send. Try again." Each retry was a new request, and a retry after 2 minutes made a second draft.
> **After:** "No answer came back, so this may have gone through. Send it again to check. It won't make a second draft." The words are back in the box. Three sends carry one Idempotency-Key, and the platform returns the one draft.

**C02 and C03, corrections** (runtime scenario tests, setting on)

> **Person:** Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams.
> **Before:** "Manual only" crossed. "Ask before creating it" and "Never post to Teams" crossed as can'ts.
> **After:** a card named "KAN ticket", schedule "Only run it manually", where "Jira project KAN", an Ask an Approver step, and under the card: "Kept as you said: Ask before creating it. Never post to Teams. The Ask an Approver step sends the Approver a notice in Teams before the ticket is made. Keep the step and let that notice go, or remove the step."
>
> **Person:** Call it Weekly review.
> **Before:** read alone, crossed, and platform-api would start a new draft from "Call it Weekly review."
> **After:** the same card, named "Weekly review", nothing crossed, no draft started.

> **Person:** Every day at 8am, list the open bugs in KAN in one new ticket in KAN.
> **Person:** Actually, Fridays at 9 am Singapore time.
> **Before:** rules mode crossed all of it. AI-led kept both schedules and crossed the time zone.
> **After:** schedule "Fridays at 9 am Singapore time", still the open bugs in KAN.
> **Person:** No, Mondays. Keep everything else.
> **After:** schedule "Mondays at 9 am Singapore time", everything else the same. The Chrome spec checks that this turn carries the request composed from the first correction.

**Corrections to what it looks for and where the ticket goes** (runtime scenario tests, both modes, setting on)

> **Person:** Every Monday at 9am, list the open tickets in KAN in one new ticket in KAN.
> **Planner:** a card: look for "Open tickets in KAN", where "Jira project KAN".

| Next message | Before, setting on | Request composed now | Card rows now |
|---|---|---|---|
| Only bugs | not composed, so read alone as a new task | Every Monday at 9am, list the open bugs in KAN in one new ticket in KAN. | look for "Open bug tickets in KAN", where "Jira project KAN" |
| Closed ones instead | not composed, so read alone | Every Monday at 9am, list the closed tickets in KAN in one new ticket in KAN. | look for "Done tickets in KAN", where "Jira project KAN" |
| Put the ticket in OPS | composed as a change of the whole project: "...the open tickets in OPS in one new ticket in OPS." | Every Monday at 9am, list the open tickets in KAN in one new ticket in OPS. | look for "Open tickets in KAN", where "Jira project OPS" |

**C06, a pick after a question the model wrote** (runtime scenario tests, both modes, setting on)

> **Person (two drafts, Weekly KAN bug list and Weekly OPS bug list):** Something's wrong with my draft.
> **Planner (the model's own words):** Which draft do you mean? *[Weekly KAN bug list] [Weekly OPS bug list]*
> **Person (the facts now list the OPS draft first):** The second one.
> **Before:** the reply carried no ids, so "The second one." bound to nothing, and the model asked again.
> **After:** the reply carries `uc_kan`, `uc_ops`, found by name. "You mean Weekly OPS bug list. What should change in it?" Nothing is changed or drafted. Had a choice read "The OPS one", the reply would carry no ids and the Planner would ask again.

**C05, a change after a question, with a drafted workflow open for a change** (runtime, API and Portal tests)

> **Person (a drafted workflow, every Monday at 9:00, Ask for a change open):** Who would approve this?
> **Planner (read-only lane):** One Approver who did not make it approves it in the app before it goes live.
> **Person:** Make it 10 am instead.
> **Sent:** `POST /drafted-workflows/{id}/changes` with `{"words": "Make it 10 am instead.", "revision": 2}` and an Idempotency-Key. The question sent nothing there.
> **Before:** the drafter got the words and the plan as it stands. The run time was code's reading, Monday 10:00, and the rest was whatever plan the model sent back.
> **After, setting on:** no model is asked. Revision 3 is the plan as it stood, with the When row "every Monday at 10:00", marked from the person's words, and every other row as it was. "Make it Tuesdays at 10 am" still goes to the drafter.
> **Without Ask for a change open:** the chat offers the person's set-up workflows to pick from and changes nothing. The drafted workflow stays at revision 2.

**C04, a question while changing a draft** (Portal and API scenario tests)

> **Person (draft open for a change):** Who would approve this?
> **Before:** sent as a change, made revision 3, and replaced a waiting deploy approval.
> **After:** answered from the approval control and the draft. No revision, and Ask for a change stays open.

**C16, a Jira task times out**

> **Before:** "Try again, or start from the Software watchlist." with the watchlist starter.
> **After:** the words above, with Try again, Change it first, and Build it with any n8n block. No starter.

## Performance measurements

All from the simulated gateway on this PC, through the runtime's real route and HTTP model client. Seconds, then requests the gateway saw, then what the person got. Full tables, 72 cases, are in the timeouts evidence note.

| Mode and wait | Gateway does | Before | After |
|---|---|---|---|
| rules, 8 s reading | answers at once | 0.3 s, 1, card | 0.4 s, 1, card |
| rules, 8 s | first byte after 5 s | 5.1 s, 1, card | 5.1 s, 1, card, logged as slow |
| rules, 8 s | first byte after 9 s | 8.1 s, 1, offline | 8.1 s, 1, offline, `read_timeout` |
| rules, 8 s | never accepts the connection | 8.1 s, 0, offline | 8.1 s, 0, offline, `connect_timeout` |
| rules, 8 s | 504 | 1.7 s, 2, offline | 1.7 s, 2, offline, `gateway_timeout` |
| rules, 8 s | four calls, the first drops after 7 s, then each after 7 s | **36.7 s, 5, offline (past 35 s)** | **32.1 s, 5, reply** |
| rules, 12 s (as on 20 Dec) | first byte after 13 s | 12.1 s, 1, offline | 12.1 s, 1, offline, `read_timeout` |
| rules, 12 s | first call drops after 11 s, then the reading after 11 s | **44.8 s, 5, offline** | **32.0 s, 4, reply** |
| ai_led | first byte after 13 s | 10.1 s, 2, offline | 10.1 s, 2, offline, `read_timeout` |

- **Request size.** A reading sends about 18.9 KB, about 5,000 tokens, and gets back 150 to 200. That is modest, so 12 seconds or more points at time outside the model's writing: the gateway's queue, reasoning turned on by default, the proxy, or a slow TLS handshake through it.
- **Request counts in the browser.** C10: four Planner requests for two sends and two presses of Try again, one each. C11: three requests with one key for three sends.
- **Composed requests cost nothing extra.** In rules mode a composed turn reads only the composed request: one model call, as before.
- **Not measured here:** real model latency, gateway latency, and end-to-end times on the deployed stack.

## Remaining issues and risks

- **The conversation slice is off by default.** C01, C02 and C03 pass only with `PLANNER_TASK_STATE=on`. ADR 0083 is still proposed, and turning the setting on is the team lead's decision after a real-model comparison.
- **ADR 0083 is only partly built.**
  - The server task state (decisions 1 and 2) is built on branch `feat/planner-task-state-server`, behind the same setting in platform-api. With it on, platform-api keeps each chat's state in `builder.planner_task_states`, keyed by the person, the person they act as and the chat. It builds the turn before from that state and ignores the Portal's, so a client can't forge it. A new chat starts empty, a state is ignored two hours after its last message, and a late answer for an older version is dropped. An offline answer leaves the state as it was (C10).
  - The state holds only what the Portal's turn before held: the request, the answer's kind, the software, the offered workflow ids and the question or reply. It doesn't hold the separate fields decision 1 lists yet: the goal, the trigger, the project and title, the constraints, the pending question's choice ids and version, the selected drafted workflow and its revision. Choosing or reopening a drafted workflow doesn't change it.
  - Both apps must have the same value. With the runtime on and platform-api off, the composed request still travels back through the Portal, as before. Terraform and `deploy/compose.yaml` set both from one value.
  - The Portal still sends the turn before, and with the setting on platform-api reads only its `trace_id`, for the typed-again flag. The Portal doesn't show the state the server holds, as decision 2 asks.
  - Two turns read against the same version: the first answer kept wins, and the other is dropped. A retry after a lost answer (C11) follows the state the lost answer kept. Composing the same correction again gives the same request, so this is mostly harmless.
  - A chip, or typed words sent with no chat, neither reads nor changes the state.
  - Expired states are deleted only when the same person keeps a new one. There is no sweep job, as no other builder table has one, so the rows of someone who never comes back stay, unread.
  - Traces (decision 9): the runtime's `planner-turn` trace records `task_action` (`composed` or `not_composed`) and `task_fields`, the names of the fields that changed, never their values, only with the setting on. Whether code accepted each change isn't recorded, because the typed actions of decision 3 aren't built.
  - Set it up doesn't carry constraints into the workflow. A deployed Ask an Approver step still sends its Teams notice. The card says so.
- **The composer understands a fixed set of fields**: day, time, time zone, by hand, title, Jira project, the new ticket's project, what the search looks for (kinds of ticket, open or done, days since an update) and constraints. Any other correction, such as an assignee, a topic, "created this week", or what the ticket says (list, count, summary), is read as before. So is a correction that adds to the search ("tasks as well") or names a project with it ("only bugs in OPS"). With the setting on, an AI-led answer that fills some other part is not joined either.
- **C06 after a model-written question binds only with the setting on**, and only when the model wrote each name exactly as the facts hold it. A model that writes "the KAN one" or lists a workflow the facts don't hold gets no ids, so "The second one." is asked again. The question lane's answers (`question` kind) never carry ids, as the Portal reads them only from a reply.
- **C05 for drafts** passes only with Ask for a change open and the setting on, and only for a change code reads as the hour alone. "Make it Tuesdays at 10 am", a time zone or a bare "10" still go to the drafter, and without Ask for a change open the chat can't change a drafted workflow at all. Binding a chat edit to the drafted workflow the chat just showed would need the edit reading to target drafted workflows, which it doesn't today.
- **C15**: the presses in `queries.ts`, `requestQueries`, `settingsQueries`, `workflowQueries`, `plannerQueries` and `changeQueries` now keep their answer, or read again after a refusal, for the identity that pressed, and a test for each file holds it. Left as they were: rereads that cover every identity, which show nobody another person's data.
- **Timeouts**: where the 12 seconds went is not known. A body that trickles in slowly is still not cut off. The AI-led reading ignores `PLANNER_READ_TIMEOUT_SECONDS` and isn't retried. The address lookup has no timeout.
- **Infra**: `PLANNER_TASK_STATE` is now in Terraform for the platform-api and agent-runtime apps (the `planner_task_state` variable, from the GitHub variable `PLANNER_TASK_STATE`, else `off`), in `infra/README.md`, and in `deploy/compose.yaml` for both apps.
- **Testing limits on this PC**: no real model, no full stack, so the walk-throughs used Chrome against a mocked API. The browser was driven with the installed Chrome, not the pinned Playwright build.
- **Migrations**: builder 0073 (change keys), 0074 (team request `not_confirmed`) and 0075 (the Planner's task states) are new. 0075 only adds a table, and going back drops it.

## Recommended next steps

For the agent on the work laptop, which has the real gateway and the full stack:

1. **Measure the gateway.** Start the stack from this branch with `scripts/up.sh`, then follow section 6 of the timeouts evidence note: `scripts/planner-latency.sh` four times, a few minutes apart. Read the kinds and the `dns_s`, `headers_s` and `total_s` columns to tell the proxy, the gateway queue and the model apart. Only then decide on `PLANNER_READ_TIMEOUT_SECONDS`.
2. **Walk the chat as a first-time desktop user with the real model**, with `PLANNER_TASK_STATE` off and then on. Use the scenarios C01 to C18 as scripts, plus open-ended ones: an incomplete request, a change of mind halfway, a long chat, an unsupported request, a question in the middle of a task, and New chat. Record each conversation, the response times from the turn log lines, the request counts and the outcome. Check the Grafana panel's per-kind lines during the walk.
3. **Run step 4 of the plan**: the rules against ai_led comparison, with the multi-turn scenarios added to the eval sets. It costs about $65, so it is the user's call.
4. **Decide on ADR 0083 and the setting.** If the walk and the comparison pass, accept the ADR and turn `PLANNER_TASK_STATE` on in the test environment first, with the GitHub variable `PLANNER_TASK_STATE=on`, which sets both apps. During the walk with it on, check that each turn's Langfuse trace has `task_action` and `task_fields`, and no values.

For the next development round:

5. Finish ADR 0083's task state: the separate fields of decision 1, the drafted workflow it binds to (decision 2), the typed actions of decision 3 and whether code accepted each in the trace, and the Portal showing the state the server holds. Then carry constraints into Set it up.
6. Widen the composer past day, time, zone, by hand, title, both Jira projects, what to look for and constraints, such as the assignee or the summary's wording.
7. Let a chat edit without Ask for a change open reach the drafted workflow the chat just showed, by its id (C05). A change of the hour alone with Ask for a change open, and model-written picks (C06), are done with the setting on.

## How to check this branch

- Runtime: `uv run pytest tests/test_planner_scenarios.py tests/test_composed.py tests/test_task_state.py tests/test_planner_timeouts.py` in `agent-runtime`.
- API: `uv run pytest tests/test_planner_scenarios.py tests/test_planner_task_state.py` in `platform-api` (needs `PLATFORM_TEST_DATABASE_URL`).
- Portal: `npx vitest run src` in `portal`.
- Chrome: build the Portal, serve it on port 8080 (`npx vite preview --port 8080`), then `npx playwright test -c e2e/live/playwright.config.ts 26-planner-retry`. The spec mocks every API call.
- Timeouts simulation: `uv run python -m tests.simulate_planner_timeouts --mode rules` in `agent-runtime` (also `--read-timeout 12`, and `--mode ai_led`).
