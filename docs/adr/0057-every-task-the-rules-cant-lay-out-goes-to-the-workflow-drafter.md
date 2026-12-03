---
status: accepted
---

# Every task the rules can't lay out goes to the workflow drafter

> Amended by ADR 0061 (3 Dec 2026): item 5 no longer keeps the flags or the set-up approval. Drafts with n8n's own write blocks run once deployed to live.

On 2 Dec 2026 the team lead decided that the app should build a workflow for anything a person asks, not only for what the capability registry's word lists name. This ADR removes the word-list gate in front of the workflow drafter. It amends ADR 0053, item 5, and the rule that #358 built on it. It keeps ADR 0051's drafter, checks and set-up approval as they are.

## Context

**What the gate does today.** ADR 0053, item 5, says the Planner picks how to build a workflow: our blocks when they cover the task, and any n8n block when they don't. #358 made that a rule in `to_the_drafter` (`builder/planner.py`). The Planner hands the words to the drafter only when its answer is a can't, every part of it is one the capability registry names (`instead` is set), and no part is refused. Anything else keeps the can't, with a quiet "Build it with any n8n block" link, or with no link when the answer is a free reply (ADR 0047) or a refusal.

**What the spike found.** `docs/evidence/2026-12-02-drafter-anything-spike/` ran 10 varied requests, none a version check, such as Hacker News to Slack, a GitHub issue to a Jira ticket, rates into a Google Sheet, and "Clean up old tickets".

- Home answered all 10 with a can't. None reached the drafter on its own. Three couldn't reach it at all: two were free replies, and the bulk delete was refused outright. One misread a Confluence read as "I can't update Confluence yet".
- Called directly, the drafter (Claude Sonnet 5.5) gave the same outcome for every request in two runs: 6 right, 2 correctly not drafted (too vague, and a delete our blocks can't make), and 2 that need an edit. No draft was unsafe. No time, channel, project or address was guessed. Every first plan passed the catalogue check.

So the word lists stop requests the drafter handles well, and the safety of a draft never came from the gate. It comes from the drafter's rules, the catalogue check, the safety checker and the Approver's set-up approval, which all stay.

## Decision

1. **A task goes to the drafter when the rules can't lay it out.** When an Operator's words ask for something to be done, and the Planner's rules can't lay out the whole of it with our blocks, the platform sends the words, unchanged, to the drafter. This holds whether the Planner's answer would have been a can't card, a part card or a free reply's can't. Whether the registry names each part no longer matters.
2. **What still stops before the drafter.** The Planner keeps every answer that isn't a task: help, what it can do, questions about the person's own workflows, runs and approvals, small talk and off-topic words. It keeps its refusals: words that try to skip a yes, abuse, nonsense, and a pasted key (ADR 0051 refuses that before any model reads it). An Approver's words never start a draft, because only Operators set workflows up (ADR 0030).
3. **The drafter decides what it can't draft.** Vague words and a change no block can make end in Not drafted, as they did in the spike. Instead of only "I couldn't draft that", the card says what the drafter needs to know and offers Ask the team (ADR 0038). The wording needs the team lead's OK.
4. **Our blocks still come first.** A task the rules lay out gets their set-up card, as today. It is instant, tested and needs no set-up approval. The quiet "Build it with any n8n block" link stays on that card.
5. **Nothing else changes.** The drafter's catalogue check, the safety checker and its flags, the Approver's set-up approval with its digest, the test run and Simulation mode (ADR 0054) stay as they are.

## Considered options

- **Widen the word lists, one ability at a time.** Rejected. Each new kind of task needs new word lists written and reviewed by hand, so they can never reach "anything".
- **Keep the gate and make the quiet link louder.** Rejected. People still see a can't first, which breaks principle 1 (start from intent) for a task the platform can draft.
- **Send every message to the drafter.** Rejected. Help, questions and small talk need the Planner's answers, and a draft costs much more than a Planner message.

## Consequences

- **More drafts start.** ADR 0051 guessed one draft at about 26 cents on Sonnet 5.5. The spike's runner estimated far less, but the gateway returned no token counts, so the guess stands until the drafter eval measures it. If spending climbs, a cap comes in its own ADR.
- **Most drafts that use n8n's own blocks can't run yet.** In the spike, 6 of 8 drafts held a block the safety checker's class file doesn't class, so the report says "can't run on this platform yet". The report is honest about it, as principle 5 asks. ADR 0059 classes the common read-only blocks. Blocks that change data wait for ADR 0051's step 10, where Approvers accept flags.
- **Evals and their gate change.** Many `anything` cases in the `cant_do` category expect a can't. They now expect a drafted workflow's card, and `planner-gate.yml`'s agreed cases change with them. The spike's ten requests join the drafter's golden set.
- **The registry still speaks for the rules.** The capability registry keeps saying what our blocks do, for "what can you do" and for the rules' own set-up cards. It no longer decides what a person may ask for.
