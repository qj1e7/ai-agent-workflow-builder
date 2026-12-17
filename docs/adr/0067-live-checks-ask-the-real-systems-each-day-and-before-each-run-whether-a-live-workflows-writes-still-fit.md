---
status: accepted, amended by ADR 0066's 13 Dec amendment and ADR 0071
---

# Live checks ask the real systems, each day and before each run, whether a live workflow's writes still fit

**Accepted on 13 Dec 2026 by the team lead, before it is built.**

On 13 Dec 2026 the team lead found a gap while reading ADR 0066. Once a workflow is live, nothing checks it again. Say a Jira project starts to need a Component on new tickets. Nobody knows until the next real run reaches its write. Jira then answers 400, the run stops and can't be retried (ADR 0035), and any step before it in that run has already run. A weekly workflow can sit broken for a week.

The checks we have can't see it:

- Practice copies are mocks. The practice Jira asks every project for the same fields, so it can't show a new required field.
- The deploy's test run writes nothing, so Jira never judges its ticket.
- Checks before deploy read only the places a version reads and posts to. They skip write places on purpose.
- Connection checks ask whether a key still works, not what a project needs.

The team lead chose on 13 Dec 2026 to check a live workflow's writes against the real systems: each day, so the team hears before the run day, and at the start of each run, so a run doesn't stop halfway for a reason the check can see. They also chose that a system that doesn't answer stops the run, that Jira and Confluence are checked first, that the Needs you row says who can fix the problem, that a run waiting for an Approver is checked when the Approver says yes, and that Deploy to live runs the same checks.

## Decision

1. **A live check asks the real system whether each write still fits.** It is a line for each write in a version. It only reads, calls no AI model and writes nothing. It asks as the account that will make the write: the writer account for our Make the approved changes block, and the team's key on Settings, Systems for n8n's own blocks. Both keys are already in platform-api, so no key moves.

2. **What "fits" means.** A line that fits says the write's fields still fit the system's form and the account may still write there. It doesn't promise the write succeeds. Jira can still refuse a value, or a rule of the project's Jira workflow, and the write's own stop (ADR 0035) stays the last guard.
   - **Jira, a new ticket.** The issue type is in the project's list of issue types, found by its name, as our block names it (`JIRA_ISSUE_TYPE`). The account may create tickets there. Every field Jira marks required is one the write sends, except a field with a default and a field Jira fills itself, such as the reporter. Every field the write sends is on the project's create screen. Our block sends the project, summary and issue type, and the description and labels when it has them. For n8n's Jira block, the check maps the block's settings to Jira's field ids. Jira Cloud answers through REST v3's create metadata for each issue type, and Jira Data Center through REST v2's, which needs Jira 8.4 or later. We use only that call. On an older Jira, every Jira line says Not checked.
   - **Jira, any other write.** An update, a move to another status, a comment or a delete by n8n's Jira block, and any write to Jira through HTTP Request, say Not checked.
   - **Confluence.** A page a block updates still exists, and the account may update it: on Cloud, `GET /wiki/api/v2/pages/{id}` and its `operations`, and on Data Center, `GET /rest/api/content/{id}?expand=operations`. A space a block adds pages to still exists. Whether the account may add pages there says Not checked. The calls are checked against the sponsor's Confluence version before they are built.
   - **A value set while the run runs.** An n8n expression, such as a project picked from the run's data, can't be checked first. That part of the line says Not checked. If it sets the project or the issue type, the whole line says Not checked.
   - **Every other system,** such as ServiceNow or Zendesk, says Not checked. Nothing claims a check that didn't happen.

3. **Each check has one of four results.**

   | Result | When | A run's line |
   |---|---|---|
   | Fits | Every part that can be checked fits. | none |
   | Doesn't fit | A part no longer fits, or Jira answers 403 to a create check. | What changed, such as "Jira project SUP now needs Component on new tickets." |
   | Key refused | The system answers 401. | "Jira refused the key. Check it on Settings, Systems." |
   | No answer | No answer within the time, a 429, or a 5xx. | "Jira didn't answer, so nothing ran." |

   A check makes its own calls. It doesn't use the write's call, which tries three times and may wait 5 seconds on a 429. Every result but Fits is kept as it is and never reused.

4. **The daily check.** A loop in platform-api checks each live workflow once a day, as connection checks run. A Doesn't fit result is confirmed by a second reading a few minutes later. Then one row goes on Needs you for that workflow, from the same source as every other row (ADR 0065's moved repository is the model). Key refused and No answer raise no row, because connection checks already show a broken key or an outage. Any reading that fits, daily or at a run's start, clears the row. A run the check stopped and the row show as one item for the workflow (ADR 0066: each item shows once).

5. **The check at the start of each run.** At the run's first call, before any block of the workflow runs, the platform runs the live check. That call is Record the run, or our first block when the workflow starts with one. It covers a scheduled run, Run now, n8n's own retry and Start again, since each makes a first call. For Run now, the check runs before the start is posted to n8n, as the version check does. If the result isn't Fits:
   - The run is recorded, and it stops with a new stop reason, a live check. Its line gives the result's words, such as "Stopped before anything ran. Jira project SUP now needs Component on new tickets."
   - Nothing was read or written, so the run can be started again. The new run is checked again.
   - A held schedule still ends its slot quietly, as before. That rule runs first.
   - **Amended by ADR 0071 on 17 Dec 2026.** For each system the deploy record names that signs in, the call will also look up whether its sign-in is over, for reads as well as writes. If it is over, or no lent token is left, the run stops here. ADR 0071's step 4 builds it.

   A Fits reading from the last 10 minutes answers it, keyed by the system's address, a fingerprint of the key, the project and the issue type, as connection checks key their readings. So ten workflows that start at 8:00 and write to one project ask Jira once, across every replica. The whole check has one time limit of 8 seconds. Systems are asked side by side, each for up to 3 seconds, with a short wait and one more try. It reads outside the database transaction that holds the run.

6. **A run waiting at Ask an Approver is checked when the Approver says yes.** Its earlier steps have already run, so stopping it after the yes would waste the yes, and the access review's two. The check runs as the Approver presses Approve, before the yes is taken. If the result isn't Fits, the yes isn't taken, and the page says why, such as "Jira project SUP now needs Component on new tickets, so your yes wasn't taken." or "Jira didn't answer, so your yes wasn't taken. Try again in a minute." The request stays open until the cause is fixed or it expires (ADR 0024). Once a yes is taken, waking the run doesn't change: the platform holds the yes until n8n takes it (`WakePolicy`). A change in that short time is caught by the write's own stop.

7. **Deploy to live runs the same checks.** Checks before deploy gain a line for each write, made as in section 2. Deploy to live, and Deploy to live again, wait until each line passes, as they wait for the read lines today. An Approver never approves a version whose first run the live check would stop.

8. **The Needs you row and the workflow's button say who can fix it.**
   - **Our block.** Its fields are set in code, so no change to the workflow can fix it. The row says what changed, and that a Jira admin can give the field a default or take it off the create screen. If the issue type name is missing, the row says the platform team sets it. There is no button, so no button is shown dead. A field map in our connector, so a workflow can fill a new field, needs its own ADR.
   - **n8n's own blocks.** The button is Change, which opens the Planner with the problem filled in. The field's name is text from Jira, so it goes in as capped data from an allow list of the field names Jira's answer gave, as ADR 0055 does for one name from a stop. The fix goes live through Deploy to live.
   - **Fix it for me** (ADR 0055) isn't offered for these stops. It needs a block that failed, and no block ran.
   - This amends ADR 0066's table, which has the row. For a live workflow whose live check doesn't fit, the button is Change for n8n's blocks, and none for our block.
   - **Amended by ADR 0066 on 13 Dec 2026.** Change edits only a workflow's schedule today. Until the Planner can change a live workflow's steps, the button for n8n's blocks is Open in n8n where the platform lets this person open the copy, and otherwise none, with the line saying who can fix it.

9. **What doesn't change.** The approval switch, the safety checker, the write gateway's checks at the moment of writing, the drift check and the write's own 400 stop (ADR 0035) stay as they are.

## Considered options

- **Check only at the write, as today.** Rejected. The run stops halfway, and the team hears on the run day.
- **The daily check only.** Rejected. A change between the check and the run still stops a run halfway.
- **The run-start check only.** Rejected. The team hears only on the run day.
- **Let the run go on when the system doesn't answer,** with "Not checked at start" on its page and the write's own stop as the guard. Rejected by the team lead on 13 Dec 2026. A run that stops halfway is worse than a run that doesn't start.
- **Check a waiting run after the yes, before the change.** Rejected by the team lead on 13 Dec 2026. The yes is used up, and the Approvers must approve again.
- **Let Fix it for me start from a check result.** Rejected for now. It changes ADR 0055, and for our block no change to the workflow can fix a new required field.
- **Check every system n8n can write to.** Later. Jira and Confluence come first, and every other write says Not checked.

## Consequences

- Before building, record real create metadata from one Jira Cloud and one Jira Data Center site as samples, as ADR 0054 did for practice. Without them, tests only prove our own guess at Jira's answers, such as how it marks the reporter.
- The practice Jira gains create metadata for each project and issue type, from those samples, and a way for a test to make a field required.
- Order: draw the Needs you row, the stopped line and the approval page's refusal in the chat-first sketch, after ADR 0066's redraw. Then build test first: the practice Jira, the check and its store, checks before deploy, the daily loop, the run-start check, the Approver's check and the Portal. The run-start and approval checks add new places where a run or a yes is refused, so they get a safety review before they merge.
- Once this is accepted, AGENTS.md's product safety rules gain a line for the new refusals.
- NCS has to tell us the sponsor's Jira and Confluence versions, and whether their Jira limits how often an account may call it. Below Jira 8.4, every Jira line says Not checked. The writer account needs permission to browse and create in each project it writes to.
- For a team with 20 live workflows that each run once a day, that is about 40 checks a day, each one or two reads. That is an estimate, not a measurement.
- The daily check finds a problem within a day of it starting, plus a few minutes to confirm it. A change after the day's check is caught at the next run's start, or at the Approver's yes.

## Tests

1. A project whose issue type gains a required field with no default: two daily readings a few minutes apart raise one Needs you row that names the field. The next scheduled run is recorded and stops at its first call with a live check stop, and nothing is read or written.
2. The same field with a default, and the reporter marked required: the line fits.
3. The practice Jira answers 503, and then 429, at a run's start: the run stops with "Jira didn't answer, so nothing ran.", and the daily check raises no row from it.
4. The practice Jira answers 401: the run stops with "Jira refused the key. Check it on Settings, Systems."
5. An n8n Jira block whose project is an expression, and one that adds a comment: both lines say Not checked, and the run goes on.
6. Ten workflows that start in the same minute on two replicas and write to one project: Jira is asked once. A No answer reading is never reused.
7. An Approver presses Approve on a run whose project changed while it waited: the yes isn't taken, the page names the field, and the request stays open.
8. Deploy to live of a version whose write no longer fits: the deploy waits, and the line names the field.
9. A Confluence page that n8n's block updates is deleted: the next daily reading doesn't fit, and the row names the page.
10. Invariant: a live check never writes, never calls an AI model, and asks only as the account that makes the write.
