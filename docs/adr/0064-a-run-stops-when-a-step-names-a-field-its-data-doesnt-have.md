---
status: accepted
---

# A run stops when a step names a field its data doesn't have

**Accepted on 12 Dec 2026 by the team lead.** Amended on 16 Dec 2026: Fix it for me is offered for this stop (point 6).

On 11 Dec 2026 the team lead asked for runs to stop when a field is missing. This ADR records when that happens, and what is left alone.

## Context

We broke 10 workflows on purpose and ran them on real n8n. Three went wrong with no error:

- A source renamed a field that a condition read. The run ended as "There was nothing to change."
- A source renamed a field that a ticket's title used. An Approver was asked to approve the ticket "New release undefined".
- A person misspelt a field in an edit. Its practice cases and its test run passed, and it went live.

n8n reads a field that an item doesn't have as `undefined` and goes on. No step fails, so nothing we show for a stopped run can help: no reason, no advice, and no Fix it for me.

Our own blocks can't catch this alone. They see the finished words, not the field, and n8n's own blocks, such as If, never call us.

## Decision

1. **The platform checks n8n's record of the run.** `orchestration/missing_fields.py` finds each setting of a step that ran which names a field, and looks for that field in the items the step read. The field is missing when there are items and none of them has it.
2. **It checks before our steps act, and when the run ends.** An Agent, Propose a change, Ask an Approver or Tell step stops the run before it does its part. A run that n8n finished fails instead of reading as succeeded. Deploy to live's test run is a run like any other, so a misspelt field stops the version before it is live.
3. **The stop says what and where.** "In “Propose a ticket”, the field “tag_name” is missing from what “Get releases” passed on." The field's name comes from the step's setting, never from the data. If one of n8n's own blocks that could change something ran first, the stop says so. A retry holds the same data, so the run can't be retried, and the next step is Change it.
4. **A step may say it can do without a field.** One that gives a fallback, such as `$json.name ?? 'no name'`, or asks whether the field exists, is left alone. The drafter is told so, and told which fields our Read and Agent blocks put out. "Is empty" asks about the value, so it needs the field: one of the three silent runs had such a condition.
5. **It never stops a run on a guess.** These are left alone:
   - A field that is there and empty.
   - A field that at least one item has, since a list often mixes items.
   - An empty item, which is how n8n passes on "found nothing". A step that sends words out is the exception: it may not send "undefined".
   - Anything read from a block that a test run skips, or from a block after it, since that output is made up. n8n lists the pins a run used in the record's `resultData`, also while it runs.
   - A field named `error`, which n8n adds only when a step failed and the run went on.
   - Code blocks, and any expression the check can't read.
6. **Fix it for me is offered for this stop** (added 16 Dec 2026, #516). ADR 0072 made practice replay what the stopped run read, so practice can show a missing field:
   - **Practice keeps the name of every field the read had, never its value.** A field the allow list doesn't name gets a stand-in of its type: a fixed text or time, 0, false, an empty list, or nothing for an object.
   - **Practice then stops a step that names any other field**, in the words a real run stops with. It does so only for what came from a read that names all its fields, straight or through n8n's own blocks, such as an IF or a Set. Made-up data and practice's answer for an Agent leave out fields the real ones have, so they stop nothing.
   - **The Fix drafter is told the names of the fields the read has now**, so it can pick one. It never sees a value. Whether the new field holds the same thing as the old one is for the Approver to judge, as with any fix.
   - It needs `FIX_REAL_READS` on. Where that is off, as in DevNet until NCS agrees, no fix is offered for this stop, as before.

## Considered options

- **Check in our own blocks.** Rejected: they can't see a condition that took the wrong branch, which ends the run before any of our blocks run.
- **Look for the word "undefined" in a ticket.** Rejected: it misses conditions, and a ticket may use the word.
- **Compare each run's fields with the last good run's.** Rejected for now: it needs a store of what each source sends, and a list whose items differ from day to day would look changed.
- **Add a checking step to each workflow.** Rejected: it changes every version and its approval, and people could remove it.

## Consequences

- The first end-to-end run with this change stopped our own example. The release check in the mock model, the stories and the drafter's evals read `tag`, which our Read block never puts out, so it had been proposing "New release undefined" and passing. They now read `id`.
- A workflow that reads a field which is only sometimes there, with no fallback, now stops on a day when no item has it. The stop names the field, and the cure is a fallback. A workflow deployed before this change can meet this too.
- Practice checks only in a fix's practice runs (point 6). A new draft's practice still plays made-up data, which leaves out most fields, so a correct field could look missing. Practice on real reads (ADR 0062) would lift this.
- After an Approver's yes, one of n8n's own blocks that writes runs without calling us. A field missing there is found only at our next step or when the run ends, and the stop says that the block ran.
- A setting that n8n hides and doesn't use is still checked. n8n's editor removes such settings, so only a draft could keep one, and its test run would stop before it goes live.
- Field names now leave the platform's n8n for the practice n8n and the AI model. They come from the system's own schema, such as `tag_name` or Jira's `customfield_10010`, or are a label its admin gave a field. A name that isn't plain letters, digits and underscores, or that looks like a key, is left out, and then practice stops no step in that case for a missing field.
- A fix for a step after an HTTP Request, GitLab or any other block without an allow list is offered, but practice can't replay the stop, so it is handed back.
- Tell reads n8n's record once more per run. The other steps already read it.
