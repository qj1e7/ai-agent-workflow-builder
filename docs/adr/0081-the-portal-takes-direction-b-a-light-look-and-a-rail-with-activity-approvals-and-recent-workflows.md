---
status: accepted
---

# The Portal takes Direction B: a light look, and a rail with Activity, Approvals and Recent workflows

On 19 Dec 2026 the team lead chose Direction B for the Portal. It is a light look with a rail that has more ways in than Home and Workflows. The rail is what the team lead calls the side bar. A clickable prototype of it, `docs/design/direction-b/prototype.html`, now shows the screens. This ADR records what the Portal takes from it, what it keeps, and the four choices the team lead made that day.

It amends ADR 0052 (the dark rail and the Mission control tokens) and ADR 0066, points 5 and 6 (only Home shows a count, and Settings has three tabs). It changes no approval rule, no safety check and no API.

## Context

A review of the Portal against Direction B on 19 Dec 2026 found that B's prototype had dropped things the Portal does. Its first version also cut the rail to Home and Workflows, by following the review's own suggestions. The team lead asked for the original rail back, with all three of its other sections.

The team lead then made four choices, asked one at a time:

- **The look.** Take the prototype's light look, not the dark rail of ADR 0052.
- **The words.** Keep the Portal's words and its four workflow states. The prototype was corrected to match.
- **Settings.** Four tabs, so the approval control has a tab of its own.
- **The Approvals page.** Its first version shows what waits for you and what you asked. A list of past decisions waits for later.

## Decision

1. **The light look.** The rail, the pages and the header take the prototype's light colours. They stay in `portal/src/ui/tokens.css`, so no screen names a colour itself. The font stays Atkinson Hyperlegible Next. Each status colour keeps one meaning and always has a word and an icon with it (ADR 0052).

2. **The rail.** From the top:

   | Part | What it holds | Its count |
   |---|---|---|
   | Home | The Planner's box and Needs you | Everything in Needs you, as today |
   | Workflows | Every workflow, with its filters | None |
   | Activity | The runs of every workflow, newest first, with a filter by state | None |
   | Approvals | Requests waiting for a decision | What the person may decide now |
   | Recent workflows | The four live workflows with the newest run, then the newest made among those that have not run, each opening its page. The platform keeps no time a workflow was last changed, so its runs stand in. | None |
   | Teams, Jira, Settings, Help and tour | As today | Teams keeps its own count |
   | The signed-in person | As today, with Act as | None |

   The Approvals count is the part of Needs you that the person may decide: a run, a deploy, or a setting that waits for a second Admin. It is read from Home's Needs you data, so Home and Approvals can't disagree. Approvals on Needs you stays as a filter.

   At 1150 px and narrower the rail shows icons only. At 860 px and narrower it folds behind a menu button in the header, and opens over the page.

3. **A slim header comes back.** It names the page, and on a page under Workflows, Activity or Approvals it links one level up. A run opened from Activity leads back to Activity. A request opened from Approvals leads back to Approvals. The prototype's Demo button and "Simulated data" label are for the prototype only.

4. **The Activity page** lists runs from the platform's existing list of runs. Each row names the workflow, the run, its state, when it started and who started it, and opens the run's page. A stopped run says why in its row.

5. **The Approvals page** has two lists. "Waiting for you" holds what the person may decide, in Needs you's order. "You asked" holds the person's own requests still waiting: drafts sent for approval and runs that wait at an Ask an Approver step. Each opens the request's own page, at the addresses we have today. A third list, "Decided", needs a new read from the platform, and waits for its own change.

6. **Settings has four tabs: Connections, People, Approval and Advanced.** The approval control, reminders and backup Approvers move from People to Approval. Old links still work. `?tab=approval` opens the new tab, and `?tab=people` still opens People.

7. **The workspace splits in two.** The Planner's chat sits on the left and the draft on the right, with tabs for its steps, an overview, the safety check, and its checks. The draft keeps one button, Send for approval or Deploy to live, as ADR 0066, point 2, says. Checks run when that button is pressed. There is no separate test button. At 900 px and narrower, where the side panel already covers the page, the two halves become a switch between Chat and Workflow.

8. **Everything else keeps its behaviour and changes its look.** The workflow, run, decision, watchlist and Jira pages, and Teams, keep what they do and what they say. Where the prototype and an accepted ADR disagree about what a screen does, the ADR wins.

9. **The design target.** `docs/design/direction-b/prototype.html` is the design target for the look, the rail, the header, Activity, Approvals, the Settings tabs and the workspace's layout. The chat-first sketch stays the target for flows and words the prototype doesn't show. `AGENTS.md` says so.

10. **A run's page shows its steps as the prototype's Steps list.** One card for each step, with its state, what it did, the agent at it and a state pill, and between two agents' cards a hand-off that names who passed the work to whom. The list fills in live as the run's events arrive, so it still shows which agent did each step, the hand-offs, and where the run stopped. It replaced the animated stage, the Planner above circles with arrows, and its Replay button (ADR 0052's stage), until the team lead brought the stage back above the list on 20 Dec 2026 (point 12). The status box says what happened in its heading, and the AI troubleshooter's card sits right under it. The team lead chose this on 19 Dec 2026.

11. **Examples in the ask box, and no chips under it** (team lead, 20 Dec 2026). The box's Examples link opens Try the Planner. An Operator sees the platform's example requests, then the questions anyone may ask, and an Approver sees their own questions. Picking one sends it at once. The chips that the chat-first sketch and this prototype's first version drew under the box are gone, since Examples holds the same picks. The prototype's Try a change, a list of edits beside an open draft, is not built, because each part of a draft already has its own Change.

12. **The animated stage comes back, above the Steps list** (team lead, 20 Dec 2026). Under the Steps heading, a run's page draws the stage first: the Planner above up to six steps, each hand-off riding as a token, a ring turning at the step at work and pulsing amber at a gate that waits, and Replay once the run is over. The Steps list stays right under it with the words. The stage is a picture of the list, so a screen reader skips it and only Replay is in the tab order. The words the stage once drew under a circle, such as a timer, who a request went to and why a run stopped, are left to the list and the troubleshooter's card. A run of more than six steps draws no stage, and the list alone shows it. With reduced motion nothing moves and there is no Replay. The prototype draws the same stage.

## Considered options

- **Home and Workflows only, with Approvals as a filter on Needs you.** This was the prototype's first version. Rejected by the team lead. Finding a failed run meant knowing its workflow first, and an Approver had to open Home and pick a filter every time.
- **Keep the dark rail.** Less to change and no new tokens. Rejected. The team lead chose the light look.
- **Take the prototype's words, such as On, On hold and sandbox.** Rejected. ADR 0066 retired them, and the Portal's word tests would fail.
- **The stage instead of the Steps list, as before this ADR.** Rejected on 20 Dec 2026. The list says what each step did and who handed the work on, which the stage has no room for.
- **A switch between the stage and the list.** Rejected on 20 Dec 2026. It adds a control, and one of the two is always hidden.
- **Show past decisions on Approvals now.** Rejected for the first version. The platform only offers them as a file an Admin downloads, so it needs a new read with its own access rules.

## Consequences

- The rail now shows up to three counts: Home, Approvals and Teams. Home's and Approvals' come from one source. Teams' is its own, as today.
- Browser tests and unit tests that name the rail, its items or the Settings tabs change with it.
- The glossary's entry for the rail changes. It is light, holds more items, and has a header above the page. The glossary adds Activity and Approvals.
