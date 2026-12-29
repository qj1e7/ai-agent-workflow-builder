---
status: proposed
---

# The Planner asks for endorsement before it creates a draft

## Context

An Operator can ask to check Kubernetes releases without saying what should
happen when one appears. Today the setup path assumes a ticket, and the
fallback in ADR 0057 may start a draft during a reply. A correction can arrive
after that allocation. ADR 0083 already keeps the active task for one chat.

## Decision

For a conversation using the new flow, keep a tentative plan separate from a
draft. Accept several facts in a turn. Resolve references against the available
systems and ask about one remaining decision. Offer precise tools alongside
the message box. Preserve unsupported clauses and negative instructions. A
question about the plan does not endorse or replace it.

Show the Operator a review of the current plan before either creation path.
The review names the intended work, timing, effects, destinations and relevant
limits. The server checks the scope, revision and current facts again when the
Operator presses **Create draft**. A material edit retires the old review.
A lost response can be retried for the same review without a second draft.
Only the narrow exception the Operator selected may relax a no-post
restriction for an approval notice.

The general drafter can still need settings or further changes after
endorsement. Show these limits before drafting. Never call a proposed effect
a verified result. The Operator reviews the resulting steps separately.

This changes when ADR 0057 starts the drafter in the new conversation. It
leaves the independent Builder APIs, existing drafts, one-time action checks,
the safety checker, run approvals and Deploy to live unchanged. A review
cannot authorize a write or make a version live.

## Consequences

The Portal and API must agree on the flow. The server owns the plan and the
creation receipt, scoped to the signed-in person, acting identity and chat.
An unavailable or stale dependency leaves a recoverable question. If a client
cannot continue an active plan it must start over explicitly. The previous
client contract remains available during rollout. Existing drafts still use
their own revision checks and follow-up recovery.
