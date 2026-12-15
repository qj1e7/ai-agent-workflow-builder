---
status: accepted, amended by ADR 0070
---

# Operators connect Teams on Settings, and only a different Tell flow pauses the workflows that tell

> Amended by ADR 0070 (15 Dec 2026): Deploy to live again after a Tell flow moved still needs an Approver while approval is on, also for a workflow that only reads and reports.

**Accepted on 11 Dec 2026 by the team lead,** once it was built on the drafter branch.

**Proposed on 6 Dec 2026,** for item 8 of the team lead's hand check of 5 Dec. The team lead agreed it needs an ADR, since it moves secrets out of the deploy's settings and a change can alter what an Approver saw at Deploy to live. The team lead answered its open questions the same day. They are listed at the end.

**Amended on 6 Dec 2026, after the Fable safety review,** with each fix as the review gave it. The host list names the team's own environment, with no default. An address is checked as the sending client reads it. A deploy setting decides the email list's domains. Whoever connects a different Tell flow can't approve the redeploys it causes. A record keeps what its Approver saw. The Teams save has its own refusal path.

## Context

The platform posts to Teams through three addresses, each a Power Automate flow:

- **Approval requests** (`TEAMS_WEBHOOK_URL`): the approval card for each run's request and each deploy approval (ADR 0036, ADR 0061).
- **Team requests** (`TEAMS_REQUESTS_WEBHOOK_URL`): a nudge for each new team request. Empty, they go to the approval requests channel (ADR 0038).
- **Tell posts** (`TEAMS_TELL_WEBHOOK_URL`, with the list `TELL_EMAIL_TO`): a Tell's card in the team's channel and its email to the team's list. The flow posts the card and sends the email (`docs/evidence/tell-flow/README.md`).

`TEAMS_CHANNEL` names the channel for approvals and Tell. platform-api reads all of them once, at start. Changing one means editing `deploy/.env` or a GitHub secret, then a restart or a deploy. Settings has no place for them. That clashes with the sponsor's wish that staff fix things with no technical person (ADR 0022, ADR 0030). All are empty on the local stack, so every Tell there says "Teams isn’t connected, so nothing was posted."

What the code does today:

- **Each address is a bearer secret.** Its `sig=` part is the key. Anyone with an address can post any card to its channel. The Tell flow takes the email list from the body, so anyone with its address can also email anyone from the flow owner's mailbox.
- **The platform sends no email itself.** It has no mail account and no mail code. The Tell flow's Send an email step sends from the mailbox of whoever owns the flow. So the list is all the platform needs, but it can't tell whether the flow has that step.
- **No card can decide anything.** Every card's only button is Open in AI Workflow Builder. An Approver decides on the app's page, under their own sign-in.
- **Any change of the Tell flow pauses workflows.** Each deploy record names the Tell's places, Teams, email, and Teams and email, at the flow's host, or at "not set up". A place is in place only when it is exactly as recorded, so connecting a flow, changing it and removing it all pause every live workflow with a Tell (ADR 0061, DG15). And the host can't tell two flows apart, since every flow in one Power Platform environment shares it.
- **No address check.** platform-api posts with plain clients, with no redirects and a 10 second timeout but no DG-NET check, because only a technical person could set the addresses.
- **The Tell rule expected this.** ADR 0026 says a Tell's recipients are "fixed in the Portal's Connections". This ADR makes that true.

## Decision

### 1. Where they live

The three addresses, the two channel names and the list are one setting, the Teams setup, kept by orchestration in a table of its own. Each address is sealed by the same vault port as a System key and an AI model key. Today's adapter seals it in the platform's database under `SETTINGS_ENCRYPTION_KEY`, which Key Vault holds (ADR 0022, ADR 0061 section 4). So there is no new secret store. Without `SETTINGS_ENCRYPTION_KEY`, the card says it can't be saved, as Settings, Systems does.

It is not a System key row. Each System key becomes a credential in the platform's n8n, which any deployed workflow may use (ADR 0061, section 4). These addresses must never reach n8n: an n8n block could then post its own words as the platform, or email anyone, around the Tell rule. Only platform-api's senders open them.

A channel's name is a label for people. The flow decides the real channel, and the platform can't read which one. Both names start from `TEAMS_CHANNEL`.

The card, Teams posts, sits on Settings, Systems. It has three rows: Approval requests, Tell posts and Team requests. It stands apart from the Microsoft Teams system, which is n8n's own Teams block and still needs a sign-in the platform doesn't have.

### 2. Who may set it

Any Operator, with no approval, as for a System key. platform-api reads the person's roles again when it saves (ADR 0029). An Approver who isn't an Operator sees the card and can't change it. There is no admin role (ADR 0030 declined one).

### 3. How an address is checked before it is saved

In this order, for each address. Nothing is kept until all pass.

1. **Its shape, as the client reads it.** The address is read once with the client that will send it, and that reading is what is checked, sealed and marked. It is `https`, with no user name or password, port 443 or none, a host `TEAMS_FLOW_HOSTS` lists, and a `sig` in the query. Its path must match one of Microsoft's two forms in full, `/powerautomate/automations/direct/workflows/<id>/triggers/manual/paths/invoke` or `/workflows/<id>/triggers/manual/paths/invoke`, with an id of hex digits and dashes only. No `.` or `..` part, `//`, `%`, `\`, `;` or fragment anywhere.
2. **The host list.** `TEAMS_FLOW_HOSTS` lists whole host names, matched exactly, not endings. The deploy sets it to the host of the team's own Power Platform environment, which carries the environment's id, such as `<environment id>.<nn>.environment.api.powerplatform.com`. It has no default: while it is empty, the card says a technical person must name the team's environment first, and the deploy's own addresses keep working. `logic.azure.com` hosts don't name a tenant, so they are listed only one full host at a time. DevNet can list a relay's host there too, with no code change.
3. **DG-NET.** The host is judged as written and as it resolves, with `PlatformAddresses.vetted`, as Settings, Systems does. Every post, tests included, goes through the vetted transport with redirects off, so a name that answers differently later still can't reach the platform's own services. n8n's SSRF protection doesn't apply, since platform-api posts, not n8n.
4. **The list, for Tell posts.** Each address is an email, checked as `TELL_EMAIL_TO` is today, at a domain `TELL_EMAIL_DOMAINS` lists. The deploy sets it. Empty, it is the domains of people who have signed in through the organisation's sign-in, never of a person only added to the People list. An entry with a comma, a second `@` or `<…>` is refused. The list may be empty. A Tell that emails then says email isn't connected.
5. **A test post.** platform-api posts one card in our own fixed words, with no run's data. For Tell posts, it also sends an email when the list has anyone on it. It saves only when the flow answers 2xx within 10 seconds. A 2xx says only that the flow took it, so the result asks the person to look. Each person gets one test post a minute.

What the person sees:

- Hint under each address: "Paste the address from your flow’s first step."
- Hint under Team requests: "Leave empty to use the approval requests channel."
- No host listed yet: "Ask whoever runs the platform to name your Power Automate environment first."
- A bad shape, or a host not listed: "That isn’t your team’s Power Automate flow address."
- Passed: "Sent a test post. Check CODESparks Ops and your inbox."
- Failed: "The flow didn’t take the test post (404). Nothing changed."
- Too soon: "Wait a minute before the next test post."

No error names an address, and a flow's answer is never shown or logged, only its status.

### 4. How it is shown afterwards

Never an address, not even to the person who saved it. The form never fills one back, so a renewal pastes it again. A flow's id is not the secret, so its last 4 characters tell flows apart.

- Each row: "Connected by Carol, today 10:02. Flow …a1b2, posting in CODESparks Ops." Tell posts also shows the list in full, since anyone signed in may see it, as today.
- A saved address the platform can't open: "Can’t open the saved address. Paste it again."
- The deploy approval page names the Tell's place the same way: "Teams, through flow …a1b2".
- With no flow, the page says: "Teams isn’t connected. Once it is, posts go out with no new approval."
- Once a first flow is connected after the deploy, the deploy card says: "Teams, through flow …a1b2, connected by Carol on 12 Dec, after this deploy."

### 5. Only a different Tell flow pauses workflows

The Tell flow is where every live workflow's findings go. If one Operator could point it at a flow of their own, every deployed workflow would send what it reads to a place no Approver saw. DG15 guards exactly that for a system's address, so a different Tell flow pauses. Connecting the first flow and disconnecting don't. The first posts where the Approver already saw named, and was told so, and the second only stops posts.

- **Connecting the first flow pauses nothing.** Posts go to the channel the deploy approval page named, and the page told the Approver they would go through the first flow connected (section 4).
- **Disconnect pauses nothing.** Tells then send nothing, and each run says "Teams isn’t connected, so nothing was posted."
- **A different flow pauses.** Each live workflow with a Tell that goes by another flow is paused, and only Deploy to live turns it back on, with an Approver while the approval switch is on (ADR 0061, DG15). A run of a paused workflow stops at its first call, as today. Before saving, the row says how many: "This pauses 2 live workflows until each is deployed again."
- **Whoever connected the flow is a party of each deploy it causes,** as a System key's saver is (DG15), so they can't approve it.
- **A renewal pauses nothing.** A new address for the same flow, with a new signature, is a renewal, as for a System key. A renewal must be on a listed host. A move between Microsoft's two forms is a renewal only once the spike shows the id is the same. Until then it is a different flow. Each workflow with a Tell, its deploy card and its run log say "Teams address renewed by Carol, today 10:02."
- **The channel's name and the list pause nothing.** The name only changes words. The list is the team's fixed list under the Tell rule, and section 3's domain rule keeps it inside the listed domains.
- **Read at each send.** A Tell reads the setup when it sends, as our blocks read a System key at each call (DG13). Screens that say whether Teams is connected read it when they draw. Nothing needs a restart. Test runs and practice runs still send nothing.

What changes in the deploy record and the sweep:

- **The record names the flow.** For the Tell's three places, each deploy record keeps a one-way mark of the flow's id, or no flow. Today it keeps the host or "not set up". It never keeps the address.
- **The record keeps what it named.** The record keeps what it named at the deploy, and beside it who connected the first flow and when, with that flow's mark. The save that connects a first flow adds this to each record that names no flow, and the sweep does the same for any record written meanwhile. That pauses nothing.
- **Which flow a record goes by.** The flow it named, or, if it named none, the first flow connected after it.
- **The comparison.** A Tell place counts as moved only when the record goes by a flow, a flow is connected now, and the two differ. The same check serves the sweep, which pauses, and a run's first call, which stops. Every other system keeps today's exact comparison.
- **Disconnect leaves records as they are.** So connecting the same flow again pauses nothing, and connecting a different one pauses the workflows that go by the old one. A workflow deployed while nothing was connected goes by the next flow, as at the first connection.

### 6. A change of the approval or request address pauses nothing

These cards carry no workflow's own output. Each one nudges people to open a page in the app, and its only button opens that page. Nobody can approve from a card, since an Approver decides on the page under their own sign-in. So a new address changes who is nudged and where. It doesn't change what runs, and no workflow pauses.

Approvals already waiting when the approval address changes:

- **The row warns first.** Before saving: "3 approvals are waiting. Their cards stay in the old channel, and nobody is nudged in the new one."
- **They keep waiting in the app,** in Needs you and on their page, and any Approver who may decide still can. Nothing is posted again.
- **Their card stays in the old channel** and still opens the page.
- **Their outcome card goes nowhere,** since the channel that had the request isn't the one in use, and the run's activity says so (ADR 0036). Today a deploy approval's outcome goes to whichever channel is in use. The build makes it follow the same rule.
- **A card not posted yet,** still queued or retrying, goes to the new address.
- **A renewal keeps outcomes going.** A channel is known by its flow's mark, not by its full address as today, so a new signature for the same flow is the same channel.
- **Teams health starts again.** On Settings, a different flow shows "Not checked yet" until its first post.

Moving from the practice copy to real Teams, or back, is a change of address under the same rules. The practice copy shows Tell posts only while it also takes approval cards, as today.

### 7. The deploy's settings keep working

- A value saved on Settings wins over `TEAMS_WEBHOOK_URL`, `TEAMS_REQUESTS_WEBHOOK_URL`, `TEAMS_TELL_WEBHOOK_URL`, `TELL_EMAIL_TO` and `TEAMS_CHANNEL`, as an Operator's System key wins over one Key Vault gives.
- Until someone saves one, the deploy's value is used, and the row says "Set in the platform’s settings." An Operator can replace it there.
- Disconnect keeps an empty value, which also wins, so a removed address never comes back from the deploy's settings at the next restart.
- A saved value the platform can't open, such as after `SETTINGS_ENCRYPTION_KEY` changed, counts as not connected, and the row says to paste it again. It never falls back to the deploy's value.
- Terraform, the deploy workflow and `make-env.sh` keep every variable, as a starting value only. They gain `TEAMS_FLOW_HOSTS` and `TELL_EMAIL_DOMAINS`.

**Upgrade.** At the first start:

- Records keep what they named. One whose Tell places name "not set up" names no flow, and one that names a host keeps it. Beside each, the flow in use then, if any, is kept as the first flow, connected at the upgrade. Nothing pauses at the upgrade.
- A workflow the sweep already paused because a Tell flow was set stays paused until Deploy to live, as DG13's upgrade keeps a workflow off for a change.
- A card posted before the upgrade is known by its full address. The first start counts that as the current flow's, so its outcome still posts.
- Don't change any Teams address in the same restart.

### 8. What the log keeps

The settings history, under Systems, with who and when, and never an address:

- "Carol connected Tell posts through flow …a1b2, in CODESparks Ops."
- "Carol changed Tell posts from flow …a1b2 to …c3d4. 2 workflows paused."
- "Carol renewed the address of flow …a1b2."
- "Carol changed the email list. Added: ana@ncs.com.sg. Removed: bo@ncs.com.sg."
- "Carol changed approval requests from flow …e5f6 to …g7h8. 3 approvals were waiting."
- "Carol disconnected Tell posts."

The Teams save has its own refusal and history path. It never reuses the System key's, which keeps addresses. The address field's type is a secret, so a refused body never echoes it. A refused save is logged with who and why, never the address. Each pause is in the workflow's moves, as DG15 records it.

### 9. DevNet

Inside DevNet, platform-api must reach each flow's host.

- If DevNet reaches the internet only through a proxy, the vetted transport can't use one yet (ADR 0022). That waits for NCS's answer to question 5 in `docs/design/devnet-move.md`.
- `TEAMS_FLOW_HOSTS` lets DevNet name NCS's environment, or a relay NCS runs, with no code change, as that note's "every outside address is a setting" asks.
- Power Automate can limit who may start a flow to people in the tenant. A post then needs a sign-in, which the platform doesn't send. A Teams bot or Microsoft Graph needs one too. Each is a new adapter behind the same senders, with an ADR of its own, and the card stays one card.

## What this amends

- **ADR 0026.** The Tell rule's fixed recipients are the ones on Settings, Teams posts.
- **ADR 0036.** The approval address moves to Settings. A channel is known by its flow's mark. A deploy approval's outcome follows the rule that it goes only to the channel that had the request.
- **ADR 0038.** The team requests address moves to Settings, and still falls back to the approval requests channel.
- **ADR 0061, DG15.** For the Tell's places, only a different flow is a move. The first flow and Disconnect aren't. Whoever connects a different flow is a party of the deploys it causes, as a System key's saver is.

## Risks

- **The platform now holds three bearer secrets.** Anyone with an address can post any card in its channel as the flow's owner. With the Tell address, they can also email anyone from the owner's mailbox. Example: someone who has the database and `SETTINGS_ENCRYPTION_KEY` opens the Tell address, then emails staff a fake "reset your password" message from a real internal mailbox. Guards that hold: the addresses are sealed, never shown, never logged (httpx logs only warnings), never echoed by a refused save, and never in n8n. If one leaks, the owner turns its flow off and an Operator connects a new one. For the Tell, that pauses the workflows that tell. The setup guide should add a condition in the Tell flow that emails only the team's domain, which no platform check can enforce.
- **Inside the listed environment, an Operator can still make a flow that sends on to anywhere the tenant's data policies allow.** The host list stops a flow in another tenant, not a flow in the team's own environment that forwards what it gets. A listed `logic.azure.com` host is shared by other tenants in its region, so a flow of any of theirs on it passes too.
- **A workflow deployed before Teams was connected goes by whichever flow connects first.** Example: Carol deploys a stale-tickets workflow while Teams isn't connected. Bob approves it, and the page tells him its posts will go through whichever flow an Operator connects first. Later Carol connects a flow in the team's environment that forwards to her, and the findings go there with no pause. Guards: Bob was told, the deploy card names Carol and when, the history names her, and the flow must be on a listed host. A later different flow pauses it.
- **Disconnect, then the same flow again, gets no new look.** That is by design, since it is the flow the workflow goes by.
- **One Operator can redirect every notice.** With the approval switch off, the Operator who connects a different Tell flow can press Deploy to live again for each paused workflow, and nobody else looks. The settings history names them, after the fact. With the switch on, an Approver who isn't that Operator sees each workflow again.
- **One Operator can redirect approval cards.** Example: Carol points approval requests at a flow she owns in the team's environment. Cards, with what each run would write and what the agents found, go there, and the team's channel gets no nudge. Guards: no card can approve, every request still shows in Needs you and on its page, the row warns when approvals are waiting, and the history names Carol.
- **A list change pauses nothing.** An Operator can add an address, and every workflow that emails sends its findings there too. `TELL_EMAIL_DOMAINS` keeps it inside the listed domains, which may be the whole organisation, not the team. The history names who added it.
- **A 2xx doesn't prove a post.** A Tell flow with no email step takes the body and drops the email, and the run still says it emailed. Only the test post, and a person looking, catch that.
- **A flow belongs to a person.** If its owner's account is closed, the flow's Teams and Outlook steps stop, and each post fails. The guide says to have a shared account own it.
- **Microsoft changes its addresses.** It announced a move of these addresses in 2025. A new form is refused until the shape check learns it. A move between the two forms counts as a different flow until a spike shows the id is the same, so it pauses the workflows that tell. A flow already saved keeps working until Microsoft retires its old address.
- **A test post goes to a real channel.** A pasted address of another flow in the team's environment posts our test there. It holds only our fixed words, and each person gets one a minute.

## Considered options

- **Keep the deploy's settings and a restart (today).** Safe and simple. But a technical person must do it, against the sponsor's wish.
- **System key rows on Settings, Systems.** One store for every key. But each becomes an n8n credential, and these addresses must never reach n8n (section 1). Their history keeps addresses, too.
- **Key Vault secrets that platform-api writes itself.** Its identity would need Key Vault Secrets Officer, and it works only on Azure. ADR 0022 declined it, and ADR 0061 left it as an infrastructure change for the team lead.
- **Any https address that passes DG-NET,** as a System key's address. More freedom, such as a Slack webhook or a team's own relay. But the bodies are shaped for Power Automate, and a pasted link to any server would get run data. `TEAMS_FLOW_HOSTS` gives DevNet the freedom it needs.
- **Host endings, such as `environment.api.powerplatform.com`, as a default.** Nothing to set at deploy. But every Power Automate and Logic Apps customer shares them, so a flow in any tenant would pass, with the same result as any https address.
- **The People list's domains for the email list.** No setting to make. But any Operator adds a person at any domain with no approval, which would open that domain.
- **Any change of the Tell flow pauses (today's code).** One rule, and every new flow gets a look. But connecting Teams the first time would pause every workflow that tells, though its posts go where the Approver saw named, and Disconnect would pause workflows that then send nothing.
- **Nothing pauses, since a Tell is a notice.** The lightest. But one Operator alone could send every deployed workflow's findings to a flow they own.
- **An Approver confirms a new flow,** as a new AI model address (ADR 0022). No workflow would pause. But it is a second gate beside Deploy to live, which ADR 0061 made the only one. The pause sends the same look through that gate.
- **A change of the approval address pauses workflows, or needs an Approver.** No workflow's output goes there, and nothing can be approved from a card, so it would add a gate and guard nothing that runs.
- **The list typed into the Tell flow, not the platform.** A leaked address could then email only that list. But changing the list would mean editing the flow, and Settings couldn't show who is on it.

## Consequences

- **The sketch comes first.** The card, its rows and the words in sections 3 to 6 go into the chat-first sketch before the build.
- **The glossary changes.** Tell flow: its address is sealed by the platform and never shown, and an Operator sets it on Settings, Systems. Tell: its recipients are the ones set on Settings. Approval card: its channel is set on Settings.
- **The guides change.** `docs/evidence/tell-flow/README.md` and `infra/README.md` say to paste each address on Settings, to set `TEAMS_FLOW_HOSTS` and `TELL_EMAIL_DOMAINS` at deploy, and keep the other deploy variables as a starting value.
- **A spike first.** It checks whether a flow keeps its id in both of Microsoft's address forms. Until it does, a move between them is a different flow.
- **The senders are read at each post.** Today the approval channel, the request channel, the Tell sender, the practice copy's Tell flag and the workflow report's Teams flags are built once at start. Each reads the setup when it posts or draws.
- **Two names will clash.** The Tell's places and n8n's own Microsoft Teams key are both named Teams in a deploy record. n8n's Teams key can't be added yet, since it needs a sign-in. Once it can, a saved key would replace the Tell's place. They get names of their own before then.

## Tests the build must add

1. **Never shown, logged, echoed or in n8n.** After a save of each address, the API's answers, the settings history, every log line at every level, httpx's included, and n8n's credential list hold no part of it beyond its host. The same holds for a refused save of each kind (bad shape, host not listed, DG-NET, failed test post, too soon, and FastAPI's 422), and for the sender's errors after a save. The sealed value opens only with the key.
2. **Roles.** An Operator saves. An Approver who isn't an Operator, someone signed out, and an Operator who lost the role during the test post are refused, and nothing changes.
3. **Shape and hosts.** Both Microsoft forms on a listed host pass. Refused: an empty `TEAMS_FLOW_HOSTS`, a real-shaped address on another environment's host, `http`, a host that only contains a listed one (`<listed host>.example.org`, `x<listed host>`), a user name, another port, a path that doesn't match a form in full, no `sig`, a Teams channel link, `https://<listed host>/workflows/aaaa/triggers/../../bbbb/triggers/manual/paths/invoke?…`, its `%2e%2e` form, `https://evil.example\@<listed host>/…`, and a trailing dot on the host. An upper-case host is judged as the client reads it.
4. **DG-NET.** A listed name that resolves to a platform address or a metadata address is refused at save. A post to a name that resolves there after the save sends nothing and fails. A 3xx is a failed test and is never followed.
5. **The test post.** It holds our fixed words only, with an email only for Tell posts with a list. A non-2xx, a timeout or a refused connection saves nothing and pauses nothing. The flow's answer appears nowhere. A second test post by the same person within a minute is refused and posts nothing.
6. **The list.** Its shape as today. Only `TELL_EMAIL_DOMAINS`' domains pass, or, while it is empty, the domains of people who signed in. Adding a person at a new domain doesn't open that domain. An entry with a comma, a second `@` or `<…>` is refused. An empty list makes an email Tell say email isn't connected.
7. **Precedence.** For each address, the deploy's value alone is used and shown as set in the platform's settings. A save wins over it, and so does Disconnect, after a restart too. A saved value that can't be opened counts as not connected, says to paste it again, and never falls back to the deploy's value. With neither, the practice copy works as today, and team requests fall back to the approval requests channel.
8. **Tell pauses.** The first flow pauses nothing, and each record that named none keeps that, with the first flow, who and when beside it. Disconnect pauses nothing and leaves records as they are. The same flow again pauses nothing. A different flow pauses each live workflow that goes by another flow, and no other. A workflow deployed while nothing was connected goes by the next flow without pausing. A paused workflow's run stops at its first call, and Deploy to live again names the new flow, waiting for an Approver while the switch is on. The person who connected the flow is refused on every decision route for those deploys. The address in test 3 with `..` is never a renewal, and a move between Microsoft's two forms is a different flow. A renewal, a new channel name and a list change pause nothing, and a renewal's words show on the deploy card, the workflow and the run log. The count the row shows matches what the save pauses. The approval page's words with no flow, and the deploy card's words after a first flow, are those of section 4.
9. **Approval and request changes.** A change pauses nothing. The row's warning counts the approvals waiting. A waiting request stays decidable on its page and in Needs you. Its outcome isn't posted to the new channel, for a run approval and a deploy approval alike. A card not posted yet goes to the new address. A renewal of the same flow keeps outcomes going.
10. **Upgrade.** Records keep what they named, with the flow in use beside them. Nothing pauses. A workflow already paused for its Tell place stays paused. A card posted before the upgrade still gets its outcome.
11. **No restart.** A post after a save goes to the new address. The workflow report, the deploy approval page, the run page and Teams health follow the setup now. Test runs and practice runs still send nothing.
12. **Two saves at once** leave one whole setup, and the history and the pauses match it.
13. **The Portal.** Every address field is write-only and never filled back. An Approver who isn't an Operator sees the card with no dead button (principle 9). The words are those of sections 3 to 6.

## Decided on 6 Dec 2026

The team lead answered the open questions:

1. Only a different Tell flow pauses the workflows that tell. Connecting the first flow and Disconnect pause nothing.
2. The email list takes only addresses at domains people on the People list sign in with, and a change pauses nothing.
3. Addresses must be on the hosts a setting lists, Microsoft's two by default. The setting is `TEAMS_FLOW_HOSTS`, since it now covers all three addresses.
4. Every save sends a test post and saves only if the flow takes it.
5. All three Teams addresses move to Settings now: approval requests, team requests and Tell posts. A change of the approval or request address pauses nothing.

After the Fable safety review, the same day, the team lead took each of its fixes:

6. `TEAMS_FLOW_HOSTS` holds whole host names, matched exactly, set by the deploy to the team's own environment, with no default. A save is refused while it is empty. This replaces answer 3's default.
7. An address is checked, sealed and marked as the sending client reads it, with a path that matches a form in full and no dot segments, `%`, `\` or `//` parts.
8. `TELL_EMAIL_DOMAINS`, a deploy setting, decides which domains the list may hold. This replaces answer 2's People-list rule.
9. Whoever connects a different Tell flow is a party of the redeploys it causes.
10. Each record keeps its original Tell place, with who connected the first flow and when beside it. The deploy approval page tells the Approver that a Tell with Teams not connected will post through the first flow connected, with no new approval.
11. The Teams save has its own path and a secret field type, and a refused save never echoes the address.
12. A sealed value that can't be opened never falls back to the deploy's value. A move between Microsoft's two forms is a different flow until a spike shows the id is the same. The row warns before the approval address moves while approvals wait. Test posts are limited to one per person a minute.

Amended on 6 Dec 2026, decided by the team lead: every real flow address carries Microsoft's own query part `sp=%2Ftriggers%2Fmanual%2Frun`, so the query may hold exactly that part, once, and no other `%`. The path stays fully strict, with no `%` anywhere in it. This narrows section 3, step 1's "no `%` anywhere".

## Checked in code

- The Tell sender posts one body with the list in `emailTo`, with its own client, no redirects, a 10 second timeout and no vetted transport: `platform-api/src/platform_api/orchestration/tell.py:196-207`, `392-422` (client at `402`).
- Settings read once at start: `platform-api/src/platform_api/settings.py:190-197`, `584`, `600-604`. Today's checks, https only for an address, email shape for the list, and a Tell flow needs a list: `settings.py:302-323`.
- Senders built once at start: approval channel `platform-api/src/platform_api/wiring.py:717-725`, request channel `711-714`, Tell sender and practice flag `728-742`, practice copy `850-851`, deploy approvals on the same channel `1036-1037`, workflow report flags `982-983`, `1061-1062`.
- The approval webhook adapter: posts every card to one address, no redirects (httpx default), no vetted transport, can't edit a card so posts a second outcome card: `platform-api/src/platform_api/orchestration/teams.py:650-697`.
- Every real card's only button opens the app: `teams.py:297`, `380`, `413`; `platform-api/src/platform_api/orchestration/team_request_card.py:56`. The request card holds no person's words and falls back to the approval channel: `team_request_card.py:1-7`, `60-83`.
- An approval card holds what would be written and what the agents found: `teams.py:288-298`; `platform-api/src/platform_api/orchestration/dispatch.py:179-193`.
- A channel's identity is a hash of the full address: `dispatch.py:227-229`; `teams.py:663`. A run approval's outcome goes only to the channel that had the request, else the activity says so: `platform-api/src/platform_api/orchestration/service.py:1830-1860`. A deploy approval's outcome goes to the channel in use, with no identity check: `platform-api/src/platform_api/orchestration/deploy_approvals.py:493-500`, `600-616`.
- Teams health is kept per identity: `platform-api/src/platform_api/orchestration/connections.py:625-660`.
- The Tell's places at the flow's host or "not set up": `wiring.py:557-562`, `614-616`. A System key's row replaces a place of the same name: `wiring.py:601-605`.
- A deploy record names each system's place from the held places: `platform-api/src/platform_api/builder/deploys.py:873-891`. Exact comparison, for moved places and a run's first call: `deploys.py:1414-1436`. The sweep pauses on any moved place: `platform-api/src/platform_api/builder/sweep.py:445-452`.
- A redeploy's parties are the version's authors, the presser and the savers of the System keys that moved, read from System key rows only: `platform-api/src/platform_api/builder/redeploys.py:318-326`.
- httpx 0.28.1, as platform-api has it, reads `https://Host.Example./workflows/aaaa/triggers/../../bbbb/triggers/manual/paths/invoke` as host `host.example.` and path `/workflows/bbbb/triggers/manual/paths/invoke`: folded dots, lower case, the trailing dot kept (run on 6 Dec 2026).
- FastAPI's 422 sends the input back unless it can't be encoded: `platform-api/src/platform_api/body_guard.py:156-175`.
- Any Operator adds a person, and the email is checked only for its shape: `platform-api/src/platform_api/orchestration/people_http.py:88-93`; `platform-api/src/platform_api/orchestration/people.py:123-133`. People rows hold each person's email and bind on first sign-in: `platform-api/src/platform_api/orchestration/people_store.py:45`, `147-155`.
- The workflow report names Teams, email, and Teams and email for a Tell: `platform-api/src/platform_api/builder/workflow_report.py:281-292`, `748-758`.
- A Tell reads the sender's setup when it sends, and test runs send nothing: `platform-api/src/platform_api/orchestration/n8n_call_service.py:1417-1443`, `1478-1486`.
- No mail code anywhere: `git grep -i 'smtp|sendmail|aiosmtplib'` over platform-api, agent-runtime, deploy, infra and the node pack finds nothing. The Tell flow sends the email from its owner's mailbox and takes the list from the body: `docs/evidence/tell-flow/README.md:43`, `46`. The address's `sig=` is the key: same file, `5`.
- System keys: any Operator, roles read at save, refused without `SETTINGS_ENCRYPTION_KEY`, address checked with `named` and `vetted`, failed tries logged without the key: `platform-api/src/platform_api/orchestration/system_keys.py:1-14`, `75-78`, `272-288`, `296-302`, `319-328`.
- Each System key becomes an n8n credential in the platform's project: `platform-api/src/platform_api/orchestration/n8n_credentials.py:281-349`. Sealed by the vault port: `n8n_credentials.py:83-93`. History line per save, with the old and new address: `n8n_credentials.py:335-343`. An Operator's key wins over one the settings give: `n8n_credentials.py:452-458`, `479-497`.
- Sealing for model keys (Fernet) and the last-2-characters hint: `platform-api/src/platform_api/orchestration/model_settings.py:60-79`, `393`.
- The settings history's areas: `platform-api/src/platform_api/orchestration/confirmations.py:21`; migration `platform-api/src/platform_api/migrations/orchestration/versions/0038_system_keys.py:14-21`, `45-47`.
- DG-NET's `vetted` and the vetted transport: `platform-api/src/platform_api/orchestration/platform_addresses.py:169-181`, `209-225`.
- httpx and httpcore log only warnings, process-wide: `platform-api/src/platform_api/app.py:97-100`.
- The API returns the Tell setup, and no Portal screen draws it: `platform-api/src/platform_api/orchestration/settings_http.py:367-390`; `git grep TellSetupOut portal/src` finds only the type, `portal/src/api/types.ts:170`.
- n8n's Microsoft Teams on Settings, Systems needs a sign-in and is named Teams in records: `platform-api/src/platform_api/orchestration/system_catalogue.py:130-131`, `158-160`.
- Team defaults show the channel but can't change it: `platform-api/src/platform_api/builder/team_defaults.py:10-12`.
- The registry keeps "Posts in Teams and emails" not yet, with words that name the Tell flow: `agent-runtime/src/agent_runtime/abilities.py:342-355`.
- Deploy wiring: `deploy/compose.yaml:387-390`, `deploy/make-env.sh:45-46`, `.github/workflows/deploy.yml:82-85`, `infra/envs/dev/main.tf:89-92`, `333`, `480`, `506-507`, `infra/envs/dev/variables.tf:199-226`.
- The Tell rule's "fixed in the Portal's Connections": `docs/adr/0026-every-write-is-checked-when-it-is-made-so-n8n-may-hold-the-wait.md:79`. ADR 0036's outcome rule: `docs/adr/0036-the-approval-request-goes-to-teams-as-an-adaptive-card-that-opens-our-approval-page.md:38`.
- Microsoft's 2025 move of Power Automate HTTP and Teams webhook trigger addresses to `environment.api.powerplatform.com`, with the environment's id in the host and a `/powerautomate/automations/direct/` path, and the option to limit who may start a flow: Microsoft Q&A and Power Platform blog posts from 2025 (web search, 6 Dec 2026). Not checked: whether old `logic.azure.com` flow addresses still work today, and whether a flow's id is the same in both forms. Until a spike shows it is, a move between forms is a different flow.
