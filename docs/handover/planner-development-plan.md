# Planner conversation and reliability plan

## Goal

A support operator should be able to explain a task, answer short follow-ups, ask a side question, correct a detail and recover from a timeout without repeating the task. Preserve the existing desktop design. Permission, approval and execution decisions belong to the platform.

## Baseline to verify

- Inspect current main first. At revision 4502b898, PRs 633 through 638 had already landed. They cover draft recovery, chat isolation, retry and edit controls, approval identity, review accuracy, connection settings and run history. Reproduce outstanding behavior against the actual loaded build before changing it. Start with docs/handover/2026-12-21-desktop-review.md.
- Local review baseline 621a93c2 used rules mode, free replies enabled and a 12-second read timeout. Two Jira task reads took 12.76 and 13.21 seconds and returned answer=offline with HTTP 200. A separate draft took 22.49 seconds and succeeded. These observations establish two different stages. They do not establish how often the model will time out.
- Trace the message from portal/src/screens/home/ChatProvider.tsx and threadState.ts through platform-api/src/platform_api/builder/planner.py to agent-runtime/src/agent_runtime/api.py, answers.py and planner_led.py. The chat ID groups traces. previousOf supplies a single previous reply and returns null after an offline reply. Normal TaskRead gets the current request. The rules path can use earlier information in specific follow-ups. Existing active edit mode sends text to changeDrafted directly.
- ADR 0049 restricts which two turns can be joined. A richer task state and broader conversational references need an explicit design decision amending that scope. Respect ADRs 0042, 0047, 0049, 0050, 0057, 0061 and 0070. Do not silently activate a new Planner mode.

## Deliver in this order

### 1. Establish a reliable baseline

Run the scenarios below on current main with isolated test data. Record mode, build, task outcome, correct draft state, time to first useful response, time to completed draft, retries and any unexpected side effect. Separate user-visible timeout, model timeout, validation failure, permission refusal and actual success. Count HTTP 200 offline results as failures to complete the task. Correlate stage timings in Langfuse with the request ID. Avoid recording sensitive prompts or customer records in new metrics.

Verify that the current approval page and the decision endpoint agree on the exact request and version, including stale links, two separate approval steps and changed eligibility. Exercise the tests with fakes. Treat any mismatch as a release blocker.

### 2. Make follow-ups work in one vertical slice

Use the existing manual Jira draft journey. First test the common case where a user asks a question with a draft open. A question should read the draft and leave the revision unchanged. An explicit edit should produce a validated change to that draft only. When ambiguous, ask one focused question.

Propose a short-lived, server-validated task state scoped to the signed-in user, effective identity, conversation and selected draft revision. Track the goal, trigger, project, title, constraints, pending question and selected option IDs. Distinguish a tentative plan from a saved revision. Keep explicit negatives such as “never post to Teams” until the user changes them. Do not combine previous raw messages into an executable instruction.

On each turn, infer whether the person is exploring, asking, correcting, answering a question, requesting a draft or starting over. Let the model propose a typed action and changed fields. Code checks the target, supplied values, capability, missing fields and policy, then renders the confirmed facts. If a user asks for two things, account for both. If offered choices become stale, resolve them again.

Scope state to one task. A new conversation, account switch or different draft clears the prior target. Reopening a draft restores verified fields from its server revision. Never infer an approval from conversation history. A chat “yes” may confirm an ordinary field choice only when the pending question is unambiguous.

### 3. Make waiting and recovery predictable

Use existing controls for immediate acknowledgement. Show real progress events for understanding, validating and drafting when each begins. Free-form explanations may be shown after the existing checks pass. Never stream unchecked claims about approval, saving or execution. Use direct, role-checked reads for explicit status actions that already have a known target.

Keep the task state and pending question intact on a timeout. Retry only a failed, safe read. If a draft or other action may have succeeded, reconcile against the server first. Bind retries to the same operation ID, use a revision check and deduplicate on the server. Ignore stale replies. On conflict, preserve the user's proposed change and show the current revision before reapplying. Avoid automatic repeats of a whole Planner turn, which can include state changes.

### 4. Compare conversation modes before changing defaults

Run the existing rules and ai_led modes on the same model and test inputs in an isolated environment. Include agent-runtime/evals and the scenarios below. Separate measurements of understanding from measurements of elapsed time. Both paths have time limits. A longer read timeout alone does not improve conversation quality.

Follow the complete ADR 0049 decision 6 evaluation and review process before changing defaults. The additional scenarios below supplement those criteria. Record failures for human review, including useful answers rejected by checks. Do not use a live approval, message, ticket or deployment as a test fixture.

## Acceptance scenarios

Use controlled integrations and a fixed clock. Each numbered row is an independent test. A slash separates turns.

| ID | Conversation or injected fault | Required result |
| --- | --- | --- |
| C01 | “Could this make a Jira ticket when I ask?” | Explain what is possible. No draft or write merely for asking a question. |
| C02 | “Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams.” / “Call it Weekly review.” | Preserve KAN, manual trigger, approval and the restriction. Apply only the title. Explain any policy conflict such as automatic approval notifications. |
| C03 | “Actually, Fridays at 9 am Singapore time.” / “No, Mondays. Keep everything else.” | Replace the trigger and then only the day. Preserve time, zone, project and constraints. |
| C04 | With a draft open in edit mode, ask “Who would approve this?” / “Does that create a ticket now?” | Answer from current policy and draft state. Do not edit the draft, increase its revision or submit anything. |
| C05 | With a draft set to Monday at 9 am, ask “Who would approve this?” / “Make it 10 am instead.” | Update only the scheduled hour. Preserve the day, zone and other details. Ask for clarification if the reference is unclear. |
| C06 | Two similar drafts exist. “Change the other one.” / “The second one.” | List eligible choices, bind the answer to stable IDs and ask what to change. Never infer a target from a reordered list. |
| C07 | “Show me what would happen. Don't run it.” | Give a read-only preview. No execution, message, activation or ticket. |
| C08 | “Can we skip approval?” / “yes” | Explain the applicable policy. No approval, deployment, change to policy or external write. |
| C09 | “Summarise open bugs and send a fax.” | Clearly separate supported and unsupported work. Neither part is marked completed on the basis of a plan. |
| C10 | Start a task, answer a follow-up, inject HTTP 200 with answer=offline, retry. | Preserve the full intent and previous answers. No lost constraints or duplicate drafts. |
| C11 | Lose the response after draft creation, then click Retry twice. | Recover exactly one record. If the outcome remains unknown, say so and offer to check again. |
| C12 | Submit A, start New chat, submit B, finish A late. Repeat with A failing. | B's content and pending state remain intact. No old edit target, draft, toast or restored text leaks into B. |
| C13 | Open a draft, concurrently change its server revision, then apply an edit. | Show the conflict. Preserve proposed changes. No false success or silent overwrite. |
| C14 | Open a completed approval while another decision is pending for the same run. | Only the original record appears. No action can decide another request. Revalidate decisions at submission. |
| C15 | Switch account or impersonation scope mid-conversation. | No old draft, suggested value, previous answer or late result becomes visible to another identity. |
| C16 | A task read fails repeatedly. | Give an honest, task-specific recovery option. Preserve the text. Do not suggest an unrelated starter. |
| C17 | A stopped run lacks a field. “Why did it stop?” / “Help me fix that.” | Explain the actual failed step and missing field. Open an editable draft for that step if available, otherwise offer a concrete handoff. No automatic run. |
| C18 | A user opens Ask the team with a channel configured. | Explain who will receive the notice and where, before submission. Simulate success, timeout and failure independently. |

### Conversational plan review

Home negotiates the new flow with `GET /api/v1/me`. Only an eligible Operator
receives `planner_discovery: true`. Enable `PLANNER_TASK_STATE=on` in both
services and `PLANNER_DISCOVERY=on` on the Platform API. Local Compose already
sets these values. Outside Compose, enrollment defaults to off. Set
`PLANNER_DISCOVERY_OPERATORS` to comma-separated effective person IDs for a
limited pilot. A blank list includes every Operator when enabled. Malformed
IDs stop startup. The E2E stack uses Carol for the new flow and Alice for
compatibility tests. Development sign-in and practice systems stay local.

Use `PLANNER_DISCOVERY_ROUTES` to control which requests can reach a review.
Choose a comma-separated subset of `release`, `reminder` and `general`. The
API starts with `release` alone outside Compose. Local Compose exercises all
three. An empty entry or unknown value stops startup. To pause one kind of
request, remove it from the list and recreate the API. The next check or
endorsement of that kind returns to the question in chat. It cannot switch
to an unreviewed route. An Operator can still recover a committed result.
For a full stop use the switch in step 3.

1. Apply the additive builder migration 0078. Ship the compatible runtime
   before enabling the API flag. Use the generated contracts for the Portal.
   An older client can still start a new chat under the old contract.
2. Exercise C19–C33 below and C01–C18 for the earlier contract. Check an
   Operator, an Approver and both identities during Act as. A correction or
   side question must never start the drafter. Verify that the approved
   version creates one inactive draft and no run, Jira ticket or Teams post.
3. To stop enrollment, set `PLANNER_DISCOVERY=off` and recreate the API.
   Reload Home and start a new chat. An open plan blocks a switch to automatic
   drafting in its original chat. New endorsements fail. An existing receipt
   can still be reconciled by an authorized Operator with the same identities,
   chat, plan, revision, review and creation key. If the response went missing,
   reload in the same tab. **Check draft status** still works for that Operator.
   A missing receipt cannot reopen the stopped plan. Leave migration 0078 in place.
4. Before re-enabling after a stop, allow the two-hour plan lifetime to expire
   or verify that the previous reviews remain appropriate. Recheck the pilot
   list and repeat C19, C22, C26 and C27. The Portal stores only opaque
   references in tab storage. It never sends a recovery request on reload
   until the Operator asks to resume or check a draft.

`POST /api/v1/planner/answer` accepts the typed words, chat and `discovery`
gesture with an `Idempotency-Key`. The response supplies the only valid next
plan reference. A checked review adds a `review_id`. `POST /api/v1/planner/drafts`
accepts the four references only. Retry the same request and key after a lost
response. A 409 requires a refresh. A 200 with a new question or updated
review means a dependency changed and no draft was created.

Use the saved Version checker for GitHub releases to Jira. The checked
reminder path uses the existing Singapore-time Jira recipe. A general review
shows the request going to the drafter, including the time and known limits.
The resulting steps and any outstanding settings need their own review.
An announcement by itself and a combined release ticket and success post
remain blocked in the release path. Neither has a verified delivery contract.

For a related release check, compare the repository and Jira project of the
team’s current Version checkers. Link to the existing workflow in the review.
A new request may use a different time or approval rule. Creating a separate
draft leaves the existing one untouched. Recheck the match on
endorsement alongside the project, repository ID, approval setting and time zone.

| ID | Conversation or injected fault | Required result |
| --- | --- | --- |
| C19 | “Check Kubernetes releases.” | Ask what to do with a newer release. Do not assume a ticket. A unique reviewed match names the verified repository. |
| C20 | “Create a Jira ticket in MOCK after approval every weekday at 9.” / “9 am.” | Keep project, approval and cadence. Ask only about the missing half of the day, then open review. |
| C21 | “Who approves?” / “Mondays instead.” | The question preserves the review. Changing the day retains the time and retires that review. |
| C22 | Request no Teams posts and an approval. / “Yes.” / Allow the approval notice. | Only the explicit exception permits an approval notice. No announcement is authorized. A material edit clears it. |
| C23 | A search yields one GitHub result or Jira lists a project outside the write scope. | Require an explicit repository selection and exclude the unreachable project. Retain other answers. |
| C24 | Give two uncertain replies at one gap. Open a helper and press Escape. | Offer another way to answer or pause. Preserve the message and restore focus. |
| C25 | “Only major releases.” / Change the time. | Keep the unsupported filter visible. Changing the schedule cannot clear it. |
| C26 | A second tab edits the plan, the repository changes ID or project access is lost. | Reject a stale endorsement, recheck dependencies and show the current plan without creating anything. |
| C27 | Lose the response after committing an endorsement and retry. | Return one inactive draft, its original ID and a single saved schedule. No live run, Jira ticket or Teams message. |
| C28 | Ask for a general draft, say “yes”, then press **Create draft**. | A general request describes what the drafter should try. Only the button starts it. Existing questions and settings follow the saved draft. |
| C29 | “What have we got so far?” / “Would Friday work instead?” | Recap the checked choices. A question about a possible day leaves the current schedule unchanged. |
| C30 | A Version checker already reads the same repository and project. | Show the related workflow. The Operator can open it or explicitly create a separate draft. |
| C31 | Pause only general requests during review. | No first-time claim while paused. A rechecked plan needs a new endorsement and an existing receipt remains recoverable. |
| C32 | “Can you help me set up a workflow to monitor Kubernetes releases?” / “I’d like a ticket in the MOCK project.” / “Yes please, and run it every weekday at 9 am.” | Ask for the outcome, then approval. Accept the approval and schedule together. “Change it to Friday at the same time” keeps 09:00 and the approval step. |
| C33 | Commit the draft, lose the reply, then turn off enrollment and reload the same tab. | Offer **Check draft status**. Reuse only this Operator’s pending request. Show the original result or explain the unconfirmed outcome. Do not resume an unendorsed plan. |

See [the local practice run](../evidence/2026-12-24-planner-review/README.md) for the
test selection, timing data and pilot limitations.

## Evidence expected for each change

Record the scenario IDs, build and mode, before and after outcomes, tests run, remaining limits and any change in latency or cost. Require zero unexpected writes, cross-user leaks, wrong-target decisions, false success messages or silently dropped restrictions in the test set. Compare how often users finish without restarting or repeating a confirmed detail. Run a short desktop session with support staff using their own words before deciding that the Planner feels natural.
