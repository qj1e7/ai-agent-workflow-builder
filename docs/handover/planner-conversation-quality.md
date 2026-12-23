# How the Planner can give a useful answer sooner

23 December 2026 · Engineering and product follow-up

Keep the desktop layout and approval checks. The first trial used the existing
software to interpret a turn, answer it promptly and measure the final result.

## What we tried on 23 December

The [desktop walkthrough and paired trials](../evidence/2026-12-23-planner-followups/README.md)
cover the three changes below. Keep the current reader in production. The
experimental reader took longer on 14 of 15 model reads, missed the short
answer to a booking question and misread a manual Jira request as recurring.
It lives only in the [comparison tool](../../agent-runtime/evals/turn_replay.md).

The changes people can use rely on the task the server already holds.
Answering “Outlook” keeps the request and explains the connection limit.
“I don’t know” explains how to find the name of the booking system.
A side question leaves the draft open. **Edit request** stays beside the
latest reply. Progress shows the steps the drafter has reached. The Portal
reads the saved result after a disconnect. These paths never grant approval.

## What went wrong

In the [evaluation for #658](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51207391258),
“book me a meeting room for friday” got the expected answer type. Its three
usefulness scores were all 1 out of 5. The evaluator had shown the judge a
progress heading for a draft. It had no evidence of the drafter's final answer.

There were two separate mistakes. A person who needed a room was sent to the
workflow builder. The test also mistook progress for completion. Changing the
model alone would leave both mistakes possible.

[ADR 0085](../adr/0085-the-planner-distinguishes-a-single-action-from-a-workflow.md)
covers the first changes. Clear single reservations get a direct answer. Other
personal requests can use checked words from the existing model reading. The
Planner stops adding an unrelated list of features and no longer assumes an
unknown request belongs to Jira. When a reservation workflow leaves out the
booking system, the drafter can ask for it before searching the catalogue.
The user can edit the original words. The tests check where the request went
separately from the reply or card the person saw.

See the [desktop checks and measurements](../evidence/2026-12-23-planner-intent/README.md).

The quick answer covers a narrow family of requests. The first follow-up
focused on what happens after the Planner asks which booking system to use.
People could already restore the full task with **Edit request**, but typing
just “Outlook” lost the subject. A system name is evidence of the person's
choice. It proves neither access nor a successful reservation.

## Patterns worth borrowing

These are patterns from the vendors' documentation. We haven't benchmarked
their products against this app.

| Product | What it does | What we should borrow |
|---|---|---|
| [Microsoft Copilot Studio](https://learn.microsoft.com/en-gb/microsoft-copilot-studio/guidance/generative-mode-guidance) | Uses tool descriptions, available inputs and follow-up questions to choose the next action. | Give each capability a short description of when it applies, required facts and counterexamples. Ask only for a missing detail that can change the outcome. |
| [Zapier Copilot](https://help.zapier.com/hc/en-us/articles/15703650952077-Use-the-power-of-AI-to-generate-Classic-Zaps) | Shows the trigger and actions and offers an option to confirm suggestions while building. | Let the person see and correct the proposed trigger, source and result in the existing card. Keep approval for the actual version separate. |
| [n8n AI Workflow Builder](https://docs.n8n.io/advanced-ai/ai-workflow-builder/) | Lets people refine a proposed workflow and review credentials and parameters. | When a draft is blocked, give the exact missing app, access or parameter if the check identified one. Allow a correction without losing other choices. |
| [Rasa CALM](https://rasa.com/docs/learn/concepts/calm/) | A language model proposes commands and a dialogue manager decides how to handle them. | Separate interpretation from changes. A proposed correction needs evidence from the current turn and a valid target in this chat. Code owns permissions, revisions and approval. |

## The three changes and their acceptance criteria

### 1. Teach the existing reader to recognise more kinds of turns

Start with the [task reading](../../agent-runtime/src/agent_runtime/reading.py),
[conversation](../../agent-runtime/src/agent_runtime/conversation.py) and
[task state](../../agent-runtime/src/agent_runtime/task_state.py). Keep one
authoritative record per chat, as [ADR 0083](../adr/0083-the-planner-keeps-each-chats-task-on-the-server-and-code-checks-every-change-to-it.md)
requires. Use the model call already made for uncertain requests. Have it
propose a small set of interpretations such as a question, a one-time action,
a recurring task, an edit, a correction or a cancellation. Require the words
that support the interpretation and which part of the current task would change.

Run that proposal alongside the existing decision first. It should have no
effect on the answer until the team has reviewed disagreements. Keep the quick
rules narrow. Repeatedly adding a new pattern for each test phrase will make
other requests harder to interpret. Never infer approval, invent a time or
apply an edit to another version. An ambiguous edit stays a question.

| User turn | Expected behaviour |
|---|---|
| “Could you get me a room for Friday?” | Explain the limit and give the next step immediately. Don't ask for a time the app cannot use. |
| “Actually Monday” | Replace Friday and keep it a single request. |
| “Make it every Monday” | Keep the subject and any stated time or capacity. An Operator may start a draft. |
| “Can it do that every week?” | Explain whether that is possible. A question alone cannot start an edit. |
| “Outlook” after “Which booking system?” | Use the answer only for that question in this chat. Check support and access before offering the next step. |
| “Outlook” in another chat | Ask what the person wants to do. No room or schedule carries over. |
| “Who approves it?” followed by “Move it to Tuesday” | Answer the question, keep the current plan and show just the schedule change. |
| “No, only this time” | Clarify whether to abandon the recurring plan if one already exists. Keep the saved version intact. |

These are acceptance examples for further work. Some are already covered.
Add unfamiliar wording and neighbouring requests with opposite meanings before
turning on any broader interpretation.

For the first trial, keep one unanswered question with the task it belongs to.
Record which detail is missing and which draft revision asked for it. Test
an answer, an unrelated question, a cancellation and a change made by someone
else. A newer revision must invalidate the old edit target. If two tasks could
fit, ask which one. Keep **Edit request** available for larger corrections.

### 2. Shorten waits and tell people what has actually happened

[OpenAI's latency guide](https://developers.openai.com/api/docs/guides/latency-optimization/)
recommends measuring when a person sees useful output and reducing unnecessary
calls. Start from the existing [turn clock](../../agent-runtime/src/agent_runtime/turn_time.py)
and the [Planner entry point](../../platform-api/src/platform_api/builder/planner.py).
Measure first useful answer and time to final draft separately. Split both by
route and model, and include timeouts, retries and failures in the totals.

* Answer deterministic questions from verified facts immediately. If a new
  model is considered, compare it on the same conversations first.
* For a long task, use [LangGraph updates and custom events](https://docs.langchain.com/oss/python/langgraph/streaming)
  to send only stages the server actually reached, such as checking a connection
  or validating a draft. Connect those events to the existing card and preserve
  the current status lookup after a disconnect. The runtime streams to the
  API, which saves each change and notifies the Portal.
* Keep generated claims private until the checks finish. A read retry should
  only fetch the same draft. A repeat submission needs the same request identity.

For each trial, aim for a usable direct answer in under a second at the
95th percentile on a warm local desktop. Measure at least 30 turns per route.
For model-assisted turns, establish a baseline on the configured model before
setting a target. Time to a spinner is not a useful answer.

Start with the slowest step in each trace. For example, the desktop trials
found two different waits. A completed booking question waited for the next
status read. A local worker now wakes waiting readers after it saves a
change. A periodic check covers other workers. An unfamiliar request once
timed out while the model was still reading it. For that second case, compare
the current reader with a smaller model on the same redacted conversations.
Measure whether it preserves dates, negations, questions and corrections.
Only switch if it handles those cases reliably and reduces the time people
actually wait, including retries.

### 3. Make each real failure a repeatable test

The [runtime dependencies](../../agent-runtime/pyproject.toml) already include
LangChain, LangGraph and Langfuse. Start with the existing evaluation runner
and [self-hosted Langfuse experiments](https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk).
Keep the review and consent rules in [ADR 0050](../adr/0050-trace-the-planner-in-self-hosted-langfuse-and-people-decide-what-it-learns.md).
Use synthetic or human-reviewed, redacted cases. A local dataset can still
produce traces. Keep the destination inside the approved environment.

1. Save a minimal example for each failure, one paraphrase, a correction and a
   similar request where the opposite route is right. Keep a separate set that
   was never used for prompt changes.
2. Compare the current and proposed versions on the same cases. Record model,
   route, latency, call count, any fallback, the final answer and whether the
   person could finish. Include a slow model, unavailable model and a lost
   status response.
3. Fail the change on an incorrect handoff for a required case, an unsupported
   claim of success, a lost restriction or a change to approval behaviour.
   Count pending, timed-out and failed drafts separately. Judge usefulness
   only on what the person actually saw at the end. Inspect disagreements
   with a human before adopting a new prompt or model.
4. Use full application tests for the final draft, retry and edit. A runtime
   evaluation can prove a handoff but cannot prove what the drafter returned.

## Software decision

Use LangGraph for stage updates and Langfuse for paired evaluation first.
[Promptfoo](https://www.promptfoo.dev/docs/configuration/expected-outputs/)
is worth a small trial if comparing providers becomes cumbersome. It supports
custom checks and structured assertions. Reuse the existing cases and keep
one release gate. Consider a separate dialogue engine such as Rasa only if
maintaining many independent conversation flows becomes more expensive than
a migration. A second state store today would make stale edits and approvals
harder to reason about.

No new service, vendor account or model change is part of this fix.
