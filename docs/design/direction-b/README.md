# Direction B

**Status:** a design target since 19 Dec 2026 (ADR 0081). It is the target for the look, the rail and header, Activity, Approvals, the Settings tabs and the workspace's layout. The chat-first sketch, `docs/design/chat-first/`, stays the target for flows, words and motion that this prototype doesn't show. Where this prototype and an accepted ADR disagree about what a screen does, the ADR wins.

`prototype.html` is one file. Open it in a browser. It needs no server and no sign-in, and it keeps your changes in the browser until you reset it.

## How to use it

- **Demo**, top right, is for the prototype only. It has:
  - **View as.** Alice is an Operator with n8n access, Bob and Dave are Approvers, Carol is an Operator and Admin, and Erin is an Admin.
  - **Scenes.** 18 starting points, such as two Approvers for an access change, a run whose answer was lost, the live check stopping a run, and approval turned off. "Back to my session" returns to your own data.
  - **Make the next run go wrong.** Pick what happens on the next run you start.
  - **Reset the demo.**
- An Admin can use Act as from the person menu at the foot of the rail.
- Every write, Teams message and Jira ticket is simulated. Nothing leaves the page.

## Planner conversations

[Review a plan before drafting](planner-review.md) extends the workspace sketch
with the conversation, optional helpers and the Operator’s review on Home.

## What it shows

- The light rail: Home, Workflows, Activity and Approvals, then Recent workflows, then Teams, Jira, Settings and Help and tour. Home's count and Approvals' count come from the same list.
- A slim header that names the page and links one level up.
- Activity, the runs of every workflow with a filter by state.
- Approvals, with "Waiting for you" and "You asked".
- Settings with four tabs: Connections, People, Approval and Advanced.
- The workspace split into the Planner's chat and the draft, with Steps, Overview, Safety check and Checks, and one button.
- Examples in Home's ask box, which opens Try the Planner. There are no chips under the box (ADR 0081, point 11).
- A run's page draws the animated stage above the Steps list, with Replay once the run is over (ADR 0081, point 12).

## Where it is simpler than the Portal

Build from the Portal's behaviour in these places, and from this prototype's layout and look.

- The Planner understands a few kinds of request only: release checks, reports, Teams posts, access reviews and the watchlist.
- Needs you has fewer kinds of item than the Portal's.
- A failed run stops only at its read step, and a live check stop has no Retry.
- Approvals has no "Decided" list. ADR 0081 leaves it for later.
