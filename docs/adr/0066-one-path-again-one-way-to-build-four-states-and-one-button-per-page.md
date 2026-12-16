---
status: accepted, amended by ADRs 0067 and 0070
---

# One path again: one way to build, four states and one button per page

> Amended by ADR 0070 (15 Dec 2026): the button's words in point 2 follow the version's risk level as well as the team's choice. A version that needs no Approver reads Deploy to live.

> Amended on 15 Dec 2026 by the team lead: How it works doesn't wait for the guided tour (point 6). It leaves Settings now, for its own page, "What it can do", opened from the person menu. Only Operators see it, as before. The tour joins the menu when it is built (#519).

> Amended on 16 Dec 2026 by the team lead: a workflow's page has no Who approves fold (point 4), because it only repeated the general rules. The Ask an Approver step names who can approve instead, such as "Bob or Erin". Who may approve doesn't change.

**Accepted on 13 Dec 2026 by the team lead, with the sketch's New words, before it is built.**

On 12 Dec 2026 the team lead said the app feels overwhelming from start to end: too many steps, too much on each page, and sub pages that look poor. A walk of the local stack as Carol (Operator) and Bob (Approver) found:

- the page of a live workflow had 388 words and 21 things to click;
- most tasks had two ways in. Build with the Planner or with "Build it in the sandbox". Change with "Change" or with "Make a sandbox copy to change". Read it as "Summary" or "In n8n";
- an Operator met about 20 terms, most of them our build steps: draft, sandbox, sandbox copy, test run, practice run, practice cases, practice systems, Do now and more;
- Needs you and the list of workflows showed on Home and again on Workflows;
- states disagreed, such as "6 passed" beside "Test run stopped".

ADR 0053 chose one path on 23 Nov 2026. ADRs 0054, 0058, 0061 and 0062 each added a good reason to show more, and the pages showed all of it. Two restyles (27 Oct, and ADR 0052) didn't remove the feeling, so this ADR changes paths and words, not the look. The team lead chose every item below on 12 Dec 2026, after comparing layouts on a clickable page: the workflow page "Status first" and the end of a build "Card only". The same day they confirmed the words: Send for approval, Live in place of On, and Needs you as a list only. The walk's numbers and screenshots are in `docs/evidence/2026-12-12-one-path-walk/`.

It amends ADR 0052 (Home's board), ADR 0053 (the four states, and Open in n8n in view), ADR 0054 (a failed practice case now stops the press, and Send anyway sends it), ADR 0061 (the button's words, and its 9 Dec amendment that put Test run on every draft for handoff issue I6, "a draft has no Test run before Deploy to live", in `docs/handover/DRAFTER-BRANCH-HANDOFF.md`), and how staff reach ADR 0058's sandbox. It keeps every other rule behind the pages. Drafts are still built in the sandbox n8n. Deploy to live is still the only gate. The safety checker, the approval switch, ADR 0061's 6 Dec rule for trying a failed deploy again, and ADR 0058's Put back the approved version don't change.

## Decision

1. **The Planner is the one way to build and change a workflow.** Home's box and a workflow's Change open the Planner. "Build it in the sandbox", "Make a sandbox copy to change", "Edit in the sandbox" and the In n8n tabs go. For people with n8n access, one item, "Open in n8n", sits in a workflow's More menu. It opens the workflow's sandbox copy, as ADR 0058 decision 5 says, so every change still goes through Deploy to live. What Change can do today, and how editing in n8n ends, are in the 13 Dec amendment below.

2. **Testing is part of sending.** A draft has one button. While the approval switch is on it reads "Send for approval", and while it is off it reads "Deploy to live". Pressing it first tries the practice cases (ADR 0054) when this version hasn't passed them, then asks for the deploy approval, or deploys. The card shows the result in one line, and claims only what practice showed:
   - every step ran and every case passed: a tick and "Worked on practice copies. Sent to Approvers.";
   - a step never ran: no tick, and the line leads with it, such as "Not every step was tried: “Send to the HR API” never ran. Sent to Approvers.";
   - practice isn't set up on this install (ADR 0054, no simulation): no tick, "Practice copies aren't set up here, so nothing was tried. Sent to Approvers.";
   - a case failed: "Check failed at Check release."

   When a practice case fails, or the practice systems don't answer so nothing was tried, nothing is sent. The line says which case failed, or that nothing was tried, and the one button is Fix it, or Try again when nothing was tried. Fix it is shown only where main offers a fix and it is on: Fix it for me on a change (ADR 0055), and Refine it on a drafted workflow (ADR 0054). Elsewhere, such as a Planner layout of our blocks, which is never refined, point 1 of the 13 Dec amendment below sets the button. Send anyway sits in More, or Deploy anyway while approval is off, so a practice result still never blocks a deploy (ADR 0054, decision 1). The team lead chose this on 13 Dec 2026. The Test run button goes, which replaces the 8 Dec choice for I6. The deploy's own test run (ADR 0061) doesn't change, and its result shows on the same line. When it fails on the real systems, the one button is Check again for 7 days, which runs it again with no new approval, as ADR 0061's 6 Dec amendment allows. After that, the button is Send for approval. The team lead chose to keep this on 13 Dec 2026. "Send for approval" leaves ADR 0061's retired words: while approval is on, it says what happens next, and nothing goes live until an Approver approves. The 13 Dec amendment below sets what Send anyway skips, and exactly when Check again shows.

3. **Four workflow states: Draft, Waiting for approval, Live and Paused.**
   - Waiting for approval is a draft, never live, that was sent for approval. A live workflow with a change waiting for approval stays Live, and its line says "A change waits for approval."
   - Live replaces On, so the state and Deploy to live use one word.
   - A run's result (Done, Stopped, Waiting for approval, Declined) stays a run result. Waiting for approval means the same on both: an Approver must decide. The workflow shows its last run as one line under its state, red when it stopped.
   - Needs you is no longer a state. It is each person's list on Home, where each item shows once.
   - A workflow the platform turned off is Paused, with the reason on its line. When a system's address or account changed, its button is Deploy to live again (DG15, ADR 0061's 4 Dec amendment). When its version was changed outside the platform, its button is Put back the approved version, which needs no new approval (ADR 0058).

4. **Each page leads with one line and one button.** A workflow's page shows its name and state, one sentence on where it stands, the one button for that state, its steps as one line, and folded History (runs and versions) and Who approves. Everything else is in More: Run now, Pause or Resume, Change when it isn't the button, Roll back, Open in n8n, and Delete, last, which asks first. When more than one thing needs doing, the 13 Dec amendment below says which one the button is for.

   | State | The one button |
   |---|---|
   | Draft | Send for approval, or Deploy to live while approval is off |
   | Draft whose practice check failed | Fix it where a fix is offered. Otherwise as the 13 Dec amendment's point 1 says. Send anyway in More |
   | Draft whose practice check couldn't run | Try again, with Send anyway in More |
   | Draft whose deploy test run failed | Check again, while the platform allows it, at most 7 days (amended 13 Dec) |
   | Waiting for approval | Review, for an Approver who may decide. Its author gets none, and Withdraw sits in More |
   | Live, last run fine | Change |
   | Live, last run stopped | Open the run, which offers Fix it for me or Retry as today |
   | Live, its live check doesn't fit (ADR 0067) | Open in n8n, when the write is an n8n block and the person has n8n access, until Change can edit steps (amended 13 Dec). Otherwise none, and the line says who can fix it |
   | Paused by an Operator | Resume |
   | Paused by the platform | Deploy to live again, or Put back the approved version |

   A run's page follows the same rule: one line on what happened, one button, and no In n8n tab. The troubleshooter's answer leads with one sentence, and keeps what was affected and whether a retry is safe (amended 13 Dec).

5. **Home is the Planner's box and Needs you.** The board of workflow tiles (ADR 0052) and the slim list beside the chat go. The full list lives only on Workflows, which no longer repeats Needs you. Only Home shows the count, on its rail item and its Needs you heading.

6. **Settings has three tabs: Connections, People and Advanced.** Connections holds Systems and Teams. People holds people, roles and the approval switch. Advanced holds the AI model and the team defaults. How it works moves into the guided tour.

7. **Words an Operator no longer meets:** sandbox, sandbox copy, practice run, practice cases, practice systems, test run, In n8n, Summary, Do now, and On as a state. They join `RETIRED` in `portal/src/retiredWords.test.ts`, with each file that still says them in `STILL_HERE` until its unit changes them, as ADR 0061 did. A design-rules check fails a screen state with more than one primary button, so a second path can't come back unseen.

## Considered options

- **Trim only.** Keep the flows, move buttons into menus and cut repeated words. Rejected. Two restyles kept every path, and the feeling stayed.
- **Fewer pages.** Only Home and Settings, with a workflow opening beside the list. Rejected for now. It is the most work, and the run's live view needs a page of its own for the demo.
- **Keep Open in n8n in view on every workflow page,** as ADR 0053 item 5 had it. Rejected. One item in More still lets staff fix a workflow in n8n, which the sponsor needs, without a second path on every page.
- **Keep Test run as its own button.** Rejected. Deploy to live already tests, and a second test made a second state to explain.

## Consequences

- The change is in the Portal and in the words the Planner and the Teams cards send. No API, data or n8n change, so ADR 0061's gate, the safety checker and ADR 0058's sandbox work as they do.
- Order: the chat-first sketch first, with New words for the team lead to approve. Then about six pull requests: the states and words, the workflow page, the Planner's card and Send for approval, Home and Workflows, the run page, and Settings.
- End-to-end tests that press Test run, open In n8n or read On change with the pull request that changes each screen.
- What the check on sending can't see. Practice copies are mocks while ADR 0062 is on hold, and the deploy's test run writes nothing, so neither sees a change on a real system after a workflow goes live, such as a Jira project that starts to need a new field. The line says "Worked on practice copies" and claims no more. The team lead chose on 13 Dec 2026 to close that gap in its own ADR: a daily read-only check of each live workflow, and a check at the start of each run before anything runs.
- The separate bug the walk found, every Check release run stopped by the model provider's error, is fixed on its own and is not part of this ADR.

## Amended on 13 Dec 2026: six details left open, after a review

Asked for by the team lead on 13 Dec 2026, after an outside review of this ADR found places where the four remaining pull requests could each build something different. The team lead accepts it by merging its pull request. Where these points differ from the decision above, or from ADR 0067's point 8, these points win. Like the decision, this changes no API, data or n8n: Check again's limits, the reasons a send is refused, and the sandbox copy's state are all things the platform already reports.

1. **What Change does today.** The Planner is the default way in, not yet the only one. Change opens the workflow's edit card on Home, and that card changes only the schedule. It isn't offered on the Software watchlist or on a workflow made in n8n (`mayChangeSchedule`). The Planner can't yet change a live workflow's steps or their settings. Until it can, a person with n8n access changes them with Open in n8n, and the change still goes through Send for approval. Nobody is shown a Change that can't do what they need (principle 5). Open in n8n needs no AI model, so a workflow can still be changed while the model is off. Teaching the Planner to change a live workflow's steps is its own decision, in its own ADR. A draft is different: its card's Change asks the Planner to change the draft, which it can do today.

   So, until it can, Change is never the way to fix a step:
   - **A failed practice check** (decision 2). The button is Fix it where a fix is offered. A Planner layout of our blocks is never refined, and a failure there is a bug for the team (ADR 0054), so it has no button to fix it, and the line says the platform team needs to fix it. The line says it was reported only when the platform confirms a report was saved. Anything else gets Open in n8n where the platform lets this person open the copy, and otherwise no button, with the line saying who can help. Send anyway stays in More.
   - **A live check that doesn't fit** (ADR 0067, point 8). For n8n's own blocks, the Needs you row, the workflow's page and a stopped run offer Open in n8n where the platform lets this person open the copy, in place of point 8's Change that opens the Planner. Anyone else gets no button, and the line says who can fix it. The problem stays on the line either way. Our own blocks keep point 8's rule: no button, and the line says who can fix it.

2. **When Check again shows.** Check again is ADR 0061's 6 Dec test run of a draft, and it shows only while the platform says it's allowed. That is a new workflow's draft whose deploy's test run failed, until the first of ADR 0061's ends: someone presses Send for approval or Deploy to live, the draft gets a new revision or is deleted, a system that deploy's record names changes its address or account, approval was off at that deploy and an Approver has turned it on since, or 7 days pass. A change's or a fix's failed deploy has no Check again. Its next step stays Fix it for me (ADR 0055) where it's offered, or Open in n8n, as ADR 0061 says. A pass puts nothing live. The draft stays a Draft, its line says the check passed, and its button is Send for approval again, or Deploy to live while approval is off.

3. **What Send anyway skips.** Send anyway, or Deploy anyway while approval is off, skips only the practice result: a failed case, or practice that couldn't run. It never skips the sandbox's build and read-back (ADR 0058: a revision the sandbox refused, one still building, or one the sandbox didn't answer for can't be sent), the safety checker, who may approve, the checks before deploy (ADR 0061's DG14), ADR 0067's checks, or the deploy's own test run. Each of those keeps its own words and its own button, and Send anyway isn't offered while any of them refuses. The card also tells apart three things that decision 2 calls "nothing was tried":
   - practice isn't set up on this install: the draft is sent, and the line says nothing was tried;
   - the practice systems didn't answer: nothing is sent, the button is Try again, and Send anyway is in More;
   - practice ran but some cases or steps were never reached: the line names them, as decision 2's second bullet does.

4. **When more than one thing needs doing.** A workflow has one state and one button, but it can have more than one open task, such as Paused by the platform while a change waits for approval, or a stopped run while a change waits. The button is for the first of these, the order `pageOf` already uses:
   1. what puts the workflow right, such as Resume, Deploy to live again or Put back the approved version;
   2. a change that waits for approval: Review, for an Approver who may decide;
   3. the line's own next step, such as Open the run;
   4. the state's own button, such as Change.

   This order picks a button, but it never hides a reason. A reason that blocks the workflow leads the line even when this person has no button for it. A waiting change comes before the run's link only while the workflow is Live and nothing blocks it, as `pageOf` checks.

   Every other open task stays one step away: a waiting change by its row in Needs you and its approval link, with Withdraw in More for its author, a stopped run in History, and the rest in More. A button never hides another open task. Who may press doesn't change: nobody gets Review of their own work, an Approver starts no runs, and a change's author gets no Review of it, though any other button they may press, such as Resume, still shows. While a deploy is on its way, the page has no button and the line says so. While a draft is open in n8n, point 6 says what the page offers. When an approval is declined or expires, the draft is a Draft again, with its own button, and the line says what happened.

5. **The troubleshooter.** Decision 4 said "the troubleshooter's answer says one thing". That broke principle 8, which keeps three answers: what happened, what was affected, and whether a retry is safe. The answer now leads with one sentence on what happened. What was affected stays under it, folded in Details until the person opens it (principle 2), and whether a retry is safe sits beside the button it is about.

6. **How editing in n8n ends.** Open in n8n opens the sandbox copy (ADR 0058, decision 5). While it is open, the person who opened it has Done as the one button, which reads the copy back. The link to the editor and Stop editing, last and asking first, sit in More. Anyone else sees on the line who is editing. When Done can't read the copy back, the line says why, as ADR 0058 says. The draft can't be sent while it is open in n8n. A Done that reads the copy back keeps what was changed. A Stop editing that goes through drops what was changed and returns to the stored draft. Either way the draft's usual rules for sending apply again. If the sandbox won't take the copy back, it stays open in n8n and Done and Stop editing stay. A live workflow's copy works the same way: what Done reads becomes a draft version beside the live one, and it goes live only through Send for approval.

**Evidence.** Before the sixth pull request merges, the same walk as on 12 Dec is done again, as Carol (Operator) and Bob (Approver). It covers creating a workflow, changing one, a failed check, approving, withdrawing, and recovering a stopped run with the AI model off. Its words, clicks and the places it stalls are recorded beside the 12 Dec numbers in `docs/evidence/2026-12-12-one-path-walk/`. A walk by the sponsor's support staff, when one can be arranged, counts for more than ours (principle 12).
