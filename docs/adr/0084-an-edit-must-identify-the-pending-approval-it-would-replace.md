---
status: proposed
---

# An edit must identify the pending approval it would replace

## Context

An Operator can open **Ask for a change** on a draft. A teammate can then send the same revision for approval. Checking the revision alone cannot detect that change of state. In the desktop reproduction, “Will I need an approver for this?” entered the edit path. It created revision 3 and withdrew the request for revision 2.

ADR 0051 says that a new revision replaces a pending request. ADR 0083 keeps questions read-only. An Operator must be able to ask a question without creating a revision, even when the editor is open.

## Decision

The Portal sends draft questions to the read-only Planner path with the draft ID. A question in the change endpoint must also leave the revision, notifications and pending approval untouched.

For an intentional edit, check the revision and current approval under the draft lock. A client that reviewed a waiting request can explicitly name it in `replace_approval_id`. A missing or stale acknowledgement stops the edit with HTTP 409. An edit of an ordinary draft needs no acknowledgement. The Portal keeps the proposed words and asks the Operator to review a changed state. It never copies a newly arrived approval ID onto an earlier edit.

An exact retry of an applied edit must recover the result without withdrawing a later request. The narrower time correction from chat cannot replace any request.

## Consequences

Approval eligibility, risk, the decision endpoint and the checks before going live stay as defined in ADRs 0061 and 0070. Naming a request gives no right to decide it. A client that used to replace a pending request implicitly needs to review the request before retrying. A fresh waiting view continues to hide the edit action.

Changing only the Portal wording would leave other clients and older tabs able to withdraw a request. Refusing all edits of a waiting revision would also remove deliberate replacement under ADR 0051.
