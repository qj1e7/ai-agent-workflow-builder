# Where a real model puts the Ask an Approver step, 16 Dec 2026

ADR 0070, section 5, has the workflow drafter offer an Ask an Approver step before a change by one of n8n's own blocks, at the team's usual number of records. This checks that it does, with the real model (Claude Sonnet 5.5).

**Result.** In 30 drafts of 5 requests, every step stood where the platform can count the records, and no step was drafted when the person asked for none.

## How it was run

- The requests are in `agent-runtime/evals/cases/workflow_draft_asks.json`. Run them with the planner-gate or evals workflow and `workflow_draft_asks` under jobs.
- Each draft was then read by the platform's own rules (`builder/step_numbers.py`), with the usual number at 20.
- Six rounds: three on the drafter as it was, and three after the change below. They cost about $1.13 in all.

## What the platform made of the drafts

The same in all six rounds:

| Request | Step before the change | What the card shows |
|---|---|---|
| Add a comment to each old bug | yes | Only above 20 records, as a guess |
| Comment with words worked out from each ticket | yes | Only above 20 records, as a guess |
| Set the priority to Low, "only above 50 tickets" | yes | A question, with 50 offered first |
| Post each release in Slack after approval | yes | Only above 20 records, as a guess |
| Add a comment, "No approval needed on each run" | no step | nothing to set |

## What changed because of it

In 1 of the first 15 drafts the step was named "Ask above 50 tickets". The person may pick another number, and the name would then be wrong on every page. The drafter is now told to name the step Ask an Approver. None of the next 15 drafts had a number in the name. One case in 15 is rare, so 15 clean drafts make the fix likely, not certain. The scorer fails a draft that does it again.

## Runs

Before the change: 49756578724, 49757144710, 49757510619. After it: 49758190097, 49758555454, 49758975235.

## Limits

- Five requests, all on Jira or Slack. Other systems weren't tried.
- For "no update for 30 days", the card also offers "Only above 30 records", since it reads every number in the words. Nothing is set until a person picks.
