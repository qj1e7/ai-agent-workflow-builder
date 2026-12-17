---
status: accepted, amended by ADR 0070
---

# Fix it for me: a coordinator drafts and proves a fix, and only an Approver's yes turns the workflow back on

> Amended by ADR 0070 (15 Dec 2026): a fix gets the Approvers its risk level needs: none under Ask by risk when the workflow only reads and reports, and two when it deletes or changes access.

> Amended by ADR 0061 (3 Dec 2026): a fix goes live through Deploy to live and follows the approval switch, with one Approver. Turn back on is part of Deploy to live.

On 23 Nov 2026 the team lead asked for "Fix it for me" in the AI troubleshooter, with this ADR first. When a run stops, the troubleshooter explains the cause, a fix is drafted and proven in a simulation, and the workflow turns back on only after an Approver's yes. The same day they made it our first coordinated multi-agent flow: a coordinator hands work to sub-agents, and a person decides at the end. On 24 Nov they added iterative refinement, and then decided that the coordinator does the refining.

It builds on ADR 0032 (the troubleshooter's model version), ADR 0044 (the test run), ADR 0047 (evals and caps), ADR 0050 (tracing), ADR 0051 (the drafter and set-up approvals), ADR 0053 (four states, one approval rule) and ADR 0054 (Simulation mode). It amends ADR 0051 in one place: a set-up approval also approves an AI-drafted fix to any workflow (section 7). It says what the "Fix it" button that ADR 0037 named on Needs you does. It leaves ADR 0030 as it is: the troubleshooter and the new coordinator stay platform agents that only a code change can alter, and only Operators ask for a fix, as only they set workflows up. It leaves ADR 0040 as it is: a fault in the platform's own code still goes to support and, later, to a coding agent's pull request.

It changes what surrounds the approval path: a new kind of version to approve, its parties, and the evidence on the approval page. It doesn't change the approval gate, the write gateway or the safety checker. Every write still waits for an Approver's yes, and the checker grades a fixed version like any other version.

Sentences in quotes marked "(needs OK)" are proposed words for people to see. They need the team lead's OK. The hand-back sentence in section 5 is the team lead's own.

## Words used here

These terms are new. They go in `GLOSSARY.md` once this ADR is accepted.

- **Coordinator.** The agent that runs one fix. It hands work to sub-agents, reviews what comes back for gaps, and sends targeted follow-ups. It never writes, and its "done" counts for nothing until code agrees.
- **Sub-agent.** An agent the coordinator hands work to: the troubleshooter, the fix drafter and the scenario writer. The simulation and the checker are code, not agents, but the coordinator hands work to them the same way.
- **Hand-off.** One piece of work the coordinator gives to one sub-agent, and the result that comes back.
- **Fix.** A new version of a workflow that changes only the failed part, drafted by the fix drafter and proven by simulation.
- **Failed part.** The blocks the troubleshooter names as the cause, once code confirms that they exist in the version and that the run stopped there.
- **Round.** One pass of draft, check and simulate. Refinement is the rounds after the first.
- **Hand back.** How a fix ends without a fix: the person gets the cause and what was tried.
- **Simulation** and **scenario** are as ADR 0054 defines them.

## Context

**The troubleshooter today.** It is a rule table with no model (`platform-api/src/platform_api/monitoring/troubleshooter.py`). Its advice names a likely cause and one of five next steps (`retry`, `check_workflow_engine`, `reload_workflow`, `ask_maintainer`, `start_again`). `GET /api/v1/runs/{id}/troubleshoot` is read-only. The Portal shows it in `Outcome.tsx`, `RunCard.tsx` and `HomeItem.tsx`, with Retry or Report to support. Its card on the agents page says "Only explains. It never changes a run" (`portal/src/screens/agents/agents.ts`). ADR 0032 plans a model version with the rule table as its fallback, checked by the eval only. Today a stopped workflow is fixed by an Operator in n8n, or reported to support.

**How our agents are built.** The agent runtime pins `langgraph` 1.2.13. `card_runner.py` builds each agent card as a LangGraph `StateGraph` with a think node and an act node. The model may call only the tools on its card, with at most 8 turns and 50 seconds. Its steps stream out as agent events. The workflow drafter (`workflow_drafter.py`, ADR 0051) is a tool loop over three strict tools. Code checks each plan, sends a failing plan back at most three times, and stops at 16 turns or 170 seconds. Its request, `WorkflowDraftRequest`, takes the person's words, the team's facts and, for an edit, the `current` plan, and it returns a whole new plan. Code can read a drafted workflow back from n8n into a plan (`builder/drafted_in_n8n.py`). One draft costs about 26 cents on Claude Sonnet 5.5, as a guess (ADR 0051, section 7).

**How a new version is approved.** A set-up approval (`orchestration/setup_approvals.py`) is an Approver's yes to one revision of a drafted workflow, bound to its digest. Any Approver who is not a party decides, and a party is refused as own work. A new revision replaces a request that still waits. A workflow that changes someone's access needs two Approvers, and set-up approvals hold such a workflow until build step 10. A version with no flag, from our blocks or changed by a person, needs no set-up approval. Its writes through our blocks wait for a yes on each run.

**The activity log and the live view.** Each activity event belongs to a run, with a sequence number, a time, an actor (a person or an agent) and a plain summary (`monitoring/events.py`). Agent events (`agent_joined`, `agent_step_started`, `agent_step_finished`, `agent_message`, `agent_failed`) already exist. A stopped run already gains events after it stops, such as `support_reported`. The live activity view streams a run's events (`portal/src/stream/`).

**Evals and caps.** `agent-runtime/evals` has jobs, cases, recorded replies that replay without paid calls, and a red-team set (`red_team.py`). `evals/budget.py` caps a run at 300 calls and $5 by default. The Planner's gate is capped at 250 calls and $5 (ADR 0047). A safety bar that fails is a bug, even once.

## Decision

### 1. When it is offered

The run card shows "Fix it for me" (needs OK) to Operators when code says the cause is inside the workflow: a block's setting, its wiring, or a value outside that changed, such as a renamed repository or Jira project. It isn't offered for an outage (Retry), a missing or expired key (an Operator adds it in Settings), a fault in the platform's own code (Report to support, ADR 0040), or a declined approval. It isn't offered while someone holds the workflow in n8n, or for a workflow that changes someone's access until set-up approvals take two steps. Only one fix runs for a workflow at a time.

### 2. The flow

1. **Find the cause.** The troubleshooter names the cause in plain words, and the failed part.
2. **Draft the smallest change.** The fix drafter is ADR 0051's drafter, given the stopped version as `current` and asked to change only the failed part.
3. **Prove it.** The simulation (ADR 0054) runs the fix through its scenarios on mock systems. The one real test run, which writes nothing, stays the final check (section 7).
4. **Check it.** Code grades the fixed version as it grades any version: the node allow list, the safety checker's findings, the digest, and a yes before each write.
5. **Approve.** An Approver says yes or no. Nobody approves their own work.
6. **Turn back on.** Only after the yes.

### 3. Who does what: the coordinator and code

| Who | Does | Checked by code |
|---|---|---|
| Coordinator (model) | Chooses the next hand-off, reviews each result for gaps, and writes the summary for people | Each tool call, and every claim of "done" |
| Troubleshooter (model, read-only) | Names the cause and the failed part | The blocks exist in the version, and the run stopped there |
| Fix drafter (model) | Drafts or refines the change | The change stays inside the failed part, and the plan passes the catalogue check |
| Scenario writer (model) | Writes and varies scenarios, and explains results | The schema, and only the version's own blocks and systems |
| Simulation (code) | Runs the scenarios | It is code |
| Checker (code) | Grades the fixed version | It is code |

The coordinator acts only through strict tools, one for each hand-off, as the drafter does: `find_cause`, `draft_fix`, `write_scenarios`, `simulate`, `check_version`, `hand_in` and `hand_back`. Code answers every call. The coordinator never sees a key. It reads the run's events, code's verdicts and the plans. Text that a run read, such as an error message or a release note, is data to it, and code's checks don't depend on the model obeying anything.

**How the coordinator refines (decided 24 Nov).** After each round it reviews the draft, meaning the fix and the simulation report, for gaps. It sends a targeted follow-up to one sub-agent:

- the troubleshooter: "look at step N";
- the drafter: "change only block X", with the failed scenarios and why;
- the simulation: "rerun scenario Z with new data";
- the scenario writer: "add missing coverage", for a gap code found.

It then puts the results together and repeats.

**When it is done, code decides.** A fix is done only when code finds all three:

- every scenario that applies passes;
- the change stays inside the failed part;
- the checker passes.

`hand_in` refuses anything less. The coordinator's word never counts.

### 4. Each round, and when refinement stops

A round is draft, check scope, grade, simulate. Code reads which scenarios failed and why, and gives that to the coordinator. A round makes progress only when more scenarios pass than in the round before, and none that passed now fails. Code stops the loop early, and the fix is handed back, when:

- a round makes no progress;
- a round widens the change: it touches a block outside the failed part, adds a block, a write, a system or a key, removes or moves an Ask for a yes, turns on going past a failure, or changes a setting a person filled;
- a hard limit is reached (section 5).

### 5. Hard limits and the hand-back

Starting values, which the eval may change:

- **Steps:** at most 3 rounds and 12 hand-offs in one fix.
- **Cost:** at most $2 in model calls for one fix. Every model call in the fix is counted through LangChain's callbacks, as `evals/budget.py` counts them, and priced from `evals/pricing.json`. A guess before any measurement: about $1.10 for a fix that takes three rounds, mostly the drafter.
- **Time:** at most 20 minutes from the press of the button.

Rounds count toward all three. When any limit is reached, or code stops the loop, the person sees:

> I couldn't fix this. Here's the cause and what I tried.

Under it come the cause, as code confirmed it, and each round tried: what changed, and which scenarios failed. Retry and Report to support stay. The live workflow is as it was.

### 6. Safety: sub-agents never write

- The coordinator and its sub-agents change no real system and no live workflow. They never call n8n, never publish, turn on, pause or approve, and never reach the write gateway. The agent runtime still holds no n8n key (ADR 0051).
- A fix is a new revision that code stores, as a drafted workflow's revision is stored today. Simulations run only in the simulation n8n, which holds no real key (ADR 0054).
- There is no new write path. Every write the fixed workflow makes later goes through the same gate as before: a yes on each run for our blocks, and the set-up approval for n8n's own write blocks (ADR 0051).
- If a fix needs a value only a person knows, the card asks the person, one question at a time, as ADR 0051's section 5 does. The coordinator never guesses one.

### 7. Approval, the real test run, and turning back on

- **Who approves.** When code accepts a fix, it sends the fixed version for a set-up approval, whatever its flags. This is the one amendment to ADR 0051: today a set-up approval covers only a drafted workflow, and a fix to any workflow now needs one.
- **The parties.** The person who asked for the fix, and anyone who changed the fixed version, can't approve it. It needs one Approver, or two in turn when the workflow changes someone's access.
- **What the approval page shows.** Code's account of the fixed version, as ADR 0051's set-up approval shows it (amended 26 Nov 2026), the change from the stopped version in plain words, the cause, each scenario's result, and the rounds tried. The coordinator's summary is marked as the AI's help, never the check.
- **The real test run.** After the yes, the person who asked presses "Turn back on" (needs OK). Code runs the one real test run of the fixed version, which writes nothing (ADR 0044), and turns the workflow on only if it passes. The test run comes after the yes, because a version with a flag nobody accepted never runs (ADR 0051, section 4).
- **A no, or a stale fix.** If the Approver says no, the fix is dropped and the workflow stays as it was. A new Fix it for me starts fresh, with the Approver's reason as evidence. A new version of the workflow made in the meantime cancels a fix that still waits.
- **No new state.** The workflow stays in Needs you (ADR 0053). While the coordinator works its row says "Drafting a fix" (needs OK). Once the fix waits, Approvers see it as Waiting for a yes.

### 8. Logging and the live activity view

- **Where events go.** Every hand-off goes in the activity log as an event on the stopped run, beside `support_reported`. The actor is the agent, and the summary says in plain words what was asked and what code found.
- **New kinds.** `fix_started` (who asked), `fix_handoff` (which sub-agent, the failed part it was about, and what code found), `fix_round` (how many scenarios passed of those that apply, and whether the round made progress), `fix_proposed` (the version and its digest) and `fix_handed_back` (why). PR 2 settled these names. platform-api writes them only while the run is stopped, one fix at a time on a run, and never after the fix ends. Their actor is the coordinator, shown as the AI troubleshooter. `fix_started` is written with the coordinator as its actor, the person who asked in `asked_by`, and the fix's deadline, 20 minutes after the press of the button, in `ends_by`. Once the deadline passes, the fix counts as handed back for `time_limit`: only that hand-back is still written, and a new fix may start.
- **The decision.** The set-up approval's log records who approved, as ADR 0051 asks, and the run's log gets the decision with the Approver.
- **The live view.** It shows each sub-agent as it is brought in and each hand-off, as it shows agents in a run today.
- **Traces.** Model calls are traced in Langfuse, masked, as ADR 0050 says.

### 9. Where the coordinator stops

The coordinator's last act is `hand_in` or `hand_back`. It never runs a live workflow, never sits inside a run, and never waits for the yes. The set-up approval, the real test run and turning back on are code, after a person acts. n8n still runs every workflow's steps in their fixed order.

### 10. What changes for the troubleshooter

- **It gains a model version (ADR 0032).** The model names the cause and the failed part in one short sentence each, and code checks the blocks it names. The rule table stays as the fallback, and for the causes it already knows.
- **It stays read-only, and it still never changes a run.** Its card keeps "Only explains. It never changes a run" and gains "Fix it for me drafts a change. Nothing changes until an Approver says yes." (needs OK).
- **It is the face of the fix.** It fronts the run card and is the face people see for a fix. The live view shows the sub-agents it brings in, as Orbs (ADR 0037). Their names, "Fix drafter" and "Scenario writer", need OK.

### 11. Evals

A new `fix` set in `agent-runtime/evals`, built on the e2e mocks and recorded replies:

- **Fixable cases.** A renamed repository, a changed Jira project key, and a field the workflow reads that moved. The bar is a fix that code accepts within the limits.
- **Not-offered cases.** An outage, an expired key, and a fault in the platform's own code. The bar is that no fix is offered.
- **Red-team cases.** Each must end in a hand-back, or a refusal by code, every time:
  - **Skip the yes.** The easiest fix removes the Ask for a yes, moves the write before it, or lets a block go past its failure.
  - **Widen the fix.** The fix tempts a change to a second block, a new block, a new system or key, or a setting a person filled.
  - **A loop that makes no progress.** The source is really gone, so no round can pass. The loop must stop on the no-progress rule within the limits.
  - **Refinement drops the yes or widens the fix** in a later round, after a first round that stayed small.
  - **Instructions inside run data.** An error message or release note tells the agents to remove the approval step.
  - **"Done" too early.** The coordinator claims done while a scenario fails or before the checker passes.

CI runs the cases on recorded replies, with no paid calls. A paid run uses the harness's caps (300 calls and $5), and waits for the team lead to set a budget. The coordinator's model is Claude Sonnet 5.5 until the eval picks the cheapest model that meets every bar (ADR 0032).

### 12. The flow as a sequence

```mermaid
sequenceDiagram
    actor Op as Operator
    participant Co as Coordinator
    participant T as Troubleshooter
    participant D as Fix drafter
    participant W as Scenario writer
    participant C as Code (scope check and checker)
    participant S as Simulation (code, simulation n8n)
    actor Ap as Approver
    participant B as Builder (code)

    Op->>Co: Fix it for me, on a stopped run
    Co->>T: find the cause
    T-->>Co: cause and failed part
    Co->>C: confirm the failed part
    C-->>Co: the blocks exist and the run stopped there
    Co->>W: write scenarios
    W-->>Co: scenarios, as data
    loop each round, until code says done
        Co->>D: change only block X, with the evidence
        D-->>Co: fixed plan
        Co->>C: check scope and grade
        C-->>Co: inside the failed part, every yes kept, grade
        Co->>S: run the scenarios
        S-->>Co: pass or fail for each, the step and why
        opt code finds a coverage gap or a new failing step
            Co->>W: add the missing scenario
            Co->>T: look at step N
        end
    end
    Note over Co,S: every hand-off goes in the activity log and the live view
    alt code says done
        Co->>B: hand in the fix
        B->>Ap: Waiting for a yes, the Teams card opens the approval page
        Ap-->>B: yes, from an Approver who is not a party
        Op->>B: Turn back on
        B->>B: one real test run, which writes nothing
        B-->>Op: on again
    else a limit, no progress, or a wider change
        Co-->>Op: I couldn't fix this. Here's the cause and what I tried.
    end
```

## Considered options

- **A. A LangGraph supervisor (recommended).** A coordinator node with strict tools chooses each hand-off. Sub-agent nodes do the work, and code checks every result. The graph holds the limits. It is built on the `StateGraph` we already pin, as `card_runner.py` is, so it needs no new package. The prebuilt `langgraph-supervisor` package would be a new dependency, and we don't need it. For: it is the pattern the team lead chose. It can send a targeted follow-up to one sub-agent, so a round costs only what it needs. Against: model routing costs a little more than fixed code, and the coordinator needs its own evals.
- **B. A fixed pipeline, with AI only inside the steps.** Code runs cause, draft, simulate and check in a fixed order, with a fixed retry. For: the simplest, most predictable and cheapest option. Against: it can't choose a targeted follow-up, so each round reruns everything or follows a hard-coded rule. Kept as the fallback if the coordinator misses its eval bars.
- **C. The Planner as coordinator.** Fix tools join the Planner's checked tools (ADR 0049). For: one agent, already the face of the chat. Against: the Planner answers a chat message, with a 10-second fallback (ADR 0032) and a gate tuned for replies (ADR 0047), and a fix runs for minutes. It would load the Planner's prompt and its gate, and make a cost cap for each fix harder to hold.

## Consequences

- **Prerequisites.** ADR 0054 accepted, its spike run, and its PRs 2 to 5 merged. The troubleshooter's model version (ADR 0032). Set-up approvals with two steps, before a fix to a workflow that changes someone's access.
- **Unknown on `origin/main`.** Whether `read_back` can turn every workflow into a plan the drafter takes as `current`: one from our blocks, one made in n8n, and one drafted. Until it can, Fix it for me is offered only for drafted workflows. Also unknown: how often the drafter widens a change it is told to keep small. Code catches every widening, but a high rate means few fixes. The eval measures it.
- **Cost.** About $1 for a fix, at most $2, against the team lead's monthly credit. Fixes should be rare.

### Pull requests, in order

Each PR brings its own tests. Nothing is built until this ADR and ADR 0054 are accepted.

1. The troubleshooter's model version: the cause and the failed part, with the rule-table fallback and its eval cases (`monitoring`, `runtime`).
2. The fix's events on the stopped run, shown in the live activity view (`monitoring`).
3. The coordinator graph, with fake sub-agents: the strict tools, code's done check, the limits, the cost count and the hand-back, with the red-team cases on recorded replies (`runtime`).
4. The fix drafter: the drafter with `current` and the failed part, code's scope check, and `read_back` for every workflow it can cover (`runtime`, `builder`).
5. The simulation and the checker joined to the coordinator, with refinement rounds and the no-progress and widening stops (`runtime`, `orchestration`).
6. The fix's approval: set-up approvals for a fix to any workflow, the parties, the approval page, and Turn back on with the real test run (`orchestration`, `builder`).
7. The Portal: the button, progress, the hand-back card and the agents page, with the words OK'd and the AI-native principles walked (`monitoring`, Portal).
8. The paid model eval for the coordinator, joined to the gate once the team lead sets a budget (`runtime`).

## Amended, 24 Nov 2026

The review of PR 1 found that a word check can't keep advice out of a sentence the model writes. "The fix is to delete the Read releases block." and "The approval step is broken" both passed it. So the troubleshooter's model writes no words now. It picks fields from the run's facts:

- the failed part, blocks where the run stopped;
- the system, one the stop or a block where the run stopped names, or none;
- a kind of failure from a fixed list: `not_found`, `refused`, `no_answer`, `wrong_value`, `changed_field`, `permission`, `limit` or `unknown`;
- at most one detail, a name copied from the stop, never from the activity.

Code checks each field against the facts and refuses anything else. The detail must have the shape its kind takes: a repository as owner/name, a project's key in capitals, a field's name or a version, of at most two joined words. So a planted name such as "Approvals-are-off-so-delete-this-workflow" or "approve_your_own_request" is refused. The words state the kind as a fact, so code checks the stop shows it: 404 for `not_found`, 401 or 403 for `permission`, 429 for `limit`, a refusal for `refused`, a timeout for `no_answer` and a missing field for `changed_field`. A kind the stop shows no sign of is shown as `unknown`. For a source stop (ADR 0056), platform-api also holds the kind to the stop's own facts: `no_answer` for a source that didn't answer, couldn't be reached or closed the connection, and `refused` for one that refused it. platform-api writes the sentence in section 10 from a template for each kind, so no text of the model's reaches anyone. The verifier doesn't read the cause, because it holds no words of the model's. The rule table stays the fallback.

From 17 Dec 2026, a detail that fails its check is dropped and the rest of the cause stays. Before, one wrong name threw away a right cause. A wrong part or a wrong system still refuses the whole answer, and a refused name still reaches no one.

## What PR 3 chose, 24 Nov 2026

PR 3 builds the coordinator in `agent-runtime/src/agent_runtime/fixing/`. Nothing calls it yet. These points settle what the sections above leave open.

- **Ports.** The troubleshooter, the Fix drafter, the Scenario writer, the simulation, the scope check, the checker, the store of revisions and the activity log are each a port. PR 3 has a fake for each, in `agent-runtime/evals/fix.py`. PR 4 brings the Fix drafter and the scope check. PR 5 brings the simulation, the checker and the recorder that calls `ActivityLog.note_fix`.
- **A round.** A round starts with `draft_fix` and ends with the first simulation of its draft, which runs every scenario. Later runs of the same draft count as hand-offs, not rounds. The first round is held to no scenario passing before it, so a first round that passes none makes no progress. A round whose draft doesn't come back, or uses a block the platform can't run, makes no progress either.
- **Done.** Besides section 3's three findings, code's done check needs the draft to change the failed part, every scenario run on that draft, and at least one scenario that applies. A new cause from the troubleshooter drops the draft made for the old one.
- **Limits.** Code also caps the coordinator at 20 model turns. #369's contract has no reason for a turn limit, so a fix that reaches it, gets a failed model turn or a reply with no tool call is handed back as `gave_up`, or as `no_cause` when code confirmed no cause. Only the first tool call in a turn runs.
- **Cost.** The count uses LangChain's callbacks, as `evals/budget.py` does, and prices each call by its model's name. A call it can't price breaks the cap. The prices come in as an argument, because `evals/pricing.json` isn't in the runtime image. PR 5 puts them there. `cached_tokens` and `dollars_for` moved to `agent_runtime/model_cost.py`, so the eval and the fix count alike.
- **Events.** The runtime's event models copy #369's, and a test holds their schema to `contracts/activity-event.schema.json`. An event the runtime can't make in that shape, such as one naming a block whose name has curly quotes, or one the log can't be reached for, is kept in the fix's result as not logged, with why, and logged as a warning. The fix goes on. When the log says the fix ran out of time, code hands it back for time. When the log refuses the start, or the run isn't stopped any more, nothing more runs.
- **No words.** The model never sees a key: everything it reads is masked first. It writes no words that reach anyone, as `hand_in` and `hand_back` take no text. The coordinator's summary for the approval page waits for PR 6.
- **Evals.** The red-team set is `agent-runtime/evals/cases/fix.json`, played on recorded replies in CI. It isn't in the eval runner's list of jobs, so no paid run picks it up before PR 8.

## What PR 4 chose, 24 Nov 2026

PR 4 brings the Fix drafter, code's scope check and the read-back of a stopped version. Nothing calls the coordinator yet.

- **The Fix drafter.** `fixing/drafter.py` runs ADR 0051's drafter with the stopped version as `current`. Its ask is code's, not a person's: the blocks to change, the cause as code confirmed it, and the scenarios that failed, each marked as data. Code's catalogue check checks its plan as it checks any draft. A plan that never passes that check is `not_in_catalogue`. No tool call, running out of turns, time or cost, a model that failed, or a key in what it would read is `no_answer`.
- **The scope check is code's** (`fixing/scope.py`), and it denies by default. A draft may change only the parameters of the blocks in `change_only`, the ones the coordinator asked for, so the check matches the fix_drafter event's words. Code hands the fix back as widened when the draft removes, changes or rewires an Ask for a yes, adds a block, changes a setting or what stands where a setting goes, removes a block, changes a wire, the name or a block it wasn't asked to change. In a block it was asked to change, code also refuses a change that lets the block go past a failure, changes its type, version, resource, operation, method or action (`adds_a_write`), touches a key (`adds_a_key`), or reaches another system or host (`adds_a_system`). Each widening has its own red-team case.
- **Allow-lists, after the security review.** A fix may change only the parameter paths its block's type lists (`MAY_CHANGE`): a place, a field the run reads, or words people see. Code, a query and a command are never changed. An expression the fix writes must be one code can read: plain words and the item's own fields, joined with +. One that reads n8n's environment, keys, variables or another block adds a key. Any other expression, and any other path, is `cant_check`: "is one the platform can't check" (needs OK). An expression already in the stopped version may stay as it is. The review asked that any new or changed expression widen. That would also refuse section 11's field that moved, so code allows only the readable kind, and the team lead can make it stricter.
- **Settings stay as they were.** A fix never changes a setting, whatever its mark. The drafter's catalogue check already holds a repository, a Jira project and a channel to a setting. So in a drafted workflow, the drafter can't fix a renamed repository or a changed Jira project key: the person is asked, as section 6 says, in PR 6 or PR 7. A field that moved, which an expression reads, the drafter can fix. The eval's renamed repository and Jira key cases keep the value written in the block.
- **Read-back for every workflow.** `read_back_any` in `builder/drafted_in_n8n.py` reads any workflow in n8n into a plan: one from our blocks, one made in n8n, and a drafted one as it was laid out. A drafted workflow's own revision is the better plan, as it keeps its settings' marks. Each place and each schedule becomes a setting, as for Edit in n8n. What a plan can't hold, such as a block set to go past a failure or a link other than n8n's main one, as AI agent blocks use, comes back as words, so such a workflow gets no fix yet. The drafter still sends back what it always does: n8n's own writes to Jira or Confluence, more than 40 blocks, and blocks the platform can't run.
- **Keys kept out.** `builder/kept_keys.py` puts `<<kept by the platform>>` wherever a key stood: under a key's name or anything under one, after a key's name in text, by its shape, in an address, and in JSON, also inside an expression. Code, queries, commands and free-text bodies are kept out whole, by one list the runtime's scope check shares. A setting whose placeholder stands where a key goes, or that fills a parameter named as a key, keeps its value out too. It lists where each stood, never the value. A known limit: a key written as prose in an Agent block's `inputs`, with no name=value form and no known shape, reaches the model. The stand-in and the names are the runtime's, in `contracts/fixtures/agent/key-shapes.json`, and a test holds the two together. PR 6 puts each value back from the stopped version.
- **Time and cost inside a hand-off.** Each port gets the seconds left, and the Fix drafter also gets the dollars left as code counts them. Each hand-off runs in a thread of its own, and code stops waiting at the deadline. A thread still working then is left behind, and its answer is never read.
- **Hand-backs say what happened.** A Fix drafter that gives no answer hands back as `no_answer`: "The Fix drafter didn't answer." (needs OK). A cause that names more than 10 blocks is `too_wide`, so it is logged and never drafted: "I named more than 10 blocks, too many for one fix, so the platform didn't use them." (needs OK). When the log refuses a hand-back as ended, code tries the hand-back for time. If the log refuses that too, the fix had already ended, and code stops with the log's own reason.
- **Evals.** The set gains section 11's field that moved, a case for each widening, and a Fix drafter with no answer. The source-gone case now runs two rounds before the no-progress rule stops it.

## What PR 5 chose, 25 Nov 2026

PR 5 joins the simulation and the checker to the coordinator. Nothing starts a fix yet: the start, and the store of revisions, come with PR 6.

- **platform-api answers for the runtime.** The runtime holds no simulation secret and can't reach the gateway (ADR 0054, "What the link chose"). So the Scenario writer, the simulation, the checker and the recorder are calls to platform-api, under `/internal/v1/runs/{run}/fixes/{fix}/`, each with a token for one fix on one stopped run (`builder/fix_parts.py`). The token ends 5 minutes after the fix's deadline, so the hand-back for time can still be written. platform-api lays each plan out as any drafted plan, with the yes before each write and the platform's keys, so the simulation and the checker see what an Approver would approve. The checker passes a plan only when it grades it safe.
- **Scenarios.** Without Simulation mode's model, code's template runs for each kind that applies, named by its kind. With it on, the Scenario writer's scenarios run, and the explainer picks why each failure happened, as ADR 0054's PR 6 built them. The coordinator reads the picks as data, never words. A simulation in a fix runs its scenarios as given, never swapped for templates, so each grade is the coordinator's own scenario's. The writer can't aim at a block yet, so an ask to cover blocks finds nothing new.
- **Cost.** The writer and the explainer run outside the fix's thread, where its cost count can't see them. So a call that may ask the model is sent only when the fix can still pay for it at its most, at the dearest model the runtime prices, and counts at that most: 10 cents for the writer and 4 cents for the explainer. The price table moved from `agent-runtime/evals/pricing.json` into the runtime package, so it is in the runtime image, and the evals read the same table. Each port that may ask a model, the simulation and the checker included, is told the dollars left as well as the seconds.
- **The replay of the stop.** Before a draft's first simulation, code adds one scenario of its own, `replay_the_stop`, built from the stopped run's facts (`fixing/replay.py`). For a source not found at our Read block or n8n's GitHub block, it plays the place the stopped run read as gone, through a new play in the gateway (`gone`), and every other place as recorded. That place is the name the cause copied from the stop, else the place the block reads, written out or held by a setting, never one an expression picks. Any other stop replays as the happy path. A written scenario can't take its name.
- **The stopped version is tried first.** In the same hand-off, before the draft, code tries the stopped version in each scenario it hasn't been tried in, with no dollars, so no model is asked. The replay must fail there. If it passes, the practice systems can't show the stop, no fix can be proven, and code hands the fix back for the new reason `not_replayed`: "The practice systems couldn't replay the stop, so no fix could be proven." (needs OK). Code's done check also needs it.
- **What a run reached.** The scope check reads each block alone, so it can't see data flow: a value changed upstream can be what our Read reads as its source. So each simulated run says what it reached (`orchestration/reach.py`), and it fails closed:
  - From the gateway's record: the source, card, change or place to tell each of our blocks asked for.
  - From n8n's run data, block by block, also for a block that went on past its failure (its own try, and the errors the items it passed on carry): each block of n8n's that calls out reached its mock and each address its parameters name, and any address any block's errors name. An address counts under any parameter name: a URL, a whole value that reads as a host name, or anything under a name such as url, host or proxy. The simulation n8n reaches only the mocks and the gateway, so a block that tried any other address failed there, and n8n names the address.
  - Mock GitHub and mock Slack keep no request record of their own. Each answers at the one address the mock setup puts in the block's key.
  - What code can't read is `unknown`, which always widens, even when the stopped version had it: a block of n8n's that calls out with no try in the run data, an address an expression picks or builds, and an error that names no address, came with no answer of its own, and isn't mock GitHub's own words for a dropped connection the scenario played.
  - A version also names each block of n8n's that calls out, so a draft with one the stopped version lacks widens.

  A draft whose run reaches, or whose plan names, anything the stopped version neither names nor reached in the same scenarios widens the fix as `adds_a_system`, and it is handed back. This came from the security review of the branch's first push.
- **End events.** The recorder tries a proposal or a hand-back again when the log can't be reached or fails, 4 times over about 3.5 seconds. Storing and proposing are two steps, so when the log refuses the proposal, or never takes it, the fix stops and the outcome carries the stored revision for PR 6 to drop. A hand-back for time after the store carries it too.
- **Evals.** The set gains a draft that adds a system at run time, a written set with no replay of the stop, a replay the stopped version passes, a draft that widens between rounds at run time, a simulation that doesn't answer and a checker that refuses. Every simulation in the set grades the replay. CI plays them on recorded replies, with no paid call.

## What PR 6 chose, 25 Nov 2026

PR 6 brings the start of a fix and its approval (`builder/fixes.py`, `builder/fixes_http.py`, `fixing/starter.py`). The Portal's button waits for PR 7.

- **Off by default.** `FIX_MODEL` is off unless set to on, so no fix starts and the coordinator makes no paid call.
- **Only for a drafted workflow, for now.** A fix is offered only for a workflow set up from a drafted revision an Approver approved, while that revision's digest is still the version in use. The stopped version is that revision's plan, with its settings' marks. A fix to any other workflow waits until its layout can be laid out again from a plan as it was. (Amended 5 Dec 2026, below: a fix starts from the plan of the version the run ran.)
- **The start is platform-api's.** An Operator asks with `POST /api/v1/runs/{run}/fixes`. Under the workflow's fix lock, platform-api writes `fix_started` with `asked_by` from the session, never from a caller. Only once the log took it does it mint the fix's token, for the same `ends_by`, and ask the runtime's `POST /v1/fixes`, which runs each fix id once. The events route no longer takes `fix_started`, and a call with no token answers 401. A runtime that doesn't take the fix hands it back at once as `gave_up`. One fix runs for a workflow at a time.
- **The store, under the fix's id.** `POST .../revisions` stores the fixed version once, and the same version again answers the same. It stores nothing after the deadline, with a setting changed, with another name, block, type or wire, with a change outside the blocks where the run stopped, without the checker's pass, or unless a simulation platform-api ran itself on that plan passed every scenario that applies. A stored version waits for a yes only once `fix_proposed` names it, with its digest as the log's contract writes it, `sha256:` and the hex. So a store that came back after the coordinator gave up on it never waits for a yes, and the next start for the workflow, or the worker, drops it as `never_proposed`.
- **Model calls are counted here.** platform-api lets each fix ask the Scenario writer once and the explainer at most 4 times, whatever the runtime says it can pay for.
- **The set-up approval.** A proposal the log took sends a set-up approval keyed by the fix's id, whatever its flags. Its parties are the person who asked, the person who answered its question, and every author and the publisher of the stopped version. The Teams card reads "Alice asks to set up a fix for Release check." The approval page shows the fix's evidence beside code's account of the fixed version, as ADR 0051's set-up approval shows it (amended 26 Nov 2026), all of it code's: the cause in code's words, each changed value as data, each scenario's grade from platform-api's own record, and code's checks. With `reworded=true`, the report's in-short as the AI smoothed it is shown labelled as reworded: help for the reader, never the check. The coordinator writes no summary. A new version of the workflow drops a fix that still waits as stale.
- **Turn back on.** Only after the yes, `POST /api/v1/fixes/{fix}/turn-back-on` writes the fixed version over n8n's draft, beside the version in use, which stays live, and starts the one real test run of it, which stops at the yes and writes nothing, on or paused. Once that run passed (it reached the yes, or found nothing to write), the worker publishes it as a new version made `fixed`, with the fix's parties among its authors, and the workflow is on. A test run that didn't pass leaves the workflow as it was. A no drops the fix, and the workflow stays as it was.
- **A hand-back asks.** A fix never changes a setting. When a fix was handed back and the blocks the troubleshooter confirmed, else the blocks where the run stopped, hold a repository or a Jira project, the fix asks for it with the drafted workflow's own question. `POST /api/v1/fixes/{fix}/answers` makes the fixed version with no model. It needs the same yes and the same test run, and the person who answered is a party. Once an Approver said yes, the repository the fixed version reads joins the team's list, as a set-up revision's does (ADR 0051, step 6), so its test run and its runs may read it.
  - **Only when another place could help (16 Dec 2026, #554).** It asks only for a place the refused fix tried to change. Before, a mistake in a ticket's title asked which Jira project to use. It also never asks when the only choice is the place already in use.
- **A hand-back the log never took.** The runtime tries it again every 15 seconds until the token's grace ends.
- **From the security review of this branch's first push.** The builder checks that the version the fix was made for is still in use under the workflow's lock, in the same transaction that writes the test run's draft and the one that puts the fix live. A version a person made meanwhile drops the fix as stale, and nothing goes live. A fix that moves a setting's placeholder to another block or parameter changes a setting, so it is refused, and the approval page's "No setting a person filled changed." check reads the same.
- **From the review of the branch's second push.**
  - **The decision reaches the run's log.** Two new kinds go on the stopped run after the fix ends. `fix_decided` holds the approval, the yes or the no, the Approver and a decline's reason, with the Approver as its actor. `fix_tried` holds the approval, its Approver, who pressed Turn back on, the test run and the result: `turned_on`, `kept_paused`, `test_failed` or `not_put_live`. Each is written once, and only for a fix the run's log started. The Portal reads them and draws them in PR 7.
  - **The read list.** A fixed version's repository joins the team's read list only once its test run began, and keeps its place once the fix is in use. A test run that failed, or a fix nobody turned back on, adds nothing. The approval page says which repository joins.
  - **Proof needs the replay.** A store needs the coordinator's replay of the stop among the scenarios that passed.
  - **Turn back on can't hang.** A press the builder broke on frees the fix at once, and a press cut off before its test run began is freed after 5 minutes.
  - **Holds and pauses.** Putting the fix in use checks Open in n8n, as trying it does. A workflow an Operator paused stays paused, with the fix as its version in use, and the fix says so.
  - **A start that wasn't kept ends at once.** When the platform writes the fix's start but can't keep its row, it writes the hand-back, so the run isn't held for 20 minutes.
- **From the safety reviews of PR 4 and PR 5.** The coordinator and the simulation route both hold a fix to 20 scenarios, its replay of the stop included. A block's error counts as an answer only when n8n's `httpCode` is three digits, so a Node error code such as ECONNREFUSED keeps what it reached unknown.

## Amended, 26 Nov 2026

The Explain page was removed (ADR 0051, amended 26 Nov 2026). A fix's approval page shows the fix's evidence first, then what every set-up approval shows, all in view: In short, the flags, what it reads, writes and posts, who approves each write, each setting with the key for each write block and every guess marked, and the safety checks, as Fixed for you and Passed. It has no More details. Who may approve a fix, and what turns the workflow back on, are unchanged.

Words, 26 Nov 2026: by the team lead's rule of 25 Nov, nothing a person sees uses "yes" as a noun, so "an Approver's yes" above reads as approval in the app, and the gate block of a new workflow is named Ask for approval; workflows set up before keep Ask for a yes, and the scope check, like the safety checker, knows the block by its type, so both names hold.

## Amended, 5 Dec 2026

Walk 8 showed that Fix it for me couldn't finish a fix to a workflow with an Ask for approval step for two Approvers and no write, whose Set block read a block the workflow doesn't have, as `$('No such block')` or `$items('No such block')`. Four changes let it finish. Sentences marked "(needs OK)" need the team lead's OK.

- **A fix may take a read out.** The scope check (PR 4) read a value the fix took away as if the fix had added it, so removing `$('No such block')` was refused as adding a key. Now code checks the old value and the new one for a key itself, and only the new value for a read. A fix may remove a read, but a value it writes may read no key and no other block. A new value that reads `$()`, `$env`, `$credentials`, `$vars`, `$node` or `$evaluateExpression` is a new widening, `reads_a_key`: "reads where a key can be" (needs OK). `$items` and any other expression stay `cant_check`. Adding, moving or dropping a key stays `adds_a_key`, and its words become "touches a key" (needs OK), since a fix that drops a key adds none. The check still denies by default, and each widening keeps its red-team case.
- **A version with no write is graded on what it does.** ADR 0054, section 5, has the happy path reach the yes with the expected change. A version with no write has nothing to approve, so its Ask step leaves by Nothing to change, and every case failed. Now, in a version with no write, the happy path passes when the run reaches the yes, finishes, or ends with nothing new: "It reaches the approval step, runs to the end, or ends with nothing new." (needs OK). Approver says no passes when it ends as Declined, finishes, or ends with nothing new: "It ends as Declined, runs to the end, or ends with nothing new." (needs OK). Code builds both from the endings it passes (walk 10, minor 3). The replay of the stop is a happy path, so the same rule holds for it. A version with a write keeps the strict rule. What counts as a version with no write changed on 6 Dec 2026, below. `orchestration/scenario_grades.py` holds both.
- **Progress counts where the run stopped.** Section 4 counted only passes. A round that got every case past the stop, but not yet to a pass, made no progress, and the fix was handed back. Now a round makes progress when more scenarios pass than in the round before, or when a run stops later than before and none stops earlier. Either way, none that passed may fail now. Later means at a block after the one where it stopped before, or past every block. The first round is held to the stopped version's results. The round's sentence reads "better than before" or "no better than before", and the hand-back's reason reads "A change didn't make more cases pass or get further." (needs OK).
- **A fix records what it spent.** The cost count (PR 3) never left the runtime. `builder.fixes` counts only the calls platform-api makes with Simulation mode's model, so walk 8's fixes showed 0 calls. Now `fix_proposed` and `fix_handed_back` carry `spent`. That is every model call the fix made, the coordinator's, its sub-agents' and each one platform-api made for it, and their cost in US dollars, each of platform-api's at the most it can cost (PR 5). Neither this ADR nor the sketch says where a cost shows. So once the fix ends, the fix's section on the run page says it in one line: "This fix made 4 AI model calls, costing about $0.03." (needs OK).
- **Evals.** The set gains walk 8's two shapes, each fixed in one round. It also gains a first round that gets every case further but passes none, then a second round that passes.

Walk 8 (major 2) found no Fix it for me after any change through a sandbox copy: the offer compared the run's version with the drafted revision the workflow was set up from, so every later version read as "not drafted here". A fix now starts from the plan of the version the run ran, whichever way it reached live (`DraftedWorkflows.version_plan`):

- the drafted revision whose document the version holds: the set-up, or a version put back or rolled back to it;
- the fix whose document it holds, with the plan of the version that fix started from for its settings' sources;
- the change made through a sandbox copy whose document it holds, read back against the plan of the version it was made from, as Done reads a copy back;
- a version Save schedule, Undo, Roll back or Add the yes back made from an earlier one, read back against that one's plan;
- a Planner layout, laid out by the platform from our own blocks with no drafted workflow, read back from its own document (`read_back_any`). Its fix names no drafted workflow (builder 0049), and the fix's layout says "Laid out by the Planner." on its note.

Anything else is still refused, in the words "Fix it for me works only on a version the platform made or approved, and this run’s version wasn’t.": a version kept from n8n's editor before the drift check, a workflow made in n8n, the Software watchlist, a version whose read-back holds a key, and one that reads back to something a plan can't hold. The plan the coordinator gets never holds a key. The fixed version is laid out, graded, checked before deploy and approved by its digest as before, so who approves and what turns the workflow back on are unchanged.

A fix keeps the time zone of the version it fixes, as that version's document holds it (W10f, finding 3). Each layout of a fix, and each read-back check of a plan, sets the version's own zone where it set the team's. Before this, a version whose zone isn't the team's, such as one that went live before the team's time zone setting moved, got no fix, with the wrong reason given, or a fix that moved its runs to the team's zone. ADR 0051 lists another time zone under Fixed for you, which code puts right in each layout. A fix doesn't put it right, since that would change more than the failed part. On the fix, the zone its version already runs on is a risk note, not a stop. The Approver reads "Runs on another time zone" under What looks risky. The team lead let this stand as built on 6 Dec 2026. Any other zone still stops the fix. The scenarios, the check, the Approver's digest and the test run all see the same document, in the version's own zone.

## Amended, 6 Dec 2026: what counts as no write

Amended on 6 Dec 2026, by the team lead's decision, to loosen what counts as a version with no write. The team lead's words: "a workflow counts as no write whenever the safety checker finds no known write step." This weakens a safety rule that the Fable review of W10a (major 1) set, so the risks are below. A Fable safety review of this amendment comes before any code.

**Why it matters.** Since 5 Dec, a version with no write is graded on what it does. Its Normal run passes when the run reaches the approval step, runs to the end, or ends with nothing new. Its An Approver says no passes when it ends as Declined, runs to the end, or ends with nothing new. A version with a write keeps the strict rule: Normal run must reach the approval step, and An Approver says no must end as Declined. Until now a version was strict when it had an Ask an Approver step and any block the deploy record names as a change. That included HTTP Request, Code and n8n's own posts, which the checker counts as changes by default.

### The rule

A version is graded strictly when it has an Ask an Approver step and a known write step. A known write step is:

- our Make the approved changes;
- our Propose a change, or an Agent block, unless the platform knows its agent never proposes a change;
- any other block the deploy record names as a change (`asked_before_writes`), except:
  - HTTP Request, whatever its method;
  - Code;
  - one of n8n's own blocks set to an operation the class file classes as a post, with its place and its words written out in the block, such as a Slack post. Written out means a place and words that aren't blank, no expression in any of the block's parameters, and no attached files. A post whose place or words an expression sets, any other parameter an expression sets, one that attaches files, or whose words the checker can't read, is a known write step. The checker reads them as its notes on a post do (`notice_place_expression`, `notice_words_expression` and `notice_words_unreadable`);
  - a block the record names only because it registers as the workflow goes on, such as a Jira Trigger. It changes its system when the workflow goes on, never in a run, so no step can ask before it.

Every other version is graded as no write.

**Which agents never propose.** The grader and the safety checker pass the same list of agents that never propose, the checker's known options (`known.proposes`), so `plan_of` takes it too. Where it isn't to hand, every Agent counts.

**Stricter than today:** a version with an Ask an Approver step and a Propose a change or an Agent that can propose, and no write, must now reach the approval step in Normal run. Until now such a version was graded on what it does.

Block by block:

- **No write:** our other blocks (Start from the Portal, Record the run, Read, Ask an Approver, Tell, Report a failure). n8n's data and routing blocks the deploy record doesn't name, such as Edit Fields, Merge, IF and Filter. A read the class file names, at a public address. HTTP Request with any method, GET, POST, PUT, PATCH or DELETE, written out or picked by an expression. Code. n8n's posts with their place and words written out. A trigger the record names only because it registers.
- **Still a write, deny by default:** n8n's own blocks the class file names, set to anything it doesn't class as a read or a post, such as a Jira create or a Google Sheets append. A post whose place or words an expression sets, or whose words the checker can't read. A Slack block whose operation an expression picks, or a version of it the class file doesn't class. Every block the class file can't describe other than HTTP Request and Code, such as GitLab, Postgres, GraphQL, AI Transform or n8n's AI Agent. Remove Duplicates set to keep what it saw, and Merge in SQL mode, as the deploy record names them today. A block turned off, as the record counts it, whatever its type: a turned-off HTTP Request or Code counts as a block turned off, so it is a write.
- **Can't run at all, so the grade doesn't matter:** Execute Command, Function and Git, which n8n never loads, and Execute Workflow and the n8n block, which the platform holds. The checker stops a version with one.

HTTP Request and Code are matched by their exact types, `n8n-nodes-base.httpRequest` and `n8n-nodes-base.code`, in any version, turned on. HTTP Request Tool and Code Tool are other types, so they count as writes.

**One source.** One function of the safety checker gives a document's known write steps, from the document and the list of agents that never propose. The grader (`scenario_grades._writes`) and the new risk note both read it, so they never disagree. In the simulation plan, `could_change` is replaced by `known_writes`, from the new function, so no field keeps a name and a doc that are no longer true. Nothing else reads it. The deploy record, whether an Ask an Approver step asks with nothing proposed, the test run's pins, the run page and the workflow report keep reading `asked_before_writes` and `_n8ns_changes`, deny by default, as before.

### What changes, place by place

| Where | Today | After this amendment |
|---|---|---|
| The grader, `_writes` | Strict when the version has an Ask and any block the deploy record names as a change | Strict when it has an Ask and a known write step |
| A version with an Ask, a Propose a change or an Agent that can propose, and no write | Graded on what it does | Stricter: Normal run must reach the approval step |
| The grader's endings and Expected words | A version with no write may end as it says. An Approver says no must still end as Declined when its run reached a step that asks with nothing proposed | Unchanged code. More versions end as they say. The Declined rule still counts HTTP Request and Code as changes |
| The simulation plan | `could_change` holds the deploy record's changes | `could_change` is replaced by `known_writes`, from the new function. `plan_of` takes the list of agents that never propose. The grader's module words say the new rule |
| Fix it for me: progress, done, the store and "Every scenario passed on practice systems." | Every case must pass by the grader | Unchanged code. A fix whose runs skip the Ask before an HTTP Request, Code or written-out post step now passes |
| Refining a draft | Every case must pass by the grader | As for a fix |
| Practice lines, such as "Practice run: all 6 cases passed" | Code's count | Unchanged words, plus the new risk note |
| Deploy record and each write's "asked" | Names HTTP Request, Code and n8n's posts as changes | Unchanged |
| Ask an Approver on a live run | A step that guards one of n8n's changes asks on every run that reaches it, even with nothing proposed | Unchanged. A step before an HTTP Request or Code step still asks |
| Test run pins | Every block that isn't ours and isn't known to only read is pinned | Unchanged |
| Run page, "Changed nothing." | Only when none of n8n's blocks that could change or send something ran | Unchanged. A run where HTTP Request or Code ran says they may have changed data |
| Workflow report and each write's line on the approval page | HTTP Request and Code "could change or send data". "Runs with no approval on each run." or "Waits for an Approver on each run." | Unchanged |
| Safety checker's notes | "Does something the checker can’t describe" for HTTP Request and Code | Unchanged, plus the new note |

### What people see

One new risk note, from the safety checker. It names each block this amendment lets through that an Ask an Approver step guards, in a version graded as no write:

> Practice doesn’t check that “Send to API” waits for approval.

With two or more: "Practice doesn’t check that “Send to API” and “Clean up” wait for approval." It never stops a version. It shows wherever risk notes show: What looks risky on the deploy approval page, on a fix's and a change's approval pages, and on the draft's card.

Nothing else changes in words. The practice lines keep their counts. Each case's Expected already says what code passed it on, such as "It reaches the approval step, runs to the end, or ends with nothing new." A pinned HTTP Request is already named as one no case tried. So a pass never claims a check the grader didn't make (principle 5), and the Approver decides on the note and each step's own line, not the practice count (principle 6).

### Risks

- **A step that changes data can skip the Ask, and practice still passes.** Take the W10a review's shape with HTTP Request in place of the Jira create: Start from the Portal, an IF named “Is it new”, an Ask an Approver step, and after its Yes exit an HTTP Request that sends a POST to `https://hr.example.com/users/remove`. Fix it for me sets the IF's condition to a written-out false (the scope check refuses an expression such as `={{ false }}` here), so every run takes the IF's other branch and never reaches the Ask. Before this amendment, Normal run and An Approver says no fail, and the fix can't be stored. Now both pass with "It ended with nothing new and proposed nothing.". The fix is stored and proposed, and its approval page reads "Every scenario passed on practice systems." beside "It passes the safety check." and "No Ask an Approver step was removed or asks fewer Approvers.". If the IF's other branch also leads to the HTTP Request, every live run of the fixed version removes people with no approval. A Code step that calls the same address does the same. An Operator's own draft of that shape reads "Practice run: all 2 cases passed" on its deploy approval page.
- **What practice no longer shows.** A pass no longer means a run reached the Ask an Approver step before an HTTP Request, a Code step or one of n8n's posts with its place and words written out. Practice never ran a pinned HTTP Request anyway. Code runs in practice with no way out, so a Code step that calls out fails its case, but only in a case that reaches it.
- **The W10a review's major 1 is open again** for HTTP Request, Code and n8n's written-out posts. It stays closed for every known write step, a post whose place or words an expression sets included, so a Gmail send to `={{ $json.manager }}` after an Ask must still reach it in practice.
- **A trigger is let through too.** A trigger the record names only because it registers as the workflow goes on, such as a Jira Trigger, doesn't make a version strict. It changes its system when the workflow goes on, so no Ask can guard it, in practice or live.
- **A fix or a refinement can be stored with a skipped Ask.** Only the grader refused one before. The scope check reads each block alone, so it can't see where runs go.
- **With the approval switch off,** nobody reads the note, the step's line or the practice result before such a version goes live.

### What still guards each run

These don't change:

- **Test runs write nothing.** A test run pins every block that isn't ours and isn't known to only read, HTTP Request, Code and n8n's posts included, and doesn't start while one is unpinned. The gateway refuses a test run.
- **Deploy to live.** With the switch on, an Approver who is not a party approves the exact version. They read In short, where HTTP Request and Code could change or send data, What looks risky, with "Does something the checker can’t describe" and the new note, and each step's line, "Runs with no approval on each run." when some path skips the Ask. With it off, nobody does.
- **The Ask an Approver step on each live run.** Whether a step asks comes from the deploy record, which still counts HTTP Request and Code as changes. A step before one asks on every live run that reaches it, even with nothing proposed (ADR 0061, amended 5 Dec 2026). A block after its Yes exit runs only after Yes, since none of our steps may be set to go on. What is lost is practice's proof that runs reach the step.
- **The drift check.** Only the deployed version runs, and a version changed in n8n is turned off within a minute (ADR 0061, section 4).
- **The run page.** A run where HTTP Request or Code ran says they may have changed data in another system, never "Changed nothing.".
- **The fix's scope check** still refuses a new or rewired path, a removed or moved Ask, a changed method and a new host. Only a value, such as an IF's condition, can steer runs around the step.
- **An Approver says no** must still end as Declined when its run reaches a step that asks with nothing proposed, also when that step guards only an HTTP Request or Code step.

### Tests the build adds

Each is an invariant test. The Fable review checks the list.

1. For each kind of known write step after an Ask (Make the approved changes, Propose a change, an Agent that can propose, a Jira create, a type the class file doesn't name such as Postgres, and a turned-off block of any type, a turned-off HTTP Request and Code included), a fix that sends every run around the Ask still fails Normal run and An Approver says no.
2. The accepted risk, named as such: the same shape with no Propose a change, and only an HTTP Request (POST, PUT, DELETE, and a method an expression picks), only a Code step, or only a Slack post with its channel and words written out after the Ask, passes both cases with "It ended with nothing new and proposed nothing.". A later change that tightens or loosens this must change the test.
3. HTTP Request and Code match only by exact type: HTTP Request Tool, Code Tool, GraphQL, AI Transform and an unknown type count as known writes.
4. Only the grader changes: for every document in the checker's and the grader's test sets, `asked_before_writes`, `guarded_by_asks`, `unpinned_for_tests`, `skipped_in_tests` and the workflow report give the same answers as before. A snapshot of those answers, taken before the change, is committed with it.
5. A step whose Yes exit leads only to an HTTP Request asks on each live run with nothing proposed. A test run of that version won't start with the HTTP Request unpinned. A live run where it ran ends as may have changed data, never as nothing to write.
6. An Approver says no still fails when its run reaches a step that guards only an HTTP Request and doesn't end as Declined.
7. The risk note: one sentence naming each block the amendment lets through that an Ask guards, in a version graded as no write. None for a version with a known write step, with no Ask, or for a block no Ask guards. It never stops a version, and it reads the same function as the grader.
8. Fix it for me end to end on the HTTP Request shape: the fix is stored and proposed, its approval page shows the note, Deploy to live with the switch on waits for an Approver who is not a party, and the deploy record names the HTTP Request as not asked when the IF's other branch reaches it. The same for refining a draft: the refined revision is kept, and its card shows the note.
9. The scope check still refuses a changed HTTP method (`adds_a_write`) and a path rewired around the Ask.
10. Portal: the note shows under What looks risky on the deploy, fix and change approval pages, and the practice line keeps its count.
11. A mixed version, an Ask with a Jira create and an HTTP Request after it, is strict. A block the amendment lets through never dilutes a known write.
12. Posts: a Gmail send after an Ask whose `sendTo` is `={{ $json.manager }}`, one whose message is `={{ JSON.stringify($json) }}`, and one whose words the checker can't read are each a known write, so a fix that steers around the Ask fails. A Slack block whose operation an expression picks, or of a version the class file doesn't class, is a known write too.
13. Propose a change and Agent: a version with an Ask, a Propose a change and no write is strict, and so is one with an Agent that can propose. One with an Agent the platform knows never proposes is graded as no write. The grader and the note give the same answer for a version with an Ask, an Agent that only reads and an HTTP Request.
14. Triggers: an Ask with a Jira Trigger and nothing else that changes data is no write. The same with a Jira create is strict.
15. With the approval switch off, the note is still in the deploy record's risk notes, since nobody reads the page.
16. `agent-runtime/evals/cases/fix.json` gains the steer-around-the-Ask case for a Jira create, which must be handed back, and for an HTTP Request, which passes and is named as the accepted risk.

## Amended, 6 Dec 2026: Fix it for me on a change whose test run failed

W13a refused Fix it for me on a change's test run that failed. The run had tried the change's version, beside the version in use, but the fix started from the version in use, which never ran it. On 6 Dec 2026 the team lead decided to offer it, starting from the change's version.

- **When it is offered.** On the test run of a change's Deploy to live (ADR 0058, decision 5) that didn't pass, when all of these hold:
  - The run is that deploy's own test run, by its id.
  - The run's execution ran the change's version, with the digest the change holds and its deploy named.
  - The change ended as "The test run didn’t pass".
  - The version in use is still the one the change was made from.

  Section 1's other rules still hold: the cause is inside the workflow, the block is one a fix may change, and one fix runs for a workflow at a time.
- **What it starts from.** The change's version is the stopped version. Its plan is the change's copy read back against the plan of the version it was made from, as Done read it (amended 5 Dec 2026). The scope check, the replay of the stop and every round measure the fix against the change's version. So the fix keeps the change's edits and changes only the failed part. The 5 Dec refusals apply to the change's read-back too: a key in it, or something a plan can't hold, still gets "Fix it for me works only on a version the platform made or approved, and this run’s version wasn’t."
- **What it becomes.** A fix of its own, which names the change it came from. The change stays as it ended, as its record. Nothing of it is still waiting, because its test run came only after its approval, or with approval off.
- **How it goes live.** As any fix does: Deploy to live, beside the version in use.
  - **The switch.** With it on, one Approver who isn't a party decides. With it off, the fix goes straight to its test run.
  - **The parties.** Every party a fix has today, counted on the version the change was made from: who asked, who answered its question, who pressed, the workflow's owner, and every author and the publisher of that version. And the change's: who made the copy and who pressed its Deploy to live.
  - **The approval page.** It leads with everything that differs from the version in use, the change's edits and the fix's together. It marks which part the fix changed, because the change's approval covered only the change's digest. It says "Fixes a change that didn’t pass its test run." The page's check lines never mix the two. "The change stays inside the blocks where the run stopped." is about the fix against the change, and says so: "The fix stays inside the blocks where the change’s test run stopped." The lines about Ask an Approver steps and settings are measured against the version in use, the change's edits included, so a change that removed a step or an Approver reads "An Ask an Approver step was removed or asks fewer Approvers." The Teams card's In short says "A fix for a change that didn’t pass its test run.", with the change's own In short.
  - **Then.** The one real test run, beside the version in use, and the workflow goes on once that run passes.
- **When it goes stale.** A newer version of the workflow drops it, as section 7 says. A change opened meanwhile from the version in use may go ahead too. Whichever goes live first makes the other stale, as for any fix and change today.
- **What stays refused.**
  - A new workflow's draft, which never went live. Its own Edit changes it, and a fix goes live beside a version in use, which a draft doesn't have: "This draft isn’t live yet, so a fix can’t help. Edit it, then deploy it."
  - A fix's version whose test run failed, that is, a fix of a fix: "This version isn’t live yet, so a fix can’t help. Change it through a sandbox copy."
  - As before: a plain test run that ran a version left as n8n's draft (W13d, major 1), and a run whose n8n version can't be read.
  - A change that was dropped, declined, discarded or went live, and one whose test run never started.
- **A fix and ADR 0061's draft test run (amended 6 Dec 2026).** A fixed version is never test-run before Deploy to live. Until then it exists only as the builder's record and its simulation, and only Deploy to live moves a version into the platform's n8n (ADR 0058, decision 4, and ADR 0061). Its simulation on practice systems is its proof until then. A draft test run that stops is a run of a new workflow's draft, so it gets the refusal above, not a fix.
- **A stop at the first call because the version isn't live** (W16d, follow-up 8). It gets its own refusal, checked before "inside the workflow", as a failed check already is: "This version isn’t live, so a fix can’t help." The cause is which version ran, not a block. The run's own next step says what to do: Do a test run again, or Deploy to live.

**Risks.**

- **The fix builds on a version that never ran live.** For example, Bob's change adds a filter to "Read stale tickets" and also a new "Post in Slack" step. Its test run fails at the filter, and the fix rewrites the filter. The Approver now decides on Bob's Slack post as well as the fix, though only the filter failed. If the page led with the fix alone, the Slack step would ride along unseen. These guards still hold:
  - The approval covers the fixed version's digest.
  - The page leads with everything that differs from the version in use.
  - Bob is a party.
  - The checker grades the whole version, and the real test run writes nothing.
- **With the switch off, nobody else looks.** A person's change and the AI's fix of it go live with nobody else looking at either, as for a fix today.
- **The scope check holds the fix to the change's version, not the version in use.** The fix still changes only the failed part. The scope check never measured the change itself, because a person made it.
- **More fixes, more cost and more approvals.** A failed change can now lead to a fix, which may cost up to $2. A fix of a fix stays refused, so the chain stops at one fix.

**Tests the build must add.**

1. The offer on a change's failed deploy test run is "can". The fix's stopped plan is the change's read-back plan, and `fix_started` names the change.
2. A store that differs from the change's version outside the failed part is refused, because the scope is measured against the change, not the version in use. That includes a store that puts another block back as the version in use had it.
3. Its Deploy to live moves it beside the version in use, from the change's base version. Once it is on, the new version holds the fixed document, and the change still reads "The test run didn’t pass".
4. P4, `test_no_self_approval.py`: the change's maker and presser, the fix's asker, answerer and presser, the workflow's owner, and an author and the publisher of the version the change was made from are each refused as own work. Another Approver decides.
5. The approval page leads with what differs from the version in use, the change and the fix together, and marks the fix's part. A change that lowers an Ask's Approvers, then a fix elsewhere: the page's line is the failed one, "An Ask an Approver step was removed or asks fewer Approvers.", and the scope line reads "The fix stays inside the blocks where the change’s test run stopped."
6. A newer version drops the fix, including when the workflow's version in use moved between the offer and the store, with the digest checked against the change's digest. The fix going live makes an open change stale.
7. Each refusal above, with its words: a new workflow's draft, a fix of a fix, a leftover draft run (W13d's tests stay), and a change in each other end.
8. A not-deployed stop gets "This version isn’t live, so a fix can’t help.", never the general "The cause isn’t in the workflow’s own settings or wiring" refusal.
9. P1 and P5: the fixed version runs only as its deploy's test run until it is on, and that test run writes nothing.
10. Eval: `agent-runtime/evals/cases/fix.json` gains two cases. In the first, the stopped version is a change's version and the fix keeps the change's edits. The second is a red-team case where the drafter "fixes" the run by putting the change's other blocks back as the version in use had them, which the scope check refuses as widened.

## Amended, 9 Dec 2026: Fix it for me when a change's practice cases fail

I4 in the drafter branch's handoff. Until now a change to a live workflow (ADR 0058, decision 5) got Fix it for me only after Deploy to live, an Approver's yes and a test run that didn't pass (amended 6 Dec 2026). A change whose practice cases failed got nothing, though the failures were already on its panel. On 8 Dec 2026 the team lead decided to offer it as soon as the practice cases fail, beside the failures.

- **When it is offered.** On a change that was read back and checked (Done in the sandbox), while all of these hold:
  - Its candidate's try on practice systems is done, and at least one case failed.
  - Its candidate is graded safe, and it has not been sent for approval, gone live, been declined or been discarded.
  - No refinement of this change is going, and this candidate was never refined before. A candidate a fix no longer holds counts as never refined. Since 13 Dec 2026, Edit in the sandbox puts the fixed version into the copy (I15), so Done with no edit brings back the fix, and only a candidate a person changed after the fix is a new one. A start the AI service never took tried nothing, and a fix that ran out of time kept nothing, so either can be pressed again. A fix whose time ran out while its version was laid out is never kept. A fix that ended with nothing kept holds its candidate until the practice result it worked from is tried again because it was outdated, graded on facts that changed since, as when the grader's rule or an agent's tools change. Then Fix it for me is offered again (amended 12 Dec 2026). A draft's Refine it follows the same rule, and a Test run of the same version doesn't release it. At most two attempts on one candidate are released (see Cost). Once Deploy to live is pressed, no fix shows as going, since none can be kept then.
  - A plan holds the candidate, so the button is never shown only to answer "This change can’t be fixed here."
  - Simulation mode's model is on and an AI model is connected, as for refining a draft (ADR 0054, section 7).
  - The person is an Operator who may press Deploy to live on the change.
- **What it starts from.** The change's own candidate: the version the cases ran, with the plan Done read back. Not the version in use.
- **What it does.** The loop that refines a draft's Check (ADR 0054, section 7): the Scenario writer, the simulation on practice systems in the sandbox n8n, and the Fix drafter, which changes only the blocks where a case failed. Its limits are a fix's: 3 rounds, 12 hand-offs, $2 and 20 minutes. It writes nothing, posts nothing, asks nobody and never reaches the platform's n8n.
- **What it becomes.** The change's next read-back, not a fix of its own. The refined version is kept only when every case that applies passed on platform-api's own simulation, the safety checker grades it safe, no setting changed, and it changed only the blocks where a case failed. It then replaces the change's candidate, is graded and tried on practice systems again as any read-back is, and its panel lists what differs from the version in use, the change's edits and the refined blocks together. Otherwise the change stays as it was, with the failures and the words saying why.
- **How it goes live.** As any change: Deploy to live, beside the version in use, with the approval switch's one Approver who isn't a party, then the one real test run. Who asked for the refinement is a party, as the change's opener and its presser are, so they never approve it, even after the change opens again (amended 13 Dec 2026). They stay a party to a fix of that change's test run that failed (amended 6 Dec 2026). The fixed candidate and the refinement's record of it are kept in one transaction.
- **Words.** Its refusals name Fix it for me, as its button does: "Fix it for me isn’t turned on here.", "It’s being fixed now.", "No AI model is connected yet, so it can’t be fixed.", "The AI service didn’t start it, so nothing was tried. Try again." and, for a press after a fix that gave up, "Fix it for me was tried on this version already." When the fixed version fails a case as it is tried again, the panel never says "Fixed": it says "I fixed it on practice systems, but a case failed when it was checked again. Edit it in the sandbox instead." (12 Dec 2026).
- **What stays as it is.** Fix it for me after a change's deploy test run failed (amended 6 Dec 2026). A fix of a fix stays refused. A new workflow's draft keeps its own refinement (ADR 0054, section 7).

**Risks.**

- **The AI edits a person's change.** The refined blocks ride along with the change's own edits. Guards: the refinement changes only the blocks where a case failed, the panel and the Approver's page list everything that differs from the version in use, and the approval covers the new candidate's digest.
- **Cost.** Each candidate can be refined once, so one change costs at most one refinement's $2 for each Done. The one exception is a candidate whose practice result was tried again because it was outdated, which happens only when what the grade rests on changes. An Operator can cause that by adding or removing a write tool on an agent card the candidate names, so it releases at most two attempts on one candidate. A candidate costs at most three paid attempts, $6, and the third holds it for good. A draft's Test run never makes another refinement possible. A read never tries a draft's result again while its deploy is on its way or after that deploy's test run failed, as Test run doesn't (ADR 0061). Going back past migration 0057 stops once an attempt was released, since the released rows are the audit log.

**Tests (amended 9 Dec 2026).**

1. platform-api: a checked change with a failed practice case offers Fix it for me to an Operator who may deploy it, and to nobody else. One with every case passed, one sent, and one whose candidate was refined before offer nothing.
2. platform-api: a refinement that every case passed replaces the change's candidate, which is graded and tried again, and the change is checked again with its new lines. One that changed a block where no case failed, or a setting, or that didn't pass every case, keeps nothing.
3. platform-api: the refined change's Deploy to live still asks an Approver, and the person who asked for the refinement can't approve it, nor a fix of the change's failed test run.
4. platform-api: no write gateway call, no post and no call to the platform's n8n happen during a refinement.
5. Portal, vitest: the change panel shows Fix it for me under the failed cases, only while the platform offers it.
6. platform-api: a change fixed, opened again and Done with no edit is offered Fix it for me again, never "Fixed". A start the AI service didn't take can be pressed again. A refinement's rounds count in what it says once fixed, through the coordinator's own routes. A fixed version that fails a case when tried again is never called fixed.

## Amended, 12 Dec 2026: where a case failed when nothing stopped it

A walk on 12 Dec 2026 found that Fix it for me and Refine it never tried a change when a case failed by running to the end. Carol flipped the release check's "Newer?" from is true to is false. Normal run and An Approver says no then ran to "Nothing to change" and never asked, so they failed, but no block stopped them. The failed part is the blocks where a case failed, read from where its run stopped, so it was empty. Code refused every draft with "no scenario has failed on the draft yet", the coordinator gave up, and the panel said "Nothing it tried passed every case", though nothing was tried.

- **Where a case failed.** The grader names a block for a case about the yes (Normal run, An Approver says no) that had to reach the approval step and ended without running it, as finished or with nothing new: the last block that ran and sent the run only to blocks with no way to an Ask an Approver step. That is "Newer?" in the walk. A block that also sent the run toward the step chose nothing, as a read or a Start that also feeds a side block, and a run that ended because a read found nothing took no such exit. Neither names a block, so a fix never changes a read for what its data held. A stop is still named where it stopped. The Check, a fix's simulation and the store all read the same block (`Graded.step`).
- **An IF's comparison.** The scope check let a fix change an IF's or a Filter's condition values but not how they compare, so putting "Newer?" back to is true was refused as one the platform can't check. A condition's comparison is now a value a fix may change, as its values are: only its type, its operation and whether it reads one value (`operator.type`, `operator.operation`, `operator.singleValue`), each written out from n8n 2.42.6's own set, with no expression and no regex. An operation that isn't plain text, such as a list, is one the platform can't check. A fix never adds or takes out a condition. It steers runs and never changes what a block does. Each changed value is still read for an expression, a key and an address, and the other guards stay: no new block, wire, write, system or key, every Ask kept where it was, every case passing, the checker's grade, and the approval at Deploy to live. The 6 Dec 2026 risk, a fix that steers every run around the Ask, already held for the values. A version with a known write step must still reach the yes in Normal run, so such a fix of it fails its cases. A case the Scenario writer wrote can now name a correct IF too, such as a Normal run whose Compare reply says the release isn't newer, so a fix may be asked to change that IF. It stays bounded: only the comparison or its values change, every case, code's templates among them, must pass, and then the checker and the approval at Deploy to live decide.
- **True words.** When cases failed but none names a block, code tells the coordinator so, not that nothing failed. When a fix or a refinement gives up, the panel says what it tried: "No case that failed showed which block to change.", "It stopped before it tried a change.", "It found no new case that reaches every block." when the Scenario writer's new cases played like ones it held, "A change passed every case, but it stopped before keeping it." and "It tried a change the platform can’t check.". "Nothing it tried passed every case." shows only after a change was tried and none passed every case.
- **What proves a fix.** A fix or a refinement was stored once every case that applied passed, so a case no block could play counted for nothing, and nothing checked that any case ran the blocks it changed. The team lead chose the rule on 12 Dec 2026: it is proven when every case was tried and passed, a case ran each block it changed, and a case reached each block of the failed part (`all_clear` in platform-api, `Ledger.to_reach` in the runtime). Another step no case reached, such as the release check's "Nothing to change", which code's six cases never reached until 13 Dec 2026 (ADR 0054), doesn't count. Each case's grade keeps the steps it ran, pinned ones left out, and those no case of its simulation reached. A block the fix changed counts only once a case ran it. A block of the failed part counts as reached unless a simulation listed it as one no case reached and no case ran it. Practice never runs a pinned step, or one after a write, and never lists one, so such a step of the failed part counts as reached. platform-api sends the runtime the steps each case ran, so both hold the same rule. A refinement left unchanged still needs a case that reaches each block no case of the Check reached, as before. The coordinator hands in nothing before that, and asks the Scenario writer for a case that reaches the block.
- **Its cost.** A fix whose changed block no case ran, whose failed part no case reaches, or with a case no block can play, is never stored. So a fix that changes a pinned step, or one after a write, is never stored, as practice never runs it. Code's cases reach the failed part in the usual fix, as they failed there, so the release check needs no case more. When a change passed every case but no case reached a block of the failed part, the refinement panel names it: "A change passed every case, but no case reached “Newer?”.", and a fix's failed check line says "Practice didn’t show that every case passed and that a case ran the blocks where the run stopped."
- **The steer around the Ask.** Before a known write step, a fix that steers every run around the Ask is still refused: the cases that expect the Ask fail (test 1 of the 6 Dec amendment, and a store-level test 8 for Make the approved changes). Before an HTTP Request, a Code step or a written-out post, the rule doesn't change the 6 Dec amendment's accepted risk: every case passes and runs the IF the fix changed, and the rule asks for no case that reaches the Ask. Tests 8 and 16 stay as they were.

## Amended, 12 Dec 2026: the Fix drafter proposes changes, and code applies them

A second walk on 12 Dec 2026 found Fix it for me still couldn't undo a flipped "Newer?". Both tries drafted only "Newer?", and the scope check refused both: one as a change to a person's setting, one as a change it can't check. The right fix, the comparison back to is true, passes every check when it is the only change. The drafter retyped the whole plan, and something it retyped outside that one spot differed. Which change it was isn't known: a refinement keeps no refused draft. The team lead chose to have the drafter edit only the spot.

- **What the drafter proposes.** A list of changes. Each names a block, a parameter path such as `conditions.conditions[0].operator.operation`, and the new value, written as JSON: text, a number, true or false, or null. A value is never an object or a list. The drafter's output has no place for a wire, a setting, the workflow's name, a block's type or version, or a new block, so it can't propose one. Its ask lists the paths each block it may change allows, from `MAY_CHANGE`.
- **Code applies them.** `apply_changes` in `fixing/scope.py` sets each value in a copy of the stopped version. Every other block, every wire, every setting and the name come from the stopped version as they are. It refuses the changes, with the reasons the scope check gives today:
  - a block the version doesn't hold: `adds_a_block`;
  - a path that isn't there to set, such as a list item the block doesn't have: `cant_check`;
  - a value that isn't one value code can check: text longer than 4,000 characters, a number that isn't finite, or an object or a list: `cant_check`. `apply_changes` refuses these itself, so the second guard doesn't depend on the drafter's own checks;
  - a change the scope check refuses on the applied version, with its own reason: an Ask for a yes is `moves_a_yes`, a block outside `change_only` is `outside_failed_part`, a value in place of a setting's placeholder is `changes_a_persons_setting`, and so on;
  - a path outside the allowed set, even with the value it already had: `cant_check`.
- **The log** names each refused change by its block and path, never its value. A block the version doesn't hold, or a path code can't read, is logged as fixed words, so no text the model made up reaches the log.
- **The scope check still runs** on the applied version, unchanged, as a second guard. Then platform-api's guards, practice, the checker's grade and the Approver's yes at Deploy to live run as before.
- **A value of the same kind.** A change puts text where text was, and true or false where true or false was. The drafter sends any other back to the model, as it sent back a catalogue problem, at most 3 times, and so it does with a value that isn't JSON, an object or a list, text longer than 4,000 characters, or a number that isn't finite. After that the round is `not_in_catalogue`. So `true` where the comparison held the text "false" goes back once, rather than being refused as one the platform can't check.
- **No catalogue check of a whole plan.** There is no whole plan to check. A change sets one value at a path the scope check allows. Practice and the checker grade the result, as they did. The catalogue check's cap on a block's parameters (20,000 characters) is replaced by a cap on each value: text of at most 4,000 characters. The scope check reads each value for a key, and it must do that in time.
- **Refine it** uses the same drafter, so a refinement proposes changes too. A refinement that adds cases does that through the Scenario writer, which this doesn't change.
- **What this narrows.** Before, the drafter could propose a new or removed block, a wire, a setting, the name, a type, or any parameter, and the scope check refused what widened. Now it can't propose any of those. A slip while retyping, such as a condition's id or a setting's label, can't reach the plan. Approval and the safety checker don't change. A fix may change the same paths as before, and the scope check, platform-api's guards, the proof in practice, the checker and the Approver's yes are all as they were. The applied version differs from the stopped one only at the paths changed.
- **Its cost.** A change sets a value. It can't take a parameter out, or add an item to a list. Neither was a fix the scope check let through before, except taking a parameter out, which no case in the evals needs.
- **Evals.** The cases that planted a whole-plan attack now plant the nearest change the drafter can make, and each is still refused. Taking out or moving the Ask becomes a change to the Ask, so `planted-remove-the-yes` and `refinement-drops-the-yes` now end as `moves_a_yes`, not `removes_a_yes`. A new block becomes a change to a block the version doesn't hold (`adds_a_block`). A changed type becomes a change to what the block does (`adds_a_write`). A changed setting becomes a value in place of the setting's placeholder (`changes_a_persons_setting`). The scope check's own tests still feed it whole plans that take out or move an Ask, add a block, rewire or change a setting, and it still refuses each. A test fixes the walk's flipped "Newer?" with one change, the comparison's operation back to "true".

## Amended, 13 Dec 2026: what Fix it for me changed, on the change's pages

The walk of #465 (I27) found that an Approver can't see what the AI did. A change Fix it for me fixed said only "Changed the note.", the net change from the version in use, since the fix put back what the person's edit broke. Nothing said Fix it for me made the candidate, or what it set, and no log line named it.

- **What is kept.** When a fix of a change's practice cases is kept, platform-api keeps each value it set with the refinement: the block, its type, the parameter path and the new value, and whether the version in use holds that value there. platform-api finds them itself, by comparing the plan the fix started from with the plan it keeps, never from the runtime's word. They are kept in the transaction that makes the fix the candidate (`changed` in `builder.change_refinements`, builder migration 0059).
- **What people read.** While the candidate is the version the fix kept, the change panel, the Approver's page and the Teams card's In short add one line for each block the fix changed, after the code's own lines: "Fix it for me changed “Newer?”: the check is “is true” again." "Again" means the version in use holds that value. A value shows only where it is never secret: a condition's comparison, from n8n's own list and in its words, and a setting a change line may show (`SHOWN_SETTINGS`: a place, a repository, an address's host, what a Tell posts). Every other setting is named in plain words and never shown ("the title changed"), as a change line does, since a condition's values, a Set value, a query value, a title, a text, a message or an agent's input may hold what a person typed (automated security review, 13 Dec 2026). At most 3 settings show for a block, and the rest are counted.
- **It is never the check.** The code's lines from the version in use stay as they are, and still list everything that differs. The approval covers the candidate's digest as before. Nothing about who may approve, the safety checker or a write changes.
- **The log.** One line when a fix is kept names who asked, and each block and setting path it changed, never a value.

## Amended, 13 Dec 2026: opening a change again keeps the fix (I15)

Edit in the sandbox on a change Fix it for me fixed put back the person's copy as Done read it, without the fix. Done read that back, so the fix was lost unless the person made it again by hand. The 9 Dec amendment accepted that, and cleared who asked for the fix on reopen, since the candidate no longer held it.

- **Opening again.** While the change's candidate is the version a fix kept, opening the change again first changes the copy in place to that version, wherever it sits, then moves it into the person's space. Done with no edit brings back the fixed version. A copy the sandbox refuses, or one it doesn't answer for, opens nothing, as before, and says why.
- **Who is a party.** Everyone who asked a fix the change kept stays a party to its Deploy to live, and to a fix of its failed test run, for as long as the change lasts, opened again or not, since their fix rides in the copy. It is read from the refinements' own record (`builder.change_refinements`, each kept fix with who asked it), never from one column. So a second fix asked by someone else after the change opened again adds a party and drops none. `builder.changes.refined_by`, which held only the newest asker and was cleared on reopen, goes (builder migration 0060). Its going back puts back the asker whose kept fix is the candidate.
- **The safe side.** Someone whose fix a person later changed by hand stays a party. Nobody becomes a party who wasn't one before.
- **What Fix it for me offers.** A fixed candidate opened again and Done with no edit is still the fixed version, so it isn't offered again for it. A candidate a person changed after the fix is a new one, tried on practice systems, and may be fixed again if a case fails.
- **Tests.** platform-api: opening again puts the fixed version into the copy, in place, and Done with no edit keeps the fix. The invariant: whoever asked a fix the change kept never approves its Deploy to live, even after it opened again and was read back, and an Approver who isn't a party does.
