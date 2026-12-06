# Plan: let the chatbot build more workflows

Status: draft for human review, 25 Nov 2026. Nothing here is decided.
It answers the sponsor-side complaint: the chatbot only ever produces a few kinds of workflow.

## Why

The code audit at `dde65ee` showed the limit is not the model's knowledge. The drafter can
already propose any n8n block (ADR 0051), it can look up real node settings from the pinned
catalogue, and it already fixes its own plan up to three times when the catalogue check sends
it back. The real limits are:

1. A draft with any flag can never go live. Sending and yes are both refused for flagged
   revisions ("comes in a later step"). That is ADR 0051 build step 10, not built. Only a
   flag-free draft can run, so in practice only narrow workflows get through.
2. The safety checker's findings never reach a model. The drafter self-corrects against the
   catalogue only. Everything the checker adds (missing yes, missing starter, held block) is a
   gate a person reads, so a legal-but-flagged draft is handed over uncorrected.
3. There is no template library. `builder/templates.py` has two entries and both are
   `offered=False`. The Planner has four hard-coded layouts, and the drafter reads none of it.
4. The drafter's eval set has 14 cases. ADR 0051 section 9 asks for at least 40, and there is
   no drafter gate in CI.

## Guardrails for the whole plan

- No write action runs without approval. No Approver approves their own work. Approval tokens
  keep keying off our request id. Phase A changes none of this.
- Phase B touches the approval gate, so it needs a full ADR review and a human decides when it
  ships. The checker gets stronger before the override gets weaker, never after.
- The builder is frozen for Phase 1. Phase A steps 1 and 2 need a freeze exception from the
  team; step 3 does not touch the product.
- Nothing is enabled by a flag that is off by accident. Each step names what turns it on.

## Phase A: better drafts, no gate change (needs the freeze exception)

### A1. Let the model see the checker's words

Today: `fixing/ports.py` `Checker.passes` answers only true or false, and layout findings stop
at the person's screen.

- A1a (`runtime`): the fix coordinator's checker tool returns the findings list (rule, block,
  plain words, Clears kind) instead of a boolean. The `draft_fix` ask carries them.
- A1b (`builder` + `runtime`): after `lay_out_drafted` grades a fresh revision, findings that a
  model could fix go back to the drafter session once, inside the existing send-back budget,
  before a person is shown the draft. One extra round, then it is presented as today.
- Verification: new drafter tests with planted findings; `test_drafted_workflows` proves the
  human still sees the final state; e2e `test_drafted_workflow` gains one flagged-then-fixed
  story. No grade outcome changes, so the safety table is untouched.

### A2. A small vetted template set for the drafter

- (`builder` + `runtime`): make `templates.py` data again, add 6 to 10 plain skeletons we would
  ship anyway (software watch, notice-only reminder, ticket-and-page reads, access-review
  start). The drafter's briefing carries the one skeleton closest to the person's words, as a
  starting shape, not a cage. Every skeleton must itself pass the checker.
- Verification: each skeleton graded `safe` in a test; eval cases prove the skeleton is used
  and changed when the words ask something else.

### A3. Grow the proof before growing the freedom

- (`runtime` + `ci`): raise `evals/cases/workflow_draft.json` from 14 to at least 40 cases,
  including the shapes users ask for that fail today. Add a drafter gate beside the planner
  gate in CI. Cases that wait on step 10 are marked `waiting` as now, so the gate is honest.
- Verification: CI runs the eval; the PR shows the score before and after A1 and A2.

### A4. Enrich the catalogue from n8n-mcp's data (built, awaiting review)

Built on a local branch state on 25 Nov 2026, pending CI and a human read:
`platform_api.n8n_enrich` + `scripts/n8n-enrich.sh` write `contracts/n8n/examples.json`
(35 types) from the n8n-mcp package pinned in `infra/third-party.json`; the drafter's
`describe_block` shows up to two real configurations and a short docs excerpt per block.
Rules held: our pin is the gate (a type or top-level parameter the pinned image doesn't name
is never written, community types can't appear), credentials and key-named parameters are
dropped at generation, the source and MIT license are stamped in the file, and a missing file
costs the drafter only the examples. Recorded as [ADR 0057](adr/0057-real-node-configurations-from-n8n-mcp-join-the-catalogue-as-a-second-file.md)
(proposed).

## Phase B: the flagged-workflow approval (ADR review first, human decides)

Build order matters: stronger checker, then the door.

1. (`builder`): checker rules ADR 0051 section 3 promised but never got: `onError`,
   `continueOnFail`, `alwaysOutputData`, `executeOnce` flags; every parameter of a notice
   spelled out; what an expression reads (`$env`, `$vars`, `$execution`, another workflow); a
   real access-changing signal beyond our own cards' `approvers_min`.
2. (`builder` + `orchestration` + `monitoring`): step 10 proper. `unaccepted()` and
   `accepted_for()` in the six places that call plain `unchecked()` today; a per-flag accepted
   record with rule, block, parameters digest, reason and who; tick-per-flag with a reason in
   the set-up approval page; two Approvers in a row for access-changing; `setup_approved` and
   `setup_declined` activity events.
3. (`builder` + node pack): the Record the run block, so the platform can trace a workflow it
   did not write.
4. (`monitoring`): drafter traces and the review queue (step 9), so we can see bad drafts
   before the door is open wide.
5. Only then `Team.override_built = true`. That one line is a human decision with an ADR.

## What this plan does not do

- No MCP or outside tools for the Planner. ADR 0023 stands.
- No write keys (step 13) and no Azure simulation link. Separate decisions.
- No touching the safety list in `AGENTS.md`. The lines ADR 0051 says to change get changed
  only when each part is true.

## Decision needed from a human

1. Freeze exception for A1 and A2, or wait for Phase 2.
2. A3 is low risk. Approve to start now?
3. Who reviews the step 10 ADR, and is it ours to build or upstream's queued work.
4. Whether A4 is worth taking at all, or the pinned-image catalogue stays our only source.
