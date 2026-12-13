---
status: proposed
---

# One path again: one way to build, four states and one button per page

On 12 Dec 2026 the team lead said the app feels overwhelming from start to end: too many steps, too much on each page, and sub pages that look poor. A walk of the local stack as Carol (Operator) and Bob (Approver) found:

- the page of a live workflow had 388 words and 21 things to click;
- most tasks had two ways in. Build with the Planner or with "Build it in the sandbox". Change with "Change" or with "Make a sandbox copy to change". Read it as "Summary" or "In n8n";
- an Operator met about 20 terms, most of them our build steps: draft, sandbox, sandbox copy, test run, practice run, practice cases, practice systems, Do now and more;
- Needs you and the list of workflows showed on Home and again on Workflows;
- states disagreed, such as "6 passed" beside "Test run stopped".

ADR 0053 chose one path on 23 Nov 2026. ADRs 0054, 0058, 0061 and 0062 each added a good reason to show more, and the pages showed all of it. Two restyles (27 Oct, and ADR 0052) didn't remove the feeling, so this ADR changes paths and words, not the look. The team lead chose every item below on 12 Dec 2026, after comparing layouts on a clickable page: the workflow page "Status first" and the end of a build "Card only". The same day they confirmed the words: Send for approval, Live in place of On, and Needs you as a list only. The walk's numbers and screenshots are in `docs/evidence/2026-12-12-one-path-walk/`.

It amends ADR 0052 (Home's board), ADR 0053 (the four states, and Open in n8n in view) and ADR 0061 (the button's words, and its 9 Dec amendment that put Test run on every draft for handoff issue I6), and how staff reach ADR 0058's sandbox. It changes no rule behind the pages. Drafts are still built in the sandbox n8n. Deploy to live is still the only gate. The safety checker and the approval switch don't change.

## Decision

1. **The Planner is the one way to build and change a workflow.** Home's box and a workflow's Change open the Planner. "Build it in the sandbox", "Make a sandbox copy to change", "Edit in the sandbox" and the In n8n tabs go. For people with n8n access, one item, "Open in n8n", sits in a workflow's More menu. It opens the workflow's sandbox copy, as ADR 0058 decision 5 says, so every change still goes through Deploy to live.

2. **Testing is part of sending.** A draft has one button. While the approval switch is on it reads "Send for approval", and while it is off it reads "Deploy to live". Pressing it first tries the practice cases (ADR 0054) when this version hasn't passed them, then asks for the deploy approval, or deploys. The card shows the result in one line, such as "Worked on practice copies. Sent to Approvers.", or "Check failed at Check release." with Fix it. When a practice case fails, or the practice systems don't answer so nothing was tried, nothing is sent. The line says which case failed, or that nothing was tried, and the one button is Fix it, or Try again when nothing was tried. Send anyway sits in More, so a practice result still never blocks a deploy (ADR 0054, decision 1). The team lead chose this on 13 Dec 2026. The Test run button goes, which replaces the 8 Dec choice for I6. The deploy's own test run (ADR 0061) doesn't change, and its result shows on the same line. "Send for approval" leaves ADR 0061's retired words: while approval is on, it says what happens next, and nothing goes live until an Approver approves.

3. **Four workflow states: Draft, Waiting for approval, Live and Paused.**
   - Waiting for approval is a draft or a change sent for approval.
   - Live replaces On, so the state and Deploy to live use one word.
   - A run's result (Done, Stopped, Waiting for approval, Declined) stays a run result. The workflow shows its last run as one line under its state, red when it stopped.
   - Needs you is no longer a state. It is each person's list on Home, where each item shows once.
   - A workflow the platform turned off because it was changed outside is Paused, with that reason on its line and Deploy to live again as its button.

4. **Each page leads with one line and one button.** A workflow's page shows its name and state, one sentence on where it stands, the one button for that state, its steps as one line, and folded History (runs and versions) and Who approves. Everything else is in More: Run now, Pause or Resume, Change when it isn't the button, Roll back, Open in n8n, and Delete, last, which asks first.

   | State | The one button |
   |---|---|
   | Draft | Send for approval, or Deploy to live while approval is off |
   | Draft whose check failed | Fix it, with Send anyway in More |
   | Draft whose practice check couldn't run | Try again, with Send anyway in More |
   | Waiting for approval | Review, for an Approver who may decide. Its author gets none, and Withdraw sits in More |
   | Live, last run fine | Change |
   | Live, last run stopped | Fix it |
   | Paused | Resume, or Deploy to live again when the platform paused it |

   A run's page follows the same rule: one line on what happened, one button, and no In n8n tab. The troubleshooter's answer says one thing.

5. **Home is the Planner's box and Needs you.** The board of workflow tiles (ADR 0052) and the slim list beside the chat go. The full list lives only on Workflows, which no longer repeats Needs you. Only Home's rail item shows a count.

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
- What the check on sending can't see. Practice copies are mocks, and the deploy's test run writes nothing, so neither sees a change on a real system after a workflow goes live, such as a Jira project that starts to need a new field. The line says "Worked on practice copies" and claims no more. The team lead chose on 13 Dec 2026 to close that gap in its own ADR: a daily read-only check of each live workflow, and a check at the start of each run before anything runs.
- The separate bug the walk found, every Check release run stopped by the model provider's error, is fixed on its own and is not part of this ADR.
