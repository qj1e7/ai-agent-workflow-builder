---
status: proposed
---

# The Planner distinguishes a single action from a workflow

This refines what counts as a task in ADR 0057 and how we check an answer in
ADR 0047. It keeps the approval and deployment rules in ADRs 0061, 0070 and 0084.

## Context

“Book me a meeting room for Friday” asks for a reservation. “Book a room every
Friday” can describe a workflow. Both use an action verb and a day. In the
[Planner evaluation for #658](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51207391258)
the first request passed the answer type check, yet all three usefulness scores
were 1 out of 5. The judge saw only the title of a draft in progress.

## Decision

1. Both Planner modes use the same intent check. Answer a clear one-time
   reservation or capability question in chat. Give one practical next step
   without collecting details the Planner cannot use. Keep this answer available
   when the model is slow. A recognised action by itself gives no permission to
   execute it.
2. Respect explicit requests to build a workflow, including one run by hand.
   When an Operator turns a single reservation into a recurring one, recover
   the subject and unchanged details only from that chat's checked request.
   A bare weekday stays a single date. Never derive a task from model prose.
   A new chat, a different task, an existing plan or a selected draft must not
   silently acquire a booking. Mixed or unclear requests keep the usual
   Planner checks. A question about repeating the task leaves its original
   details available. The drafter still decides whether a workflow can be built.
3. Preserve an honest, short fallback if generation or verification fails.
   Keep specific alternatives when available. A missing capability alone is
   insufficient evidence for naming Jira. A feature request is separate from
   an attempt to perform the task.
4. Check the route separately from usefulness. A draft in progress has no
   final answer yet. A handoff on a case that requires an immediate answer is
   a failure. Exercise completion, refusal and recovery in the application,
   where the actual drafter status is available.
5. A clear request for a booking workflow still reaches the drafter. When
   the entire new request describes a room or desk and its schedule but
   leaves out the booking system, ask for that one detail before a model
   call. Report `needs_input` on the existing `not_drafted` result. Preserve
   the original words for editing. A named provider, an additional step,
   a repair or an edit takes the normal drafter path. Check for keys and
   respect the time limit before returning a question.

## Consequences

The existing Planner reply, task state and draft contracts carry this decision.
There is no new data store, provider, credential or approval exemption. A model
can still misread an unfamiliar request. Keep testing paraphrases, follow-ups
and similar requests with different intended outcomes. Record a failed turn
as a regression case before changing the instructions or the routing rules.

The internal agent API and its reader in the Platform API both recognise the
new reason. Update the reader first if updating the two services separately.
The Portal uses the existing outcome, explanation and editable request.
