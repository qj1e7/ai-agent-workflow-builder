---
status: proposed
---

# Live checks ask the real systems, each day and before each run, whether a live workflow's writes still fit

On 13 Dec 2026 the team lead found a gap while reading ADR 0066. Once a workflow is live, nothing checks it again. Say a Jira project starts to need a Component on new tickets. Nobody knows until the next real run reaches its write. Jira then answers 400, the run stops and can't be retried (ADR 0035), and any write before it in that run is already done. A weekly workflow can sit broken for a week.

The checks we have can't see it:

- Practice copies are mocks. The practice Jira asks every project for the same fields, so it can't show a new required field.
- The deploy's test run writes nothing, so Jira never judges its ticket.
- Checks before deploy read only the places a version reads and posts to. They skip write places on purpose.
- Connection checks ask whether a key still works, not what a project needs.

The team lead chose on 13 Dec 2026 to check a live workflow's writes against the real systems twice: each day, so the team hears before the run day, and at the start of each run, so a run never stops halfway. They also chose that a system that doesn't answer stops the run, which Jira and Confluence are checked first, and that the Needs you row says who can fix the problem.

## Decision

1. **A live check asks the real system whether each write still fits.** It is a line for each write in the version in use, made the way checks before deploy make theirs. It only reads, calls no AI model and writes nothing. It asks as the account that will make the write: the writer account for our Make the approved changes block, and the team's key on Settings, Systems for n8n's own blocks.

2. **What "fits" means.**
   - **Jira, a new ticket.** The project and issue type exist, and the account may create tickets there. Every field Jira marks required and gives no default is one the write sends. Every field the write sends is on the project's create screen. Our block sends the project, summary and issue type, and the description and labels when it has them, so these are the fields it is checked with. Jira Cloud answers through REST v3's create metadata per issue type, and Jira Data Center through REST v2's, which needs Jira 8.4 or later.
   - **Confluence.** A page a block updates still exists, and the account may update it. A space a block adds pages to still exists, and the account may add pages there.
   - **A value set while the run runs.** An n8n expression, such as a project picked from the run's data, can't be checked before the run. That part of the line says Not checked. If the project or the issue type is such a value, the whole line says Not checked.
   - **Every other system.** A write to any other system, such as ServiceNow or Zendesk, says Not checked. Nothing claims a check that didn't happen.

3. **The daily check.** Each live workflow is checked once a day by a loop in platform-api, as connection checks are. Its result is kept per workflow and changes only when two readings agree, so a blip raises nothing. A system that doesn't answer raises no row here, because connection checks already show an outage. A write that no longer fits puts one row on Needs you for that workflow, from the same source as every other row (ADR 0065's moved repository is the model). The row clears when a reading fits again.

4. **The check at the start of each run.** Before any block runs, the platform runs the live check:
   - for a scheduled run, at Record the run, where a held schedule already ends a run;
   - for Run now, before the start is posted to n8n;
   - for a run waiting at Ask an Approver, again before the platform wakes it, since a system can change while an Approver decides.

   A reading taken in the last 10 minutes for the same system, account, project and issue type answers it, so ten workflows that start at 8:00 ask Jira once. If a write doesn't fit, the run stops before anything runs. Its line says what changed, such as "Stopped before anything ran. Jira project SUP now needs Component on new tickets." Nothing was read or written, so it is safe to run again once the cause is fixed, and that run is checked again.

5. **A system that doesn't answer stops the run.** At the start of a run, the platform asks for up to 3 seconds, waits a short delay, and asks once more. If the system still doesn't answer, the run stops before anything runs, with "Jira didn't answer, so nothing ran." No run ever stops halfway for a reason the platform could have seen first. The cost is that a Jira outage stops every live run that writes to Jira until it is back.

6. **The Needs you row says who can fix it.**
   - **Our block.** Its fields are set in code, so no change to the workflow can fix it. The row says what changed and that a Jira admin can give the field a default or take it off the create screen. A field map in our connector, so a workflow can fill a new field, needs its own ADR.
   - **n8n's own blocks.** Change opens the Planner with the problem filled in, and the fix goes live through Deploy to live as every change does.
   - **Fix it for me** (ADR 0055) isn't offered for these stops. It needs a block that failed, and the run stopped before any block ran. Change is the way.

7. **What doesn't change.** The approval switch, Deploy to live, the safety checker, the write gateway's checks at the moment of writing, and the drift check stay as they are. The write's own 400 stop (ADR 0035) stays as the last guard. Keys stay where they are. platform-api already holds every key it asks with.

## Considered options

- **Check only at the write, as today.** Rejected. The run stops halfway and the team hears on the run day.
- **The daily check only.** Rejected. A change between the check and the run still stops a run halfway.
- **The run-start check only.** Rejected. The team hears only on the run day.
- **Let the run go on when the system doesn't answer,** with "Not checked at start" on its page and the write's own stop as the guard. Rejected by the team lead on 13 Dec 2026. A run that stops halfway is worse than a run that doesn't start.
- **Let Fix it for me start from a check result.** Rejected for now. It changes ADR 0055, and for our block no change to the workflow can fix a new required field.
- **Check every system n8n can write to.** Later. Jira and Confluence come first, and every other write says Not checked.

## Consequences

- Order: draw the Needs you row and the stopped-before-anything-ran line in the chat-first sketch, after ADR 0066's redraw. Then build test first: the practice Jira, the check, the daily loop, the run-start check and the Portal. The run-start check adds a new place where a run is refused, so it gets a safety review before it merges.
- The practice Jira gains create metadata per project and issue type, and a way for a test to make a field required. Practice copies can then show this case too.
- NCS has to tell us the sponsor's Jira version. Below 8.4, Jira Data Center has no create metadata per issue type, and every Jira line says Not checked. The writer account needs permission to browse and create in each project it writes to.
- Each check is a few reads. With the 10-minute reuse, a team with 20 live workflows that each run once a day asks Jira about 40 times a day. That is an estimate, well under Jira's published limits.
- The daily check finds a problem at most a day after it starts. A change made after the day's check and before a run is caught by the run-start check.

## Tests

1. A project whose issue type gains a required field with no default: after two daily readings, one Needs you row names the field. The next scheduled run stops at Record the run, and nothing is read or written.
2. The same field with a default: the line fits, and nothing changes.
3. The practice Jira answers 503 at a run's start: the run stops with "Jira didn't answer, so nothing ran.", and the daily check raises no row from it.
4. An n8n Jira block whose project is an expression: its line says Not checked, and the run goes on.
5. Ten workflows that start in the same minute and write to one project: Jira is asked once.
6. A run waiting at Ask an Approver whose project changes before the approval: it stops before the wake.
7. A Confluence page that n8n's block updates is deleted: the next daily reading doesn't fit, and the row names the page.
8. Invariant: a live check never writes, never calls an AI model, and asks only as the account that makes the write.
