---
status: accepted, amended by the team lead on 20 Dec 2026
---

# One decision card says the same lines in the app, the Teams channel and the practice drawer

**Accepted on 17 Dec 2026, before it is built.** The team lead let the AI agents that finish the lanes accept an ADR after an independent review, when no rule gets weaker. The review of the first draft found two rules that got weaker, both where a press in Teams acts. Those parts became ADR 0077, which the team lead rejected on 17 Dec 2026. No rule here gets weaker.

An Approver reads one card about a request, and it says the same lines wherever they read it. Platform-api writes those lines once. The app, the Teams channel and the app's practice Teams drawer draw them. Nobody gets a new place to decide, and no approval rule changes.

This is step 5 of the approval lane (#515). It amends ADR 0036, which says what the Teams card holds. Reminders are in ADR 0076.

> Amended by the team lead on 20 Dec 2026, who asked for a nicer Teams card and chose this design:
>
> - In Teams and the practice drawer, text we didn't write shows as plain words, with markdown's marks gone and each web address left out, as ADR 0036 now says. Only the app's own page shows the text as typed, with each address whole.
> - A Teams card opens on a header: the app's name and the kind of card on the left, and where it stands on the right, in a small label in the colour of that state. The large title follows, then where it stands or until when.
> - The card shows the rows that decide it, in their order, in one soft panel: who asked, what it reads and changes (ADR 0061, section 3), the risk, and what a run couldn't check. Its last line names the other rows ("Also on the request page: When, Systems, What changed, Records and Who decides."), which the request page shows. Nothing is said only on the card. `teams.on_the_card` decides which rows show, and a test checks the lines and their order.
> - The stop card, the Tell notice and the team request card open on the same header, and the stop card and the Tell notice put their facts in the same panel.

## Context

Code facts are from `0da70918c`, read on 17 Dec 2026.

**The app and Teams don't say the same thing.**

- The deploy card in Teams shows the name, who sent it, how many approve, and In short (`deploy_card` in `orchestration/teams.py`). The approval page also shows the risk and its reasons, what changed, and the checks (`DeployApprovalView`).
- Neither says until when. The API sends `expires_at`, and no screen for approvals reads it.
- The same end has three wordings. Teams says "Nobody answered in time". The deploy page says "No one answered in time. Nothing went live." The run page says "No one approved in time. Nothing was written, and it can't be decided now." Each is written by hand in its own file.

**Where people can answer today.**

- **In the app,** on the approval page.
- **In the practice Teams drawer,** which is part of the app. Under a run's card, an Approver who may decide sees Approve and Decline. They use the app's own sign-in and the page's own route (ADR 0036, 26 Nov 2026). When the run brought items to read, the drawer shows no buttons and sends the Approver to the page, where each item shows in full. A deploy's card in the drawer has only the link.
- **Not in real Teams.** The card model accepts only a link button (`AdaptiveCard.actions` is `list[OpenUrl]`), and no route takes an answer from Teams.

Nothing keeps whether an answer came from the page or the drawer. The file of who approved what (PR #569) says "In the app" for both.

## Decision

### 1. One card, with its words made once

Platform-api builds one `DecisionCard` for every approval request, a deploy's or a run's. It holds finished lines, not codes. Each place draws those lines in this order, and none writes a sentence of its own. A line with nothing to say is left out. A text from outside is cut at 300 characters. What was cut goes with it whole, and the app's page shows all of it below the card.

Added 17 Dec 2026, for what is cut:

- **A changed setting is never cut where it is worked out.** Every changed setting is named, and a value that may be shown is whole. Only the card cuts, for the screen.
- **A cut address never shows part of its host.** The host is whole, or the address is left out and the text says so, for example “(address left out)…”. An address with anything but letters, digits, dots and hyphens in its host is left out too.
- **A line above Approve and Decline says when the card shows only part of something,** and links to the rest on the page. It asks for no click. A Teams card with a cut line says to open the request.

| Line | What it says | Where it comes from |
|---|---|---|
| Title | Deploy to live, or the run's step, and the workflow's name | The request |
| Asked by | Who asked and when, whose workflow it is, and who can't decide because it is their own work | The request's parties |
| What will happen | For a deploy: when it runs, what it reads and what it changes, with each system and account. For a run: each change it proposes, then the steps that come next | The version's own blocks and deploy record, or the run's proposal |
| What the run read | The first few items, and how many there are. The page shows each one in full | The items the run brought to the step |
| What changed | Each difference from the version in use, the fix, or the system that moved. A first version says "New workflow" | The change, fix and "again" evidence the page has today |
| Risk | The level and each reason, then each risk note | `risk_level.py` and the safety checker |
| Records | How many records the run holds, or the number above which the workflow asks on a run | Our API's count (ADR 0070, section 5) |
| Not checked | What the run couldn't check, by name | The run (`not_checked`) |
| Who decides | How many Approvers, and who may approve. Since 17 Dec 2026, who approved first is said only where the request stands (section 4), so the card says it once | The request |
| Until | The day and time it ends, and that nothing happens if nobody answers | `expires_at` |
| AI summary | What the agents wrote, if anything | Section 2 |

Where it stands comes next, then the buttons. The same record gives the page its top part. Settings, system details, practice cases and checks stay below it on the page, under Details.

- **Nothing is lost.** The card keeps each line that today's two Teams cards have, because an Approver can still approve a run from the drawer.
- **What can change while it waits.** The digest fixes the version or the proposal, so what the card describes can't change under it. Its risk notes, the number of Approvers and the end time can (ADR 0070, section 4). So the app works out each line again whenever it draws the card, as the approval page does today. A card already in Teams keeps what was true when it was sent. A request that comes to need more Approvers sends a new card, as today.
- **Text we didn't write stays harmless.** A line is a list of pieces, and each piece says whether the words are ours. In Teams the rest goes only in a `TextRun` with its links broken, as ADR 0036 says.
- **A long card is cut, and says so.** It lists the first 10 changes and how many more there are, and stays under Teams' 28 KB, as today. The page shows them all.

### 2. The AI summary is help, never the check

- It has its own box under code's lines, labelled "AI summary, to help you read". It never comes first.
- Nothing is said only there. Every change, risk, number and name has its own line in code's words.
- It is shown only where the request already holds one. Today that is what a run's agents found. Drawing a card never asks a model for one.
- It is never part of the digest, and no rule reads it.

### 3. The buttons stay where they are today

| Card | In the app | In the practice drawer | In the Teams channel |
|---|---|---|---|
| A deploy to live | Approve and deploy, Decline | Open | Open |
| A run's Ask an Approver step | Approve, Decline, Ask a question | Approve, Decline and Open, as today | Open |

"Open" is "Open in AI Workflow Builder".

- **The drawer keeps Approve and Decline on a run's card.** The team lead asked for them on 26 Nov 2026, and ADR 0036 records it. The drawer is our own app, so the design principles' line about deciding inside Teams isn't about it. The buttons show only to an Approver who may decide, and not when the run brought items to read.
- **The buttons are not part of the card.** The app draws them from the request as it is now, and the decision goes through the gate that ADR 0061 and ADR 0070 describe.
- **High risk still takes two.** The first Approver's button says "Approve and ask a second", as today. After it, the card says who approved first.
- **Whether a button in real Teams may act** was ADR 0077's question. The team lead said no on 17 Dec 2026, so the channel's card only opens the app.

### 4. What each state says

After the decision the card keeps its lines, loses its buttons, and says what happened, with who and when. The app and the drawer show it in place. The channel's webhook can't edit a card, so it still posts the short outcome card (ADR 0036), in the same words.

| State | Where it stands |
|---|---|
| Waiting | "Waiting for approval", as the card's tag |
| One of two approved | "Bob approved it first, at 10:12. It needs a second Approver." |
| Approved | "Approved by Bob at 10:12." Then what became of the deploy or the run, in the page's words |
| Declined | "Declined by Bob at 10:12: Wrong project or channel. Nothing went live." |
| Expired | "Nobody answered in time. Nothing went live." |
| Ended another way | What ended it, such as "Changed before an answer." or "Withdrawn before an answer.", then that nothing went live |
| Can't be approved | "It can't be approved." Then why, such as "The same person answered twice.", and who to ask. For a request whose recorded answers can't count, so the gate refuses every press |
| Already answered | "Bob approved this at 10:12. Your press changed nothing." For a press on a page or a drawer left open |

A run's card says "Nothing was written." in place of "Nothing went live."

### 5. Where an answer came from

Each new decision keeps `answered_in`: the app's page or the practice drawer. The file of who approved what (PR #569) shows it.

- The Portal sends it with the decision, so it is a note for the reader. Nothing proves it, and no rule reads it.
- An older decision keeps "In the app", which is true of each one, because the drawer is part of the app.
- There is no value for real Teams, because nobody decides there (ADR 0077, rejected).

## The rules this touches

| Rule | Before | After | |
|---|---|---|---|
| An Approver never approves their own work (`AGENTS.md`) | Checked by the gate | The same gate | Same |
| A version that deletes or changes access needs two different Approvers (`AGENTS.md`, ADR 0070) | Two, one after the other | The same | Same |
| Nothing but a deploy is decided inside Teams (design principles, Never list) | The channel's card only opens the app | The same | Same |
| The practice drawer's Approve and Decline on a run (ADR 0036) | For an Approver who may decide, and not when there are items to read | The same | Same |
| An Approver who may decide gets Approve and deploy on the Teams card (ADR 0061, section 3) | Accepted, never built | Not planned. The team lead turned it down (ADR 0077) | Same |
| The Approver reads what a version reads, changes and risks (ADR 0061, section 3) | On the page. The Teams card has only In short | On the page and on each card | Stronger |
| The AI's summary is never the check (design principles) | A rule for designers | Nothing may be said only there, and a test checks it | Stronger |
| Text we didn't write can't pose as ours or be a link (ADR 0036) | `TextRun` with links broken | The same, and each piece of a line says whose words it is | Same |
| No secret reaches a card (ADR 0036) | The notice holds only what the card shows, and a test pins its fields | The same test pins the card's fields | Same |
| Log every action with who did it (`AGENTS.md`) | Who | Who, and on which screen. The screen is a record, and nothing proves it | Same |

## Considered options

- **Leave two writers, and test that they agree.** It needs no new type. But each new line would be written twice, and the test would compare sentences.
- **Draw the Teams card in the app too.** There would be one renderer. But Teams' card is cut at 28 KB, and the page must show everything.
- **Take Approve and Decline off the drawer.** The first draft did, so that the drawer shows only what real Teams has. The review turned it down: the drawer is our own app, and the team lead asked for the buttons.
- **Leave `answered_in` until real Teams can answer.** It saves one column. But a press in the drawer is made from the short card, and an auditor may want to know that.

## Consequences

- Words about a request move from the Portal and `teams.py` into one place in platform-api. A new wording is one change and one set of stories.
- The builder fills a deploy's lines and the orchestration context fills a run's. The builder hands them over with the request, as it hands over In short today.
- The channel's card says more than today: the accounts, what changed and the risk notes. ADR 0061, section 3, already puts what a version reads, changes and risks on that card, and it goes to the same channel.
- `GLOSSARY.md` gains Decision card. Its "Approval card" and "Deploy approval" stop claiming a button that nobody built.
- The card of a stopped workflow isn't an approval request. It stays as PR #561 built it.

## Risks

- **A longer card may be skimmed.** It leads with what will happen and what changed, and it leaves empty lines out. Watch what Approvers open next when the team tests it.

## Build order

Each step is one small pull request.

1. **The card in platform-api.** `DecisionCard` on both approval views, for each kind of deploy and for a run. *Needs nothing first.* Check: a story file for each kind and state, a test that no line is said only in the AI summary, and a test that the card has each line today's cards have.
2. **The app draws it.** The approval page and the run's approval lead with it, and say until when. *Needs step 1.* Check: browser tests for each state, and the old hand-written words are gone.
3. **The channel and the practice drawer draw it.** The drawer's Approve and Decline stay. *Needs step 1.* Check: for every story, the lines in the Teams card equal the card's lines, in order, and the Teams card is under 28 KB. Text that looks like a link or like our own heading stays harmless. The drawer's tests of who sees the buttons pass unchanged.
4. **Where an answer came from.** `answered_in` on both decision tables. *Needs nothing first.* Its column in the file needs PR #569. Check: an answer on the page and one in the drawer read apart, and an older one still says "In the app".
