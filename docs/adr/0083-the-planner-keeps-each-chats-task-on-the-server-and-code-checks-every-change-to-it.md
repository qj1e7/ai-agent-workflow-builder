---
status: proposed
---

# The Planner keeps each chat's task on the server, and code checks every change to it

This proposal amends ADR 0049, decision 5. The API maintains one checked task per chat. The existing database, permissions, approval controls and safety checks still apply.

## Context

The Planner development plan (`docs/handover/planner-development-plan.md`) asks that a support operator can explain a task, answer short follow-ups, ask a side question, correct a detail and recover from a timeout without typing the task again. Its 18 acceptance scenarios, C01 to C18, show where today's chat falls short. The baseline tests that record them (#647) are in `agent-runtime/tests/test_planner_scenarios.py`, `platform-api/tests/test_planner_scenarios.py` and `portal/src/screens/home/scenarios.test.tsx`, with a summary in `docs/evidence/2026-12-21-planner-baseline/README.md`.

Three things in today's design cause most of those gaps:

- **The server keeps no conversation.** The Portal sends one turn before, from `previousOf`. After an offline reply it sends none, so Try again loses the earlier answers (C10). A client can also forge the turn before, which ADR 0049 names as a known gap.
- **Only two turns can be joined, and only into a new set-up.** "Call it Weekly review." or "No, Mondays. Keep everything else." after a task has nothing to attach to (C02, C03). "Never post to Teams" is dropped as soon as the next message arrives.
- **A message typed while a draft is open for a change always becomes a change.** "Who would approve this?" makes a new revision and replaces a waiting deploy approval (C04). The Planner never sees it.

ADR 0049 said that keeping the turn on the server would close its gap and needs its own ADR. This is that ADR.

## Decision

**1. platform-api keeps one task state for each chat.** It is a row in the builder's PostgreSQL schema, keyed by the signed-in person, the person they act as (ADR 0069), and the chat's id. It holds:

- the goal, in the person's own words;
- the trigger, as code read it: a schedule with its day, time and time zone, or by hand;
- the Jira project and the title;
- the constraints the person stated, including negatives such as "never post to Teams";
- the pending question, if the Planner asked one, with the ids of the choices it offered and the state version it was asked against;
- the selected drafted workflow and the revision the chat last read, if one is selected;
- whether what it holds is a tentative plan or a saved revision.

Each field keeps the words of the message it came from, so code can show where every value came from. The state holds no prompt, no model reply and no record read from a system. It has a version number, which goes up with each change.

**2. The state is short-lived and belongs to one task.** It ends with New chat, with a switch of Act as or of the signed-in person, and two hours after the chat's last message. Choosing a different drafted workflow clears the selected target and its pending question. Reopening a drafted workflow rebuilds the state's fields from its newest revision on the server, never from the chat. A late answer for an older chat or an older state version is dropped, and the Portal shows the state the server holds now.

**3. Each turn proposes one typed action, and code decides what changes.** The action says whether the person is exploring, asking, correcting, answering the pending question, asking for a draft, or starting over, and which fields change. In `rules` mode, code picks the action from the rules' reading. In `ai_led` mode, the model proposes it through a tool, as the other tools of ADR 0049. Either way, code checks the action before anything changes:

- every new value must be located in the message, as ADR 0049, decision 2, requires of a tool argument, or be one of the choices the pending question offered;
- the target must be the selected drafted workflow, a workflow the person may change, or a choice bound to a stable id, never a position in a list;
- the capability registry must hold the ability, and the fields a change needs must be present, or the Planner asks one focused question;
- a request for two things accounts for both, and a part no action reaches is crossed with Ask this on its own, as today.

Code then shows the confirmed facts from the state. The model never writes the state, a card, or the words sent to the workflow drafter.

**4. A question never changes a draft.** An action that asks reads the state, the drafted workflow and the approval settings, and leaves the revision as it was. Only a correction to the selected drafted workflow makes a change. That change goes through the existing changes endpoint with the revision it read, and step 3 of the plan adds an operation id so a retry can't make a second revision.

**5. Code builds each request from confirmed fields, never from joined messages.** ADR 0049, decision 5, joins the turn before and the message as text. With the task state on, code builds the request the rules read and the drafter receives from the state's fields and the words each came from. Raw earlier messages are never put together into an instruction. The request still meets every check a typed message meets: the word rule, a fresh reading, the skip verdict and the coverage check.

**6. A constraint stays until the person changes it.** A stated negative is kept on every later revision. When a policy needs what the person ruled out, such as the notice an Ask an Approver step sends to Teams, the Planner says so and asks. It never drops the constraint in silence (principle 4).

**7. A chat "yes" never approves anything.** A yes may confirm an ordinary field choice only while exactly one pending question is open and its choices are still current. It can't approve, deploy, change a policy or turn approval off. Those stay on their own pages and rules, as today.

**8. One setting controls chat memory.** The initial rollout required an explicit opt-in. From 22 December 2026 the default is `PLANNER_TASK_STATE=on`. Both services must use the same value. An explicit `off` on both restores the previous handling of follow-ups. It leaves saved revisions in place.

**9. Traces name fields, not values.** Langfuse records the action, the names of the fields that changed and whether code accepted them (ADR 0050). It records no new values beyond what a Planner trace holds today.

## Default and implementation, 22 December 2026

The rollout decision after #654 enables memory for both modes. The [desktop comparison](../evidence/2026-12-22-planner-conversation/README.md) records the opt-in tests and implementation limits. The [browser and service checks](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51003483240) passed. The original proposal coupled this switch to the full comparison in ADR 0049, decision 6. We enabled memory separately at the user's request. That comparison remains outstanding for the choice of Planner mode. `PLANNER_MODE` still defaults to `rules`. The other proposed design details remain under review.

- Migration 0075 holds one latest exchange per signed-in person, effective identity and chat. Migration 0076 adds a nullable `current_plan` JSON object to that row. An existing row remains valid. A tentative plan carries its composed request, card name, rows, restrictions, conflicts and any pending schedule options. A saved selection holds only the draft ID and revision. Platform-api reads the current approval policy or draft facts afresh.
- The latest exchange can include a bounded text answer and the last request. There is no transcript. A question about a saved revision does not persist its answer. The implementation does not yet store the original wording of every individual field separately. Older clients can still send `previous`. With task state on, the API reads its own turn for the chat.
- A model may identify question topics or interpret an indirect time preference. It cannot supply a time, project, target or approval. Code checks the exact value and the current card. An indirect preference offers a choice. An explicit correction to the tentative card can change its label, timing or a supported field. A manual card edit releases the old chat reference on the next turn.
- A saved time correction uses the existing changes endpoint. It needs a matching chat, editable revision, a single confirmed schedule and an idempotency key. The revision and selection advance in one transaction. The card’s approval notice exception is local to the reviewed card. No chat answer provides consent.
- The two-hour limit governs whether a row can be used. It does not promise physical deletion after two hours. New chat and identity changes use a separate scope. A late response cannot overwrite a newer stored version.
- Missing or blank values enable memory in both services. When testing the previous behaviour, set `PLANNER_TASK_STATE=off` and recreate both services. Use a new chat when comparing configurations.

## Considered options

- **Keep the turn before on the client, as today.** Nothing new to store. But follow-ups stay limited to one join, a timeout loses the task, and a forged turn before stays possible.
- **Keep the whole transcript and let the model read it.** The model would follow more references. But earlier raw messages would become instructions again, a long chat would cost more each turn, and nothing would say which value came from where.
- **Keep state only on a drafted workflow.** This is smaller. But most of the conversation happens before a draft exists (C02, C03), and a question with no draft open would have nowhere to look.
- **A short-lived task state that code checks (chosen).** It keeps what the person confirmed, field by field, and every change still passes the checks a typed request passes.

## Consequences

- **A migration and a contract change.** The builder schema gains the task state table, and the Planner answer gains the state's version and its confirmed fields. The Portal stops sending `previous` once the setting is on.
- **ADR 0049's known gap closes when the setting is on.** The server holds the turn before, so a client can no longer forge it.
- **The eval needs conversations.** The `reply`, `anything` and spike sets hold single messages. Step 4 of the plan adds the multi-turn scenarios C01 to C18 to the runs.
- **More to keep in step.** A new ability needs a field in the state when it has one the person can change.
- **The glossary changes if this is accepted.** It gains "Task state", and "Planner answer" says that a follow-up may change the task state.
