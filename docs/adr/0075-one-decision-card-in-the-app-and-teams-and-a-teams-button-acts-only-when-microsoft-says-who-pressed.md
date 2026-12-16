---
status: proposed
---

# One decision card in the app and in Teams, and a Teams button acts only when Microsoft says who pressed

An Approver reads one card, with the same lines in the app and in Teams. A button in Teams may act for a person, but only in that person's own chat with our Teams app, where Microsoft signs who pressed. Until a team sets that app up, every Teams card keeps its one button, "Open in AI Workflow Builder".

This is step 5 of the approval lane (#515), and the part of the stopped-run card that PR #561 left out (#516). It amends ADR 0036 (the card only opens the page) and fills in what ADR 0009 left for "a Teams bot". Reminders are in ADR 0076.

## Context

Code facts are from `0da70918c`, read on 17 Dec 2026. Microsoft facts are from Microsoft Learn, read the same day.

**The app and Teams don't say the same thing.**

- The deploy card in Teams shows the name, who sent it, how many approve, and In short (`deploy_card` in `orchestration/teams.py`). The approval page also shows the risk and its reasons, what changed, each system with its account, and the checks (`DeployApprovalView`).
- Neither says until when. The API sends `expires_at`, and no screen for approvals reads it.
- The same end has three wordings. Teams says "Nobody answered in time". The deploy page says "No one answered in time. Nothing went live." The run page says "No one approved in time. Nothing was written, and it can't be decided now." Each is written by hand in its own file.

**Nobody can answer in Teams today.** The card model accepts only a link button (`AdaptiveCard.actions` is `list[OpenUrl]`). Nothing posts to one person's chat, and no route takes an answer from Teams. `GLOSSARY.md` and ADR 0061, section 3, describe "Approve and deploy" on the Teams card, but it was never built. The one place that looks like it is the app's practice Teams drawer. There an Approver can approve or decline a run's request, with the app's own sign-in and the page's own route (ADR 0036, 26 Nov 2026). A deploy's card in the drawer has only the link.

**What each Teams path can prove about the person who pressed:**

| Path | Who pressed | Who could fake it |
|---|---|---|
| Today's channel post, through a Workflows webhook | Nothing. Only link buttons work | Nobody, as it takes no answer |
| A Power Automate flow that posts a card in the channel and waits | The first person who answers. Any member can, the sender too, and that uses the card up | Anyone who can edit the flow |
| A flow that posts a card in one person's chat and waits | That person | Anyone who can edit the flow |
| A Teams app with a bot | The person's Entra object ID, in a request Microsoft signs for our app alone | Nobody without Microsoft's signing key |

Sources: [adaptive cards in flows](https://learn.microsoft.com/en-us/power-automate/overview-adaptive-cards), [the Teams connector](https://learn.microsoft.com/en-us/connectors/teams/), [how a bot checks a request](https://learn.microsoft.com/en-us/azure/bot-service/rest-api/bot-framework-rest-connector-authentication). So without a bot, Teams offers links, posts, and answers that we must believe because a flow says so.

**Our own spike chose the flow.** On 3 Dec, DG-S3 (`docs/evidence/prototypes/p12-teams-approve-and-deploy/findings.md`) picked one flow run for each Approver, with a shared key and a single-use ticket. It also wrote down the limit: "the people who can edit the flow in the tenant can forge a press as any Approver they hold a ticket for". That could be the very person who made the workflow. No ADR accepted that path, and nothing of it was built.

## Decision

### 1. One card, with its words made once

Platform-api builds one `DecisionCard` for every approval request, a deploy's or a run's. It holds finished lines, not codes. The app and Teams draw those lines, in this order, and neither writes a sentence of its own.

| Line | What it says | Where it comes from |
|---|---|---|
| Title | Deploy to live, or the run's step, and the workflow's name | The request |
| Asked by | Who asked, when, and who can't decide because it is their own work | The request's parties |
| What will happen | When it runs, what it reads and what it changes, with each system and account, on three lines. For a run, one line: what comes next | The version's own blocks and deploy record, or the run's proposal |
| What changed | Each difference from the version in use, the fix, or the system that moved. A first version says "New workflow" | The change, fix and "again" evidence the page has today |
| Risk | The level and each reason, then each risk note | `risk_level.py` and the safety checker |
| Records | How many records the run holds, or the number above which the workflow asks on a run | Our API's count (ADR 0070, section 5) |
| Who decides | How many Approvers, who approved first and when | The request |
| Until | The day and time it ends, and that nothing happens if nobody answers | `expires_at` |
| AI summary | What the agents wrote, if anything | Section 2 |

Then come where it stands and the buttons. Both are worked out each time the card is drawn, from the request and the person looking. The other lines are fixed when the request is made, because an Approver approves that exact version.

The same record gives the page its top part. Settings, system details, practice cases and checks stay below it on the page, under Details.

### 2. The AI summary is help, never the check

- It has its own box under code's lines, labelled "AI summary, to help you read". It never comes first.
- Nothing is said only there. Every change, risk, number and name has its own line in code's words.
- It is shown only where the request already holds one. Today that is what a run's agents found. Drawing a card never asks a model for one.
- It is never part of the digest, and no rule reads it.

### 3. Which buttons act, and where

| Card | In the app | In the person's own Teams chat | In the Teams channel |
|---|---|---|---|
| A deploy to live | Approve and deploy, Decline | Approve and deploy, and Open | Open |
| A run's Ask an Approver step | Approve, Decline, Ask a question | Open | Open |
| A workflow that stopped | Retry, Fix it for me, Pause, as on the run page | The one next step: Retry, Fix it for me or Pause | Open |

"Open" is "Open in AI Workflow Builder".

- **Only in a person's own chat.** The channel card stays as it is. A bot could tell who pressed in a channel too, but nobody should have to decide in front of the team (ADR 0061).
- **A run's step is never decided in Teams.** The design principles' Never list allows only a deploy there, and the Approver must see every item, which a card of 28 KB can't promise.
- **Declining stays on the page,** because it needs a reason.
- **The card must fit whole.** If Teams' size limit cuts any change, read, risk or difference, the card says how many more there are and has no Approve button. It has only Open.
- **High risk still takes two.** The first Approver's button says "Approve and ask a second", in both places. After it, the second Approver's card says who approved first.

### 4. How a press in Teams is checked

Teams sends the press to one new route on platform-api. In this order:

1. **Microsoft sent it, to us.** The request carries a token signed with a key Microsoft publishes and marks for Teams, with Microsoft as its issuer, our app as its audience, and a service address that matches the body. It must not be expired. Tokens from Microsoft's test emulator are refused, because our own credentials could make them.
2. **It is from Teams, in our tenant, in that person's chat.**
3. **The person is on the People list,** found by Entra object ID only, never by email or name. Someone who has never signed in to the app is told to do that once.
4. **The card was sent to them.** The button carries only the card's ID and what was pressed. Platform-api looks up the request, its version and its person, so nothing in the press can name another.
5. **The same entry point as the page.** It reads the person's roles as they are now, refuses a party, checks the version, the expiry, the live check and the second Approver, and records the decision. Retry, Fix it for me and Pause call the same functions as their routes. Today the route checks for an Operator and the function doesn't, so the press checks the role first.

Nothing is decided before step 5, and there is no second set of rules.

**One press counts once.** The record decides that, not the card. A second press, or a press on an old card, changes nothing and answers with what already happened: "Bob approved this at 10:12."

**A stop card is tied to its stop.** Retry, Fix it for me and Pause act only while that stop is the workflow's latest and the same version is live. Otherwise an old card could pause a workflow that works again. It then says "It has run again since. Open it to see where it stands."

**A slow answer is safe.** Microsoft gives a bot [five seconds to answer a dialog](https://learn.microsoft.com/en-us/microsoftteams/platform/messaging-extensions/how-to/action-commands/respond-to-task-module-submit), tries twice more, and publishes no figure we found for a card's button. Our live check at a yes may take 8 (`live_checks.py`). So after 4 seconds the card says "Checking your answer" with no button, and it is edited when the decision is recorded or refused. If the platform stops in between, the card goes back to the request's real state.

### 5. After the decision

The card keeps its lines, loses its buttons, and says what happened, with who and when. Every copy in a person's chat is edited in place. The channel's webhook can't edit, so it still posts the short outcome card (ADR 0036).

| State | Where it stands |
|---|---|
| Waiting | "Waiting for approval", as the card's tag |
| One of two approved | "Bob approved it first, at 10:12. It needs a second Approver." |
| Approved | "Approved by Bob at 10:12." Then what became of the deploy, in the page's words |
| Refused | "Declined by Bob at 10:12: Wrong project. Nothing went live." |
| Expired | "Nobody answered in time. Nothing went live." |
| Replaced or withdrawn | "Changed before an answer." or "Withdrawn before an answer." Nothing went live |

### 6. A stopped workflow, in an Operator's own chat

The channel's stop card stays. The same card also goes to the chat of the workflow's owner. When the owner is no longer an Operator, it goes to every Operator. It has one button, picked as the sketch has it since 16 Dec: Retry where a retry can work now, Fix it for me where the cause is inside the workflow, and Pause where neither helps. Fix it for me only starts a draft, which still goes through Deploy to live. Whoever presses Retry becomes a party to that run, as today (ADR 0009).

### 7. Where an answer came from

Each new decision keeps `answered_in`: the app, Teams, or the practice copy. So does the activity log's line for a Retry, a fix and a Pause. The file of who approved what (PR #569) shows it. Older decisions stay "not recorded", because nothing kept it.

### 8. Act as, and the practice Teams

- **In real Teams, a press is always the real person's** (ADR 0069, section 5). Microsoft says who it is, and Act as lives only in the app.
- **The practice Teams shows what real Teams would show,** with a chat for each person and the channel. A press there uses the app's sign-in, so Act as applies and the log names both people. It then goes through steps 4 and 5 above, and is kept as the practice copy's.
- **So a run's card in the practice drawer loses Approve and Decline.** They are the one place the product decides something in "Teams" that real Teams wouldn't. The team lead asked for them on 26 Nov 2026. The Never list ruled out approving in Teams before that, and since 12 Dec 2026 it allows only a deploy. Accepting this ADR settles it, and takes the two buttons back.

### 9. What it needs

A Teams app with a bot: an Azure Bot on its free tier, signed in as a managed identity so there is no password, and a small app package a Teams admin allows and installs for Approvers and Operators. Microsoft refuses a message to someone without the app ([proactive messages](https://learn.microsoft.com/en-us/microsoftteams/platform/bots/how-to/conversations/send-proactive-messages)), so that person keeps the channel and the app.

The code is one adapter behind the Teams port, with the JWT and HTTP libraries platform-api already has. With no bot set, nothing is sent to a person's chat, and Settings, Teams posts says "Buttons in Teams aren't set up."

## The rules this touches

| Rule | Before | After | |
|---|---|---|---|
| An Approver never approves their own work (`AGENTS.md`) | Checked by the gate | The same gate, after Microsoft says who pressed | Same |
| A version that deletes or changes access needs two different Approvers (`AGENTS.md`, ADR 0070) | Two, one after the other | The same, wherever each one answers | Same |
| A workflow goes live when an Approver approves "in the app or in Microsoft Teams" (`AGENTS.md`) | Teams had only the link | Teams has the button, for a deploy | Same. It becomes true |
| A decision is recorded under the Approver's own sign-in (ADR 0009) | Sign-in to our app | Sign-in to our app, or to Teams in the same Entra tenant | Same. See Risks |
| An Approver who may decide gets Approve and deploy on the Teams card (ADR 0061, section 3) | Always | Only when the card shows every change and risk | Stronger |
| Nothing but a deploy is decided in Teams (design principles, Never list) | The practice drawer broke it | The practice drawer follows it | Stronger |
| The AI's summary is never the check (design principles) | A rule for designers | Nothing may be said only there, and a test checks it | Stronger |
| A card's button only opens the app (ADR 0036, design principles) | Every card | A deploy's and a stop's card in a person's own chat may act | Changed. ADR 0061 already allowed the deploy. The stop's buttons approve nothing |
| Log every action with who did it (`AGENTS.md`) | Who | Who, and where | Stronger |

**Left out, because it would need a weaker rule:** buttons through a Power Automate flow. Whoever can edit the flow could approve their own work in another person's name, and our log would show that other person.

## Considered options

- **The flow with a ticket, as the spike chose.** It needs no bot and no app package. It needs a premium licence or a Logic App for the call back, and it has the hole above. The spike compared it with trusting the platform's n8n login. But that login belongs to the platform, and a flow belongs to one person.
- **Microsoft's own Approvals app.** It records who answered. It would hold a second copy of the decision, outside our rules, and still needs a flow to tell us.
- **One channel card where each person sees their own button.** A bot can do it for up to 60 people. It puts the decision in front of the team and needs the app installed in the channel as well.
- **Let Teams keep links only.** It is the safest and cheapest, and it is what every team has until it sets the app up. But #516 asks that someone non-technical acts from the message.
- **Microsoft's bot library.** Each press is one token check and one JSON body. A new dependency isn't worth that.

## Consequences

- Words about a request move from the Portal and `teams.py` into one place in platform-api. A new wording is one change and one set of stories.
- `AGENTS.md`, `GLOSSARY.md` and the design principles change in the pull requests that make each line true, not here. The glossary's "Approval card" and "Deploy approval" stop claiming an unbuilt button now.
- Retries and slow calls need a table of the cards sent: who, about what, and Teams' own message ID.
- **DevNet.** Microsoft must reach our route from the internet. Until NCS opens that path, buttons stay off there and links work.

## Risks

- **A press rests on the person's Teams sign-in.** An unlocked phone can approve. If NCS has stricter sign-in rules for our app than for Teams, Teams would be the easier way in. NCS's Entra admin must give both the same rules before the buttons go on there.
- **A tenant may not allow custom apps.** ADR 0009 named this. Steps 1 to 6 below work without one.
- **Nothing here ran in a real tenant.** Step 9 is where it is proved.

## Build order

Each step is one small pull request.

1. **The card in platform-api.** `DecisionCard` on both approval views, for each kind of deploy and for a run. Check: a story file for each kind and state, and a test that no line is said only in the AI summary.
2. **The app draws it.** The approval page and the run's approval lead with it, and say until when. Check: browser tests for each state, and the old hand-written words are gone.
3. **The channel and the practice drawer draw it.** The practice drawer's Approve and Decline on a run go. Check: for every story, the lines in the Teams card and in the app are equal, in order, and the card is under 28 KB. A cut card has no Approve.
4. **Where an answer came from.** `answered_in` on both decision tables and in the download. Check: old rows still say "not recorded".
5. **Approve and deploy in a person's practice chat,** through the press function of section 4. Check: a party, someone who isn't an Approver now, the wrong person's card, a used, expired or changed request, the same Approver twice on high risk, two presses at once, and Act as.
6. **The stop card's button in the practice chat.** Check: an Approver who isn't an Operator is refused, two presses of Retry make one retry, and an old card changes nothing.
7. **The bot adapter, off until set.** Check: tokens with a wrong issuer, audience, key, channel, tenant or service address, an expired one and an emulator's are each refused, with test keys made at run time. The security scan covers the route. `AGENTS.md` gains "A press in Teams counts only when Microsoft signs who pressed, in that person's own chat."
8. **Terraform and the app package,** as a plan only. Check: `tofu validate` and a saved plan.
9. **The team lead's walk in a tenant.** Check: saved evidence of one deploy approved by two people in Teams, one refused as own work, one old card, and one Retry.

## For the team lead

1. Accept losing Approve and Decline on a run's card in the practice drawer (section 8). Recommended: yes.
2. Say whether the team's tenant may have a custom Teams app and an Azure Bot. Only steps 8 and 9 wait for this.
