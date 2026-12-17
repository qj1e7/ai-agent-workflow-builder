---
status: rejected
---

# A button in Teams may act for the person who pressed it, only in their own chat

**Rejected on 17 Dec 2026 by the team lead.** A card in real Teams keeps its one button, "Open in AI Workflow Builder". There is no custom Teams app, no Azure Bot and no approval from Teams. All three questions below are answered no. **Think again** if people tell us that opening the app slows approvals down, and NCS confirms that it allows a custom Teams app with a sign-in as strict as our app's.

The rest is the proposal as it stood, kept as the record. Approve and deploy on a card in real Teams comes out of ADR 0061, section 3, and out of principle 6, as question a says. **The app's practice Teams drawer doesn't change.** It is part of our own app, and an Approver keeps Approve and Decline there on a run's card (ADR 0036, ADR 0075).

Today every card in real Teams has one button, "Open in AI Workflow Builder". This ADR would let two cards act from a person's own chat. An Approver could approve a deploy there. An Operator could retry, fix or pause a workflow that stopped. The press would reach our API through a Teams app with a bot, which we don't have.

It was part of ADR 0075's first draft. An independent review found that it makes two accepted rules weaker, so only the team lead can accept it. Nothing here is built, and none of it starts before the answers below. ADRs 0075 and 0076 don't wait for it.

## Questions for the team lead

### a. May an Approver approve a deploy from their own Teams chat?

- **Old words** (ADR 0009): a decision is recorded "under the Approver's own sign-in".
- **New words:** "under the Approver's own sign-in to our app, or to Teams in the same Entra tenant, as Microsoft's service tells us".
- **Stronger, same or weaker:** Weaker in practice. The yes would rest on a Teams session, and that may be a phone someone left unlocked. Our app's own sign-in gives us a signed token that names the person. A press in Teams doesn't, so our API would take Microsoft's word for who pressed. ADR 0009 expected a bot one day, and ADR 0061 lets a deploy be approved in Teams. Neither says what the press rests on.
- **Recommended:** Yes, once the Entra admin confirms that Teams asks for a sign-in at least as strict as our app does. It saves an Approver one page, and that is all it saves. If that isn't worth a weaker sign-in, say no.
- **If no:** A deploy's card keeps only the link, as today. Approve and deploy comes out of ADR 0061, section 3, and out of principle 6, because nobody will build it.

### b. May an Operator press Retry, Fix it for me or Pause in their own Teams chat?

- **Old words** (principle 6): "Any other Teams card only carries the request, and its button opens the approval page." The Never list also names "a decision inside Teams on anything but a deploy".
- **New words:** "A stopped workflow's card in an Operator's own chat also has one button that acts: Retry, Fix it for me or Pause. Any other Teams card only carries the request, and its button opens the approval page."
- **Stronger, same or weaker:** Weaker. Three more actions would rest on a Teams session. None of them approves anything. But a retry runs the live version again, so it can write to a real system.
- **Recommended:** Yes, on the same condition as question a. Issue #516 asks that someone who isn't technical can act from the message. Each press goes through the run page's own checks and is logged.
- **If no:** The card keeps only the link, and the three buttons are on the run page it opens.

### c. May the team's own Microsoft tenant have a custom Teams app and an Azure Bot?

- **Old words** (ADR 0036): a bot "needs an Azure Bot, a Teams app that NCS lets us upload, and a sign-in check on every button press, so it waits until NCS confirms".
- **New words:** The team's test tenant allows one custom Teams app, and our Azure subscription gets one Azure Bot. NCS's tenant is asked for later, at the handover.
- **Stronger, same or weaker:** Same for the approval rules. It is a cloud change. It also adds one route on platform-api that Microsoft calls from the internet.
- **Recommended:** Yes, if a or b is yes. Microsoft doesn't charge for a bot's [messages in Teams](https://azure.microsoft.com/en-us/pricing/details/bot-services/).
- **If no:** Steps 1 and 2 below can still show it in the practice copy. Steps 3 to 6 wait, and real Teams keeps the link.

Each question stands alone. If a and b are both no, this ADR is turned down and stays as the record of why.

## Context

Code facts are from `0da70918c`. Microsoft facts are from Microsoft Learn. Both were read on 17 Dec 2026.

**What each Teams path tells us about the person who pressed:**

| Path | Who pressed | Who could fake it |
|---|---|---|
| Today's channel post, through a Workflows webhook | Nothing. Only link buttons work | Nobody, as it takes no answer |
| A Power Automate flow that posts a card in the channel and waits | The first person who answers. Any member can, the sender too, and that uses the card up | Anyone who can edit the flow |
| A flow that posts a card in one person's chat and waits | That person | Anyone who can edit the flow |
| A Teams app with a bot | The person's Entra object ID, as Microsoft's service fills it in | Someone who holds a live token Microsoft made for our bot, and knows the card's random ID and its chat |

Sources: [adaptive cards in flows](https://learn.microsoft.com/en-us/power-automate/overview-adaptive-cards), [the Teams connector](https://learn.microsoft.com/en-us/connectors/teams/), [how a bot checks a request](https://learn.microsoft.com/en-us/azure/bot-service/rest-api/bot-framework-rest-connector-authentication).

**Our own spike chose the flow.** On 3 Dec, DG-S3 (`docs/evidence/prototypes/p12-teams-approve-and-deploy/findings.md`) picked one flow run for each Approver, with a shared key and a single-use ticket. It also wrote down the limit: "the people who can edit the flow in the tenant can forge a press as any Approver they hold a ticket for". That could be the very person who made the workflow. No ADR accepted that path, and nothing of it was built.

## What a press proves, and what it doesn't

Microsoft's service sends each press with a signed token in the request's `Authorization` header.

**The token proves** that Microsoft's bot service made it, for our bot, a short time ago. Its signature, its issuer, its audience, its validity period and its service address show that. The signing key's list of channels shows that it may speak for Teams.

**The token doesn't prove who pressed, or what.** The person's ID, the tenant, the chat and the button are in the request's body. Microsoft's page lists no claim in the token for any of them, and no hash of the body, so the body isn't signed. We believe it because it came over TLS with a good token. Anyone who got hold of a live token could send a body of their own, with any person's ID in it, until the token runs out. Microsoft's example token lasts 65 minutes.

**Nothing proves who holds the phone.** Teams says whose session it is.

So four things narrow what a stolen token could do:

1. **The header is never logged.** Platform-api, its proxy, its traces and its error reports leave it out, and so does every copy of a request kept for debugging.
2. **Each card has a random ID,** 128 bits from the system's secure source. The button's data names the card and nothing else, so a forged press needs an ID that can't be guessed.
3. **The chat must match.** When we send a card, we keep its chat ID and its person. The press must come with both, and from our tenant.
4. **The card keeps its digest.** We store the digest of the version the card showed. The press decides on that digest and no other, so a card that has gone out of date is refused as stale.

A forged press then needs a live token, a card's random ID and its chat, all for the same person. That is hard. It isn't impossible, and the log would name the person whose card it was.

## Decision

This section holds only if the answers are yes.

### 1. Which buttons act, and where

| Card | In the app | In the person's own Teams chat | In the Teams channel |
|---|---|---|---|
| A deploy to live | Approve and deploy, Decline | Approve and deploy, and Open | Open |
| A run's Ask an Approver step | Approve, Decline, Ask a question | Open | Open |
| A workflow that stopped | Retry, Fix it for me, Pause, as on the run page | The one next step: Retry, Fix it for me or Pause | Open |

"Open" is "Open in AI Workflow Builder". The card's lines are ADR 0075's.

- **Only in a person's own chat.** The channel's card stays as it is. A bot could tell who pressed in a channel too, but nobody should have to decide in front of the team (ADR 0061).
- **A run's step is never decided in real Teams.** The design principles' Never list allows only a deploy there, and the Approver must see every item, which a card of 28 KB can't promise. The app's practice drawer keeps its Approve and Decline on a run's card (ADR 0036).
- **Declining stays on the page,** because it needs a reason.
- **The card must fit whole.** If Teams' size limit cuts any change, read, risk or difference, the card says how many more there are and has no Approve button. It has only Open.
- **High risk still takes two.** The first Approver's button says "Approve and ask a second". After it, the second Approver's card says who approved first.

### 2. How a press is checked

Teams sends the press to one new route on platform-api. In this order:

1. **Microsoft's service sent it, to our bot.** The token passes every check in [Microsoft's list](https://learn.microsoft.com/en-us/azure/bot-service/rest-api/bot-framework-rest-connector-authentication): bearer scheme, issuer, audience, validity, signature, and a service address that matches the body. Its key is marked for Teams. Tokens from Microsoft's test emulator are refused, because our own credentials could make them. No setting turns these checks off.
2. **We sent that card.** Its random ID is in our table. Platform-api reads the request, the version's digest, the person and the chat from that row, so nothing else in the press counts.
3. **It came from the same chat, the same person and our tenant.** Each ID in the body must equal the one in the row.
4. **The person is on the People list,** found by Entra object ID only, never by email or name. Someone who has never signed in to the app is told to do that once.
5. **The same entry point as the page.** It reads the person's roles as they are now, refuses a party, checks the version, the expiry, the live check and the second Approver, and records the decision. Retry, Fix it for me and Pause call the same functions as their routes. Today the route checks for an Operator and the function doesn't, so the press checks the role first.

Nothing is decided before step 5, and there is no second set of rules.

**A press counts once.** The record decides that, not the card. A second press, or a press on an old card, changes nothing and answers with what already happened: "Bob approved this at 10:12."

**A stop card is tied to its stop.** Retry, Fix it for me and Pause act only while that stop is the workflow's latest and the same version is live. Otherwise an old card could pause a workflow that works again. It then says "It has run again since. Open it to see where it stands."

**A slow answer is safe.** Microsoft gives a bot [five seconds to answer a dialog](https://learn.microsoft.com/en-us/microsoftteams/platform/messaging-extensions/how-to/action-commands/respond-to-task-module-submit), tries twice more, and publishes no figure we found for a card's button. Our live check at a yes may take 8 (`live_checks.py`). So after 4 seconds the card says "Checking your answer" with no button, and it is edited when the decision is recorded or refused. If the platform stops in between, the card goes back to the request's real state.

**After the decision** every copy in a person's chat is edited in place and has no buttons left.

### 3. A stopped workflow, in an Operator's own chat

The channel's stop card stays (PR #561). The same card also goes to the chat of the workflow's owner. When the owner is no longer an Operator, it goes to every Operator. It has one button, picked as the sketch has it since 16 Dec: Retry where a retry can work now, Fix it for me where the cause is inside the workflow, and Pause where neither helps. Fix it for me only starts a draft, which still goes through Deploy to live. Whoever presses Retry becomes a party to that run, as today (ADR 0009).

### 4. Reminders

A reminder (ADR 0076) goes to the person's own chat as well as the channel. Its card has the same buttons as the first one, and a press on either counts once.

### 5. Where an answer came from

`answered_in` (ADR 0075) gains "Teams". The activity log's line for a Retry, a fix or a Pause says it too.

### 6. Act as, and the practice Teams

- **In real Teams, a press is always the real person's** (ADR 0069, section 5). Act as lives only in the app.
- **The practice Teams gains a chat for each person,** beside the channel. A press there uses the app's sign-in, so Act as applies and the log names both people. It then goes through point 5 of section 2, and is kept as the practice copy's.

### 7. What it needs

A Teams app with a bot: an Azure Bot, signed in as a managed identity so there is no password, and a small app package that a Teams admin allows and installs for Approvers and Operators. Microsoft refuses a message to someone without the app ([proactive messages](https://learn.microsoft.com/en-us/microsoftteams/platform/bots/how-to/conversations/send-proactive-messages)), so that person keeps the channel and the app.

The code is one adapter behind the Teams port, with the JWT and HTTP libraries platform-api already has. With no bot set, nothing is sent to a person's chat, and Settings, Teams posts says "Buttons in Teams aren't set up."

## The rules this touches

| Rule | Before | After | |
|---|---|---|---|
| A decision is recorded under the Approver's own sign-in (ADR 0009) | Sign-in to our app | Sign-in to our app, or to Teams as Microsoft's service tells us | **Weaker.** Question a |
| Any other Teams card only carries the request (design principles, 6) | Every card but a deploy's only opens the app | A stop's card in an Operator's own chat may act | **Weaker.** Question b |
| Nothing in a card can decide (ADR 0036) | Its one button opens a page that needs sign-in | A deploy's card in a person's own chat can | **Weaker.** Question a. ADR 0061 already allowed it |
| An Approver never approves their own work (`AGENTS.md`) | Checked by the gate | The same gate, for the person Microsoft's service names | Same rule, on a weaker sign-in |
| A version that deletes or changes access needs two different Approvers (`AGENTS.md`, ADR 0070) | Two, one after the other | The same, wherever each one answers | Same rule, on a weaker sign-in |
| An Approver who may decide gets Approve and deploy on the Teams card (ADR 0061, section 3) | Always, and never built | Only when the card shows every change and risk | Stronger |
| Nothing but a deploy is decided in Teams (design principles, Never list) | True of real Teams | The same | Same |
| Log every action with who did it (`AGENTS.md`) | Who, and on which screen | Who, and that it came from Teams | Same |

**Left out:** buttons through a Power Automate flow. Whoever can edit the flow could approve their own work in another person's name, and our log would show that other person.

## Considered options

- **Let Teams keep links only.** It is the safest and cheapest, and it is what every team has until it says yes here. An Approver presses Open, then approves on the page.
- **Let Teams approve only a version that needs one Approver.** A version that deletes or changes access would open the page. It keeps the weaker sign-in away from the riskiest versions. The team lead can choose it as the answer to question a.
- **Ask for a fresh sign-in inside Teams before each press.** It would close the unlocked phone. But it opens a sign-in window each time, which is no quicker than opening the page.
- **The flow with a ticket, as the spike chose.** It needs no bot and no app package. It needs a premium licence or a Logic App for the call back, and it has the hole above. The spike compared it with trusting the platform's n8n login. But that login belongs to the platform, and a flow belongs to one person.
- **Microsoft's own Approvals app.** It records who answered. It would hold a second copy of the decision, outside our rules, and still needs a flow to tell us.
- **One channel card where each person sees their own button.** A bot can do it for up to 60 people. It puts the decision in front of the team and needs the app installed in the channel as well.
- **Microsoft's bot library.** Each press is one token check and one JSON body. A new dependency isn't worth that.

## Consequences

- `AGENTS.md`, ADR 0009, ADR 0036 and the design principles change in the pull requests that make each line true, not here.
- Presses, retries and slow calls need a table of the cards sent: the random ID, the person, the chat, the request, the digest, and Teams' own message ID.
- **DevNet.** Microsoft must reach our route from the internet. Until NCS opens that path, buttons stay off there and links work.

## Risks

- **An unlocked phone can approve.** If NCS has stricter sign-in rules for our app than for Teams, Teams would be the easier way in. NCS's Entra admin must give both the same rules before the buttons go on there.
- **A stolen token.** See "What a press proves, and what it doesn't".
- **A tenant may not allow custom apps.** ADR 0009 named this. Steps 1 and 2 work without one.
- **Nothing here ran in a real tenant.** Step 6 is where it is proved.

## Build order

No step starts before the team lead's answers. Each is one small pull request.

1. **Approve and deploy in a person's practice chat,** through one press function. *Needs a yes to a, and steps 3 and 4 of ADR 0075.* Check: a party, someone who isn't an Approver now, the wrong person's card, a used, expired or changed request, the same Approver twice on high risk, two presses at once, a card that was cut, and Act as.
2. **The stop card's button in the practice chat.** *Needs a yes to b, and step 1's press function.* Check: an Approver who isn't an Operator is refused, two presses of Retry make one retry, and an old card changes nothing.
3. **The bot adapter, off until set.** *Needs a yes to c, and step 1 or 2.* Check: tokens with a wrong issuer, audience, key, channel or service address, an expired one and an emulator's are each refused, with test keys made at run time. A good token with another person, chat, tenant or card ID in the body is refused. No log line, trace or error holds the header. The security scan covers the route. `AGENTS.md` gains "A press in Teams counts only for a card we sent to that person, in that person's own chat, when Microsoft's service sends it."
4. **Terraform and the app package,** as a plan only. *Needs step 3.* Check: `tofu validate` and a saved plan. A person applies it.
5. **Reminders in the person's own chat.** *Needs step 3, and step 5 of ADR 0076.* Check: one message for each person, and either card answers once.
6. **The team lead's walk in a tenant.** *Needs steps 3 and 4.* Check: saved evidence of one deploy approved by two people in Teams, one refused as own work, one old card, and one Retry.
