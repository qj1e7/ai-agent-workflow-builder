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

## Follow-up on 23 December 2026

The server can keep one unanswered booking question on the existing chat
task. It takes the missing field from the drafter's checked result. A failure
message that mentions a booking system gives no authority to accept an answer.
The task must still refer to the revision this chat started, for the same
person and acting identity. A client can name the revision it saw to reject a
late answer. The server checks again under the draft lock before saving.
An answer updates only the chat. A reused or reopened draft can still be
edited through **Edit request**.

A system name does not establish a working connection. Use the existing
capability catalogue for known setup limits. Say when access cannot be
verified. Preserve the request through a clarification, a side question or a
provider correction. A cancellation closes the question and leaves the
saved draft intact. These rules depend on the server task state in
[ADR 0083](0083-the-planner-keeps-each-chats-task-on-the-server-and-code-checks-every-change-to-it.md).

While the drafter works, the private response can carry checked stage names
and one final result. Readers that request JSON still get a single response.
The Platform API stores the latest stage and sequence on the revision. A
signed-in browser can observe progress for that revision. It reads the
ordinary draft view when the stream ends. Polling that view also recovers a
missed notification or a disconnect. Only the final view controls what the
person can do. A status read cannot repeat the task or change its approval.

If the first response is lost, repeating the same turn can find its draft.
Only the chat still on that original start can also recover the prompt to
answer in place. The server checks who is acting and which revision is
current. This read never renews the chat or reopens a cancelled question.

Apply builder migration 0077 before starting the updated Platform API. An
older runtime can return JSON without progress. Update the Portal after the
API. No permission, approval policy, model setting or connection changes.
The [evaluation and desktop checks](../evidence/2026-12-23-planner-followups/README.md)
explain why the experimental interpretation stays outside the live path.
