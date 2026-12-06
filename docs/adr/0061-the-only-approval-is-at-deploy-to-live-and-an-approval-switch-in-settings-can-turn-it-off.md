---
status: accepted
---

# The only approval is at Deploy to live, and an approval switch in Settings can turn it off

**Accepted on 3 Dec 2026 by the team lead,** with the answers to its open questions folded in. They are listed under "The team lead's answers". The build plan is `docs/design/chat-first/DEPLOY-GATE-PLAN.md`.

**Amended on 3 Dec 2026, before any code,** after a safety review of the build plan. The amendments guard the platform itself and add no approval for people. They say what a deployed version is, keep a chosen Ask an Approver step binding, put each system's address and account in the deploy record, pin every block in a test run, widen the stop list to the rules that guard the platform, and keep deployed blocks away from the platform's own services.

**Amended on 3 Dec 2026, in DG9,** after spike DG-S1 (`docs/evidence/prototypes/p10-system-keys/findings.md`). Section 4 said some keys carry no address of their own, among them the Jira Cloud key. On n8n 2.42.6 that is wrong: the Jira Cloud key's `domain` takes any address, the Microsoft sign-in keys' sign-in and token addresses can be changed, and the Postgres key's `host` is reached outside n8n's SSRF protection. And any key, with or without an address, can be sent to another host by an HTTP Request block, unless its allowed domains are set. Section 4 now says what the platform does about each.

**Amended on 4 Dec 2026, in DG10,** after the security review of the checker. An address a block calls is read as written, never worked out as JavaScript. Written out, it stops when it is one of the platform's own. Written as an expression, it is a risk note only when it is one plain reference to earlier data, such as `{{ $json.url }}`: the run's data picks it, and DG-NET's door and n8n's SSRF protection judge it when it runs. Any other expression in an address stops, with words saying to write the address out or take it whole from earlier data. A block the class file can't describe is read for one of the platform's hosts in any of its strings. Section 5's stop for the platform's own addresses works this way. Code builds its addresses as it runs, so no reading of its text can close it: for Code, DG-NET's door and n8n's SSRF protection are the only guard. After the DG10 fix's reviews, a parameter holds an address when one of the address words sits anywhere in its name, once a few benign words such as hourly are left out; a flag is never an address; under the word address alone, a written street or email address passes; and one plain reference may also be to the last response's body or headers, as HTTP Request's next-page address is.

**Amended on 4 Dec 2026, in DG-ASK,** to say how Ask an Approver guards n8n's own blocks, which section 4 says it does. The step asks with nothing proposed when one of n8n's own blocks that could change something comes after its Yes exit, and on Yes the run carries on there. Its Approver count, 1 or 2, and the steps it guards are in the deploy record of the version, read for the block n8n's own record says is running, never from the block's call. A step the record doesn't name stops the run and asks nobody. The Approver sees every item the run brought to the step, in full on the approval page, and Yes passes on exactly those items to the blocks right after its Yes exit, under a mac that covers them. A step with more than the page can show in full stops the run, saying how much. With a proposal, the request's digest is still the proposal's, so section 4's binding of a write to its approved request is unchanged. With none, the digest covers the steps the step guards and the items, which are kept with the request once and never change.

**Amended again on 4 Dec 2026, after the Fable review of DG-ASK,** to claim only what the code guarantees.

- Nothing on the approval page is hidden. An item with anything shaped like a key, in a value or a field's name at any depth, or with broken text, stops the run at the ask in plain words, as too much to show does. No such item is kept.
- Yes guarantees the items only at its exit. A later step acts on them as they are only when nothing between changes them and it reads no other data. Two checks cover that. The checker stops a version where a block after a Yes exit reads a block from before the step, by `$('Block')`, `$node`, `$items`, a name built at run time, `$evaluateExpression` or saved workflow data. A block that can change the items between the step and one of n8n's changes, such as Edit Fields, Filter or Merge, is one of the Approver's next steps. The checker reads expressions as they are written, so it can't follow everything a Code block reaches. A Code block after the step is always one of the next steps, as one that could change data.
- Two different Approvers come only from one step set to 2. Two steps of 1 in a row are two requests, and one Approver may decide both. The drafter sets 2 for a change to who has access.
- A run retried from the start asks again in its new execution, with a request of its own. A test run of a version only tried, which no deploy record names, stops at the step as passed.

**Amended on 4 Dec 2026, in DG13,** after the security reviews of DG13. Our own blocks read a system with the System key it has on Settings, Systems, read at each call, so a deploy record, n8n's key and our reads name one place. A key the platform's settings give n8n is a read identity: for Jira, N8N_KEY_JIRA_ or the practice Jira's browse-only account, never the JIRA_ account approved changes are made with, which only platform-api's write connector holds. So a record names Jira, where reads and n8n's Jira block go, apart from "Jira, for approved changes", where Make the approved changes writes. On a stack with no Jira read key, our reads use that JIRA_ account inside platform-api, where they always ran, and the record names that account for Jira. It never reaches n8n or an agent. The agents read GitHub through platform-api, each card only the repositories it names. Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read.

**Amended on 4 Dec 2026, in DG15,** to say how section 4's "only Deploy to live turns it back on" works for a workflow a changed system paused. Deploy to live again moves nothing. It checks that n8n's copy of the version in use, read by its version id, has the run digest of the record, and describes the version again with the address and account each system has now, so its record names those. With the switch on, an Approver who is neither the person who pressed nor an author of the version approves. The real test run then runs it, though the workflow is still marked, for this deploy only, and the turn on clears the mark. While it goes, the sweep leaves the workflow alone, since the record that counts until it reaches on still names the places that moved. A version may so hold more than one record. The newest one that counts is the one a run's first call reads (builder 0047). Put back stays refused for such a workflow, since it writes back a record that names the old places.

**Amended on 4 Dec 2026, after walk 7 (W9b, W9e and their Fable review),** for a workflow none of our blocks is in, such as one built of n8n's own blocks behind Start from the Portal. No first call checks its version, so before the fix a Run now or a start again could run a version no record names, until the drift sweep turned it off. Now the platform checks the version n8n runs live against the deploy record before it sends any start, and refuses on a mismatch. The sweep links each such run to its execution by the start's own nonce, judged by n8n's own start time, and checks the version again there. An execution the link refuses is stopped in n8n, so the platform's n8n key now also holds `execution:stop`. It is used only on executions the platform refused, and each stop is logged. A version n8n's own trigger starts, such as a Schedule Trigger in an edited version, still runs until the drift sweep turns it off, within about a minute, as section 4 says. A signed start that someone captured and replays after its execution used it is still open, since Start from the Portal keeps no used nonces.

**Amended on 5 Dec 2026, after walk 9 (W11b), approved by the team lead on 6 Dec 2026,** for an Ask an Approver step with nothing before it that proposes a change. Until now, with nothing proposed, a step asked only when one of n8n's own blocks that could change something came after its Yes exit, and otherwise left by Nothing to change. So a step with only n8n's data blocks after it, such as Edit Fields, asked nobody, the steps after its Yes exit never ran, and every page said each run waits for its Approvers. Now:

- A step that every path reaches through one of our blocks that adds to a run's proposal, Propose a change or an Agent block, works as before. A run that proposed nothing leaves it by Nothing to change, unless one of n8n's own changes comes after its Yes exit. That is the release check with no new release.
- Any other step asks about the items it holds on each run, as the amendment for DG-ASK says for a step with nothing proposed: the request binds the items and the steps it guards, Yes carries the run on with those items, and No leaves by the No exit. Its Approvers come one after the other, and none of them is a party to the run.
- The deploy record keeps, for each step, whether a proposal comes before it, read from the version's document when the record is written, never worked out at run time. A record that doesn't say asks. Builder 0050 makes the deploys' worker work out again the steps of each record written before, and until it has, a run that reaches one of those steps stops there.
- A test run still stops at the step and asks nobody. The approval switch covers only Deploy to live, so the step asks whether it is on or off.
- The practice case "Approver says no" passes for such a step only when the run leaves it by No.

**Amended on 6 Dec 2026, after W16c, decided by the team lead,** so an Operator can test-run a draft again after its deploy's test run failed. Until now a draft's version counted in the version check only while a deploy tested it. So a Test run pressed after that stopped at its first call, and W16c took the button away. Now a draft's version also counts for one test run an Operator starts, bound to that run. It is still a test run: it writes nothing, posts nothing and asks nobody, and it never makes the version deployed.

- **Which drafts.** A new workflow's draft, whether drafted, built in the sandbox or laid out by the Planner, whose newest deploy moved it into the platform's n8n and ended because its test run didn't pass. It counts only while the draft is still the version that deploy moved: the same run digest, and n8n still holds that n8n version with the settings the deploy recorded and the pins the platform put on. A change's version and a fix's version are not covered. Their test run tried a version beside the one in use, and their next step stays Fix it for me (ADR 0055, amended 6 Dec 2026) or a sandbox copy.
- **Who presses.** Any Operator, with Test run on the draft's page or Do a test run again on a stopped test run of the draft. An Approver starts no runs, as before.
- **One at a time.** A press is refused while a test run of the workflow is waiting or working, its deploy's own included, and while a deploy of it is on its way.
- **How long a draft may be test-run.** Until the first of these happens: someone presses Deploy to live on it, the draft gets a new revision, it is deleted, a system the failed deploy's record names changes its address or account, approval was off at that deploy's press and an Approver has turned it on since, or 7 days pass after its test run failed. After that, only Deploy to live tests it, and its page says so.
- **How each test run is bound.** Each press makes one record under its own id. The record names the draft, the failed deploy, the n8n workflow and version that deploy moved, its run digest and settings, the pins the platform checked at the press, who pressed, and the run's id. The run's start item is ours, issued for that run. The first call counts the draft's version only when all of these hold: the start is a test start whose start item names the record's run, its execution runs the record's n8n version with the record's settings, and the run digest the platform stored for that n8n version is the record's. n8n's execution id is linked to the run only after the start item checks out, as today, so it never finds a record. Each later call reads the same record through the run, so a run whose record ended stops at its next call. The record ends when its run ends, however it ends, and never counts again. Do a test run again makes a new record for a new run.
- **Versions tried beside the version in use get the same binding.** A change's or a fix's version counts only for its own deploy's test run, bound to that run's id. Today it counts for any test start, at any time.
- **What the run reads.** Its Ask an Approver steps and its writes are read from the failed deploy's record, as its deploy's test run read them. So it stops at a step as passed and asks nobody.
- **It still writes and posts nothing.** Everything section 4's "Test runs" says still holds. The platform pins every block that isn't ours and isn't known to only read. The start refuses a draft with a block that has no pin, or whose pins changed since the press. The write gateway refuses its writes, a Tell sends nothing, and it starts again only from its first step. Its reads are real, with the keys on Settings, Systems, as its deploy's test run's were. Those are the places the deploy approval page showed.
- **A pass puts nothing live.** The draft stays a draft: "Test run passed. Deploy to live puts it live." Deploy to live works as before. With the switch on it asks an Approver, and it runs its own test run.
- **What still refuses.**
  - Run now and every schedule run of a draft, as before.
  - A test run of a draft no deploy has moved, or whose deploy ended before its test run: "Deploy to live tests this draft first."
  - A press once the draft may no longer be test-run. The reason comes first, then "Deploy to live tests it again.":
    - "It changed since its last test."
    - "A system it uses changed since."
    - "Approval is on now."
    - "Its last test was over 7 days ago."
  - A press while another test run or a deploy is going: "A test run is already going." or "Deploy to live is testing it now."
  - Any test start with no record of its own stops at its first call: "This version isn’t live." So does a live start of the draft, with or without a record.
  - "Only Deploy to live tests a draft…" goes.
- **The next step on a stopped test run of a draft** (W16d, follow-up 1). This covers the deploy's own test run and an Operator's. While the draft may be test-run, the one next step is Do a test run again. Otherwise it is Deploy to live on the workflow's page, with "Open the run to see why. Deploy to live tests it again." Retry is never offered there: a test run starts again only from its first step, and a draft's starts as a new run. Home's card and the run page take the step from the platform's check, the same check the press makes, never from the run's own fields. So the button is never shown dead (principle 9). The draft's page shows Test run only in the same case, as its one primary action, with "Open the run to see why. Test run tries it again."

**Upgrade note for DG13 (builder 0044).** A record from before named one Jira, so the upgrade describes only Jira again, with the places the platform holds at the first start, and keeps every other system as recorded. A workflow that is off for a change keeps its record, and a deploy still waiting for an Approver, or approved and not yet moved, goes no further until someone presses Deploy to live again. So:

- Don't change Jira's settings or any key's settings (`JIRA_`, `N8N_KEY_`) in the same restart as this upgrade. Upgrade first, check that workflows run, then change them, so the change pauses the workflows that use it as usual.
- Before the upgrade, list the keys an Operator added for Jira or GitHub: `SELECT system, address FROM orchestration.system_keys WHERE source = 'operator' AND system IN ('jira', 'github')`. Since DG13 such a row is the key our reads use, and the upgrade describes Jira at its place. Remove each row you don't want, or accept it.
- Upgrade one revision at a time. The worker describes again a record that an older revision wrote with one Jira, but until it does, that record counts as the older revision wrote it.

On 3 Dec 2026 the team lead decided:

- Operators get complete freedom to build any workflow they want, as creative as they like, with no limits. The app's AI helps them.
- The only approval gate is one final approval when a workflow is deployed to the real environment, which means moved from the sandbox n8n to the platform's n8n.
- An approval switch in Settings. On, the deploy needs an Approver's approval. Off, nothing needs approval at all.

The switch is on by default. Only an Approver can turn it off, and one Approver is enough. Turning it off is logged, and a banner says approval is off. An Approver never approves their own deploy.

This changes the approval gate and the safety checker, so `AGENTS.md` asks for an ADR. It also changes rules that came from the sponsor. The team lead decided that the sponsor's requirements must not limit what the app can do. Each becomes an option a team can choose: the approval switch, and the Ask an Approver step inside a workflow. The paragraph for the sponsor at the end says how to keep them.

## The decision in one paragraph

A workflow is built in the sandbox n8n, with any block n8n loads and only practice keys. Pressing **Deploy to live** moves one version to the platform's n8n, where it runs with real keys, runs the real test, and turns it on. With the **approval switch** on, Deploy to live waits for one Approver who is not a party to approve that exact version. With it off, the version goes live when the Operator presses the button. After that, a run waits for nobody, unless the workflow has an Ask an Approver step. The safety checker no longer refuses. It explains what a workflow reads, what it changes and what looks risky, and the Approver reads that before deciding. What protects the platform stays: only a deployed version runs in the real environment, real keys never go into the sandbox, and every action is logged with who did it.

## Context

Before this ADR a person met three kinds of approval and several refusals:

- **An approval on each run.** Code put Ask for approval before every write by our blocks (`add_yes`), and the write gateway refused a write that no Approver approved (ADR 0026).
- **A set-up approval with ticked flags.** A drafted workflow went to the platform's n8n only after an Approver ticked each flag and wrote why (ADR 0051, sections 2 and 3, and ADR 0058, decision 4). A workflow that changed someone's access needed two Approvers at set-up.
- **Refusals while building.** The class file turned unknown operations `off` (ADR 0045). The drafter sent back a native Jira or Confluence write (ADR 0051, exception 7). The sandbox editor showed HTTP Request, Code and Jira as off. A Systems row listed "Not available yet" actions.

The sponsor built a Confluence to Teams n8n workflow himself in a few hours on 14 Nov. The team lead wants the platform to be at least that free, with the AI's help and one clear check at go-live.

## Decision

### 1. Deploy to live is the only approval gate

- **What it does.** Deploy to live moves one version from the sandbox n8n to the platform's n8n as ADR 0058, decision 4, says. Platform-api creates it there, puts the real keys on its blocks, reads it back and compares its digest. Then it runs the real test run, which writes nothing, and turns the workflow on if the test passes. If the test fails, the workflow stays off with the reason, as a failed Turn on did (ADR 0053, item 1). One press takes a version from the sandbox to on.
- **What goes through it.** A drafted workflow, a workflow built in the sandbox, a Planner layout, a change to a live workflow (ADR 0058, decision 5), and a fix (ADR 0055). One rule covers every way a version goes live. The Planner's set-up card has Deploy to live in place of Turn on.
- **What doesn't.** ADR 0058's point 4 list stays as it is: Pause, Resume, Turn off, Undo, Roll back to a version that was deployed, Put back, Save schedule, restores and bootstrap. Each puts back a version that was deployed before, or changes no step. A point 4 path that makes a new version from a deployed one, such as Save schedule, records which version it came from and may change only what that path changes (section 4).
- **What can't be deployed.** A version with a stop from section 5, such as a setting still needed or a block that can't run on this platform, and a version the sandbox refused. Each card says why, in place of the button (principle 9).

### 2. The approval switch

- **On** (the default). Deploy to live sends a deploy approval request to Teams and to Needs you. Any Approver who is not a party may decide it. One Approver decides. The approval is bound to the version's digest, as the set-up approval was, and it expires as ADR 0024 says.
- **The parties** are everyone who described, changed or answered a question on that version, and the person who pressed Deploy to live. For a change to a live workflow, whoever made the change. For a fix, the person who asked for it. None of them may approve.
- **Off.** Deploy to live goes live at once. No request goes out, and no Approver is asked.
- **Who may flip it.** Only an Approver, alone. No second Approver confirms it. Turning it off asks to confirm first, in words that say what changes. Turning it on happens at once, because it only adds a check.
- **The log.** The settings history keeps each flip with who and when (ADR 0029). Each deploy records the version's digest, who pressed Deploy to live, and who approved it, or that approval was off at the press.
- **What people see while it is off.** A quiet banner at the top of every screen: "Approval is off. Workflows go live without an Approver." with who turned it off and when. The draft card says it beside Deploy to live. Settings shows the switch and its history. Everyone sees the banner, so nobody mistakes a live workflow for an approved one.
- **What it doesn't change.** A request already waiting when the switch goes off keeps waiting. Nothing deploys by itself. Its author may press Deploy to live again, which withdraws the request and deploys at once. Turning the switch on changes no live version. An Ask an Approver step inside a workflow keeps asking on each run whatever the switch says, because the Operator chose it.

### 3. What the Approver sees

The deploy approval page leads with what the Approver decides on, in code's own words, never a model's:

1. **In short.** When it runs, what it reads and what it changes.
2. **What it reads and changes,** by system and place, with each system's address and account, such as "Changes GitLab at gitlab.codesparks.example, as ops-bot, project codesparks/portal. Closes issues with no activity for 90 days, with the key 'GitLab ops'."
3. **What looks risky.** The checker's notes (section 5), in plain words, with no tick and no reason to write. Each write also says whether it waits for an Approver on each run, or whether some paths skip the Ask an Approver step.
4. **Approve and deploy,** and Decline with a reason from a short list.

Under those sit its settings, what the platform added for you, and the checks that passed. For a change to a live workflow, the page leads with what changed (ADR 0058, decision 5).

The Teams card leads with the same three facts. An Approver who may decide gets **Approve and deploy** and Open in AI Workflow Builder. Everyone else gets Open in AI Workflow Builder only. Approve and deploy posts the same decision as the page, bound to the same digest, so the same rules decide, as the practice panel's Approve has done since 26 Nov 2026 (ADR 0036). Declining needs a reason, so it happens on the page.

### 4. How writes run once a version is deployed

No write waits for an approval on each run, unless the workflow has an Ask an Approver step before it. The check is on the version instead. Each run starts with our Record the run block or another of our blocks (ADR 0051, amended 3 Dec 2026), whose first call links the run and checks that n8n runs a deployed version. A run of any other version stops there.

- **What a deployed version is.** A version is deployed when its run digest matches one of its workflow's deploy records, and each system the record names still has the address and account the record names. Deploy to live writes a record. So does each point 4 path that makes a new version from a deployed one, such as Save schedule, naming itself and the record it came from, and only for the change that path may make. Nothing else makes a version deployed. A stored version, one the checker re-grades, and one tried beside the live version for its test run are not deployed.
- **Real keys stay in the platform.** An Operator adds a system's key on Settings, Systems, with no approval. It goes to Key Vault, and the platform creates its credential in its own n8n project, never in the sandbox. Key Vault is reached through a port. Today's adapter seals the key in the platform's database under `SETTINGS_ENCRYPTION_KEY`, which Key Vault holds, as an AI model key is sealed (ADR 0022), because the apps read Key Vault only through their settings and call no Key Vault SDK. An adapter that writes each key to Key Vault itself needs the app's identity to hold Key Vault Secrets Officer, an infrastructure change for the team lead. A deploy puts it on the blocks of the version it moves. n8n lets any workflow in that project use any key there (spike P8, Q5), so the guard is that only a deployed version runs there. There is one kind of key, since ADR 0051's write keys become the keys on Systems.
- **A changed system pauses its live workflows.** Each deploy record keeps the address and account of each system the version uses, and the deploy approval page shows them. A change to the address or account of a system that a deployed version uses pauses that workflow, and only Deploy to live turns it back on, with an Approver while the switch is on. This guards the platform, not a person's work, so with the switch off the Operator just deploys again. A renewed key for the same address and account changes nothing. On 4 Dec 2026, after the Fable review of DG9, the team lead kept that: freedom, with no extra gate. A renewal pauses nothing, but each workflow that uses the system, its deploy card and its run log say "Key renewed by <name>, <when>", and the settings history keeps the old and new address.
- **Every key reaches only its own system.** n8n lets an HTTP Request block use any key of a type it can take, and send it to any host n8n reaches (spike DG-S1, Q6). So the platform sets each key's "Allowed HTTP Request Domains" to its system's own host, and a key changed in n8n is deleted and made anew by the credential sweep. The platform also sets the sign-in token, n8n's insecure switches and the Microsoft sign-in addresses itself, and never draws them on the form.
- **Where each key's address lives.** Some n8n keys hold an address a person types: Jira Cloud's `domain`, GitLab's and GitHub's server, ServiceNow's and Zendesk's subdomain, Datadog's and Sentry's address, and Postgres's host. Others hold none, and n8n's blocks call one fixed host, such as Slack, Notion, Airtable, PagerDuty, HubSpot, Linear, Asana and Trello. The findings' table gives each of the 21 systems. Settings, Systems refuses an address that is the platform's own, read as written and as it resolves, before n8n tests the key. For Postgres, which n8n reaches outside its SSRF protection, the key holds the address the platform checked, not the name. Until the write proxy is built, n8n holds every system's real key, and the drift check turns off a version whose run digest differs from the deployed one within a minute. Nobody has an account in the platform's n8n (ADR 0058), so that minute is open only to someone with the platform's own n8n login.
- **Systems that sign in.** Microsoft Teams, Outlook, Google Sheets, Salesforce and Confluence sign in through a provider's app, and n8n sends the sign-in back to its own address. They show on Settings, Systems as needing setup, with no form, until the platform holds each provider's app in Key Vault and relays n8n's sign-in callback with the owner session (spike DG-S1, Q4). `N8N_SKIP_AUTH_ON_OAUTH_CALLBACK` is never set. n8n moves a sign-in key's changed time at each token refresh, so the credential sweep's rule for those keys changes with them, to the fields the platform set and the account the sign-in names (spike DG-S1, Q5).
- **The write proxy, when it is built.** Once it is built, the key in n8n for a system whose address a person types points at the write proxy of ADR 0045, option C. Its secret is a run token. Our API issues the token at the run's first call, only for a run of a deployed version, and it ends with the run. The proxy checks "this run is of a deployed version", then forwards the request with the real key from Key Vault and logs it with the run, so the real key no longer sits in n8n for those systems. The proxy checks no approval for each write, and needs no field map. Its list of systems starts from the findings' table.
- **Our own blocks.** Propose a change and Make the approved changes still write to Jira and Confluence through the write gateway, with its subject key, so a rerun never makes the same ticket twice, and with the practice Jira rule (ADR 0041). The gateway checks that the run is of a deployed version. At deploy, code records for each of our writes whether an Ask an Approver step stands before it on every path. For a write recorded so, the gateway requires an approved request exactly as ADR 0026 says, whatever path the run took. A request that a write's proposal has is checked the same way. For one of n8n's own write blocks, n8n follows the graph the digest binds, and our Ask stops the run when it gets no Yes, because none of our steps may be set to go on (section 5).
- **No block reaches the platform's own services.** n8n's SSRF protection (ADR 0059, amended 3 Dec 2026) refuses loopback, link-local, metadata and private addresses, and lets through by name only the host our blocks call. That host answers only our blocks' routes, never a person's. A private DevNet system is let through by its name once the team names it.
- **Our Read block reads what the key can reach.** The allowed Jira projects and Confluence pages no longer limit it at run time. The key on Systems decides. Which places a workflow reads is in its workflow report and on the deploy approval page.
- **Ask an Approver, when a workflow has it.** It works as Ask for approval did: named Approvers (ADR 0024), never the run's own parties, two Approvers one after the other when the step asks for two, the digest of what will be written, expiry, and our own request ID. It is the only way a workflow gets two Approvers, and the access review uses it that way. Code never adds it on its own. Whether the Planner laid it out, the drafter offered it or the person's words asked for it, the Operator keeps it or removes it.
- **Test runs** still write nothing and post nothing. Code pins the output of every block that isn't ours and isn't known to only read, HTTP Request, Code and n8n's own writes included, and a test run doesn't start while one is unpinned (ADR 0045, amendment 7, widened). The gateway and the proxy refuse a test run.

### 5. The safety checker explains instead of refusing

The checker reads a version and says three things: what it reads, what it changes, and what looks risky.

- **Risk notes.** Every finding that an Approver could accept under ADR 0051 becomes a risk note: a write by one of n8n's own blocks, HTTP Request to any address but the platform's own, Code, a post of words a run read, a Webhook, one of n8n's blocks set to go on past a failure, an operation the class file doesn't name, an address the run's data picks, a write with no Ask an Approver step before it, a write that some paths reach without one, and the like. A note never blocks building, deploying or running.
- **Fixed for you stays.** Code still adds Record the run, Start from the Portal, the team time zone, the error workflow, saved progress, the System keys on n8n's blocks and the pins for test runs, and lists them. Record the run comes before every block that isn't ours, HTTP Request, Code and n8n's data blocks included, because a block before it runs before the platform checks the version. A version that still breaks one of these stops.
- **What still stops a version, and why.** These don't limit what a workflow may do. They guard the platform itself, or name what can't run as written. The build plan's DG10 lists every checker rule with its fate.
  - The seven blocks n8n never loads, which reach n8n's own secrets, disk or host (ADR 0051, amended 17 Nov 2026).
  - The held blocks, until a version's digest covers the workflows it calls, and the n8n block.
  - One of our steps set to go on past a failure, such as Continue On Fail on Record the run or on Ask an Approver. n8n would then run the blocks after it even when the platform says stop, for a paused workflow, another version or a test run.
  - An address of one of the platform's own services, or a cloud metadata address, in a block or on Settings, Systems. Any other address works, a private one on DevNet included.
  - A setting still needed, since a placeholder can't run.
  - Anything shaped like a key in a block, since real keys never go into the sandbox.
  - What our blocks or n8n can't run as written: a version the checker can't read, one nothing starts, a schedule with no time, a block for a system nobody added, a Tell to a place other than the fixed ones, an agent card nobody saved, and a Jira project the team doesn't allow for our writes.
- **The class file** (`node_classes.json`) no longer decides what may run. It labels each operation as a read or a change, for the explanation, and says which ones look risky. An unknown operation is a risk note: "Does something the checker can't describe."
- **Building has no allow list.** Any block n8n loads works in the sandbox, HTTP Request and Code included. The sandbox editor shows no block as off.

### 6. How the AI helps build

- The workflow drafter drafts anything (ADR 0057), with any block n8n loads.
- It never guesses a run time, a project, a channel, an address, an Approver or a key, and asks for each one at a time, as before (ADR 0051, section 5).
- It suggests without refusing. It prefers our blocks for a Jira or Confluence write, because they never make the same ticket twice, and says so on the card. It no longer sends a plan back for a native write.
- When a change alters who can use a system, it offers to add an Ask an Approver step, with two Approvers for the access review. The person decides. When the person's own words ask for approval, the step is in the draft, marked as from their words, and they can remove it.
- The Planner keeps laying out an Ask an Approver step before each write it lays out. Its set-up card shows the step, and the Operator may remove it before Deploy to live. A request for no approval on each run is laid out as asked. The Planner still refuses a request to approve one's own work.
- It explains the draft in code's words, tries it on practice systems (ADR 0054), and drafts fixes (ADR 0055).

### 7. What the log keeps

Every action, with who did it: drafting, each change and answer, Deploy to live, the Approver's decision on the deploy, each flip of the switch in the settings history, each system added or updated and each workflow that change paused, each run with the deployed version and who deployed and approved it, each approval at an Ask an Approver step, and each write the gateway or the proxy made. What one of n8n's own blocks changed with a key n8n holds is in n8n's execution, which the run page shows.

## What this supersedes or amends

Since 3 Dec 2026:

- **ADR 0026.** Its first check at the write gateway, "the proposal was approved under the rules", holds for a write that the deploy recorded with an Ask an Approver step before it on every path, and for a write whose proposal has a request. Otherwise the gateway checks that the run is of a deployed version. "No yes for this run" goes. Its acceptance line "n8n holds no write key" goes for every system until the write proxy is built, and for systems whose address can't be changed after that (section 4). Whose work a run is, one waiting run per workflow, our API's clock, retries, repeated calls, run linking, test runs and the Tell rule stay.
- **ADR 0045.** Its title rule, "a write still needs a yes our API checked", goes. The class file stops being an allow list, and `off` stops meaning "can't run". Option C's token comes from a run's first call, not from Ask's Yes exit, and proves the deployed version, not an approval, so its field map goes. Amendment 1's missing keys for Teams, Outlook and Gmail, and amendments 5 and 11's rule that a key may only read or post, give way to keys on Systems, which may write. Amendment 6's invariant becomes "nothing runs in the platform's n8n but a deployed version, matched by its run digest". Amendment 7's pins cover every block that isn't ours and isn't known to only read, not only notices. Amendment 12's written-out notice words become a risk note. The credential sweep, amendment 4's keys made anew and never changed in place, amendments 8 and 13, and the 25 Nov API key labels stay.
- **ADR 0051.** Section 2's kind "An Approver may accept" becomes risk notes. Ticking each flag with a reason, accepted flags, `unaccepted()` and the override log go. The deploy log replaces the log. Section 3's amended rule ("No write runs without a person's approval: …") is replaced by section 2 above. Two Approvers at set-up for a workflow that changes someone's access goes, with the access marks and the "not access" host list. Section 4's invariant becomes the one above. Exception 7 and the drafter's rule against native Jira and Confluence writes become advice. Exceptions 4 and 6 become questions of a key on Systems. Write keys become Systems keys. Flow step 7, Send for approval, becomes Deploy to live. Step 9's set-up then Turn on becomes section 1's deploy, test and turn on. The rule that our Read block reaches only the team's allowed places goes (section 4). The drafter, the catalogue, the report built by code, the never-guess rule, exceptions 1 to 3 and 5, Record the run, the pins, the digest and the external task runner stay.
- **ADR 0057.** Item 5, "Nothing else changes", no longer keeps the flags or the set-up approval. Its consequence that drafts with n8n's own write blocks wait for step 10 goes: they run once deployed.
- **ADR 0058.** Decision 4, "only an Approver's yes moves a version to the platform's n8n", becomes "only Deploy to live moves a version, and with the switch on it waits for one Approver who is not a party". Its two Approvers for a change to someone's access go. Decision 5's change to a live workflow goes through Deploy to live, still leading with what changed. A point 4 path that makes a new version from a deployed one records which, so the new version counts as deployed (section 4). Everything else stays: the sandbox, practice keys only, no accounts in the platform's n8n, point 4's list, the drift check and Put back.
- **ADR 0059.** Its class rows stay, as labels for the explanation. A block the class file doesn't class no longer needs a flag, because flags go. Its rule that a read calls only a public web address becomes a stop for the platform's own addresses and the metadata addresses (section 5), so a DevNet system on a private address works. n8n's SSRF protection stays as its amendment of 3 Dec 2026 set it, and the one host it lets through by name answers only our blocks' routes (section 4).
- **Also amended.** ADR 0053, item 3, "Nothing is written until an Approver says yes", is replaced by section 2, and item 1's Turn on becomes Deploy to live for every card. ADR 0044's draft that is turned on after its test becomes a Planner layout that goes through Deploy to live. ADR 0055's fix goes live through Deploy to live and follows the switch, with one Approver, and its Turn back on is part of Deploy to live. ADR 0023's two Approvers for an access tool apply inside an Ask an Approver step, when the workflow has one. ADR 0027's rule that Read reaches only the team's allowed places goes for Read. ADR 0036's card gains Approve and deploy for a deploy approval (section 3). ADR 0037's and ADR 0047's refusal to skip a yes narrows to a request to approve one's own work (section 6).

`AGENTS.md`'s product safety rules and principle 6 in `docs/design/ai-native-principles.md` changed with this ADR on 3 Dec 2026. Principle 6 now reads "People approve each deploy to live, unless an Approver turned approval off". Its Never list allows deciding a deploy in Teams. The AI's summary stays help for the reader, never the check.

## Risks

- **Nobody sees what a run writes before it writes.** An approval on each run was the one check on the data itself: a model's odd answer, a bad read, a bug. Now a deployed workflow changes Jira, GitLab or anything else straight away, and a mistake shows only afterwards in the run log. An Ask an Approver step, the test run, practice systems and Pause reduce this. They don't remove it.
- **With the switch off, one Operator decides alone.** They can put HTTP Request, Code or an access change live, and nobody else looks. The log names them, but only after the fact.
- **The access review's two Approvers become a choice.** The sponsor asked for two Approvers, one after the other. The platform asks for them only when the workflow has the step. A workflow that removes people from GitLab can go live with one Approver at deploy, or none with the switch off.
- **One Approver can turn the switch off.** No second person confirms it.
- **Keys n8n holds can be used by any deployed version.** A deployed workflow with HTTP Request can send what it read to any address outside the platform. The deploy approval is the only look at that, and the drift check closes a changed version within a minute, not at once.
- **A key reads for anyone who builds a workflow.** Any Operator can name any Jira project or GitHub repository in a workflow and read it with the team's key on Systems, including places they can't see themselves. The team lead chose that the key decides (answer 5), so no list or per-person check limits it. Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read (DG13).
- **Notes are easier to skip than ticks.** An Approver can approve without reading the risk notes.
- **A deploy can be approved from a Teams card.** The card shows the three facts, not the whole page. The page is one press away, and the card names the risk notes.
- **n8n holds every real key until the write proxy is built.** Settings, Systems offers GitLab and Jira Data Center from the start, and the proxy waits for the team lead's go and for spike P8 to show that an n8n key's secret can be an expression read at run time on 2.42.6. Until then someone with the platform's own n8n login could point such a key at another address, until the credential sweep makes it anew.
- **An address built from parts can't be checked, so it stops.** A workflow that builds an address from a literal and a run's data, such as an item's id in the path, stops until the address is built in an earlier block and taken whole. The checker works out no JavaScript, so it never guesses where such a call goes (4 Dec 2026, DG10).
- **A pin can change between the start's check and n8n's run.** The test run's start reads the draft, checks every block that could write is pinned and holds the run to those pins and that version, then asks n8n to run what it stores. In the milliseconds between, someone with the platform n8n's owner login could take a pin off. That login can already run any workflow by hand with real keys, so the window gives it nothing new, and it is accepted (DG-PIN's review, 4 Dec 2026, DG10).
- **A block a pin can't stop can't be tried.** If the plan's spike finds a kind of block that a pin doesn't stop in a test run, such as an AI Agent's tool, a version with one doesn't pass its test run, so it can't go live.
- **The sponsor's rules become options.** "No write action runs without approval in Teams" and the access review's two Approvers came from the sponsor. A team keeps them by leaving the switch on and adding Ask an Approver, but nothing in the platform makes it do so.

- **A draft that isn't live can read real systems again and again.** Before, a draft read them once, in its deploy's test run, right after an Approver looked. Now any Operator can test-run it for 7 days after that test failed. For example, Bob presses Do a test run again on Carol's draft five times in a day. Each run reads Jira project OPS with the team's key and shows the tickets on its run page, though Bob can't see OPS in Jira. These guards still hold:
  - The draft is exactly the version the Approver approved, or approval was off and still is.
  - One test run goes at a time.
  - Nothing is written or posted.
  - Each press is logged with who pressed.

  The key on Settings, Systems already lets any Operator read what that key reads (DG13).
- **A second way past the first call.** The version check now lets a version that no record makes deployed pass the first call in a second case: a bound draft test run, beside its deploy's test run. A bug in the binding could let another run, or a live run, run the draft. Two examples: matching the record by the n8n version alone, or forgetting that the record counts only for a test start. These guards still hold: a live start never counts a version that no record makes deployed (`counted_for`), a test run writes nothing, and the invariant tests below cover it.
- **The Approver's look gets older.** A draft test run may run up to 7 days after the Approver saw the version. It reads the same places, but the data in them may have changed. It writes nothing, so the risk is in what a run page shows, not in what changes.
- **A pass may be read as approval.** The draft stays a draft. The words say Deploy to live puts it live, and with the switch on that press still asks an Approver.

## Considered options

- **Keep an approval on each run for writes (the old rule).** The safest for data: an Approver sees each change before it happens. But every write waits for a person, people must answer Teams all day, and a workflow is never fully automatic, which is the opposite of the team lead's request.
- **Approval only for risky changes.** The checker would decide which versions or writes need an Approver: access changes, deletes, HTTP Request to an unknown host, Code. Fewer approvals than before, and risky work still gets a person. But the checker would become the gate again, its lists can never be complete (ADR 0051 found that for access hosts), and people meet refusals they can't predict. The team lead chose one simple rule.
- **Switch off, with no approval at all.** The most freedom and the fewest steps. Nobody else ever looks before go-live, so the sponsor's conservative stance and his rules are gone for everyone. This ADR keeps it as a choice an Approver can make, not the default.
- **Two Approvers at deploy for a workflow that changes someone's access.** It would keep the sponsor's access review rule without anyone adding a step. The team lead declined it on 3 Dec 2026: two Approvers come only through the step.
- **A second Approver confirms turning the switch off,** as a new Approver is confirmed (the glossary's Confirmation). Safer, one more step. The team lead declined it on 3 Dec 2026.

## Consequences

- **Built in small pull requests,** in the order `docs/design/chat-first/DEPLOY-GATE-PLAN.md` gives. `add_yes`, and the rule that turns every flag into "can't run", go in the pull requests that replace them. Ticks, accepted flags, `unaccepted()`, the access marks and the override log were never built (ADR 0051, build step 10), so nothing has to be removed for them.
- **Evals change.** The drafter's golden cases that expect two Approvers at set-up, or a native Jira write sent back, expect the new behaviour. So do the Planner's cases that expect a refusal to skip a yes.
- **The glossary changed on 3 Dec 2026.** Deploy to live, Approval switch, Deploy approval, Deployed version, Risk note, Ask an Approver and System key are current. Safety checker, Approval gate, Moving a version, n8n block and Write action changed to match. Set-up approval, Platform key and Connection are retired.
- **The chat-first sketch shows it,** and its README marks it accepted. The sketch still draws the block as Ask for approval and the Planner's set-up card with Turn on. Both are redrawn before the pull requests that build them.

**Tests for the draft test run (amended 6 Dec 2026).**

P1, `platform-api/tests/invariants/test_only_deployed_runs.py`:

1. A draft whose deploy's test failed, with a record in place: Run now and a schedule run of its version stop at their first call with "This version isn’t live."
2. The bound test run's first call goes on. A test start for another run of the same n8n version and settings, with no record of its own, stops at its first call.
3. A start item for the record's run fails its first call when its execution runs another n8n version, or other settings, or a version whose stored run digest isn't the record's.
4. Each end gets its own case: Deploy to live pressed, a new revision, the draft deleted, a system moved, approval turned on after an off press, 7 days, and the run ended. In each case the press answers 409 with its words and makes no run, and a run whose record ended meanwhile stops at its next call.
5. A draft never moved, or whose deploy ended before its test run: the press makes no run.
6. A second press while a test run of the workflow waits or works, or while a deploy is on its way, makes no run.
7. A change's or a fix's version gets no record. A test start of a version tried beside the version in use stops at its first call once its own deploy's test run ended. This is the scenario of W13d, major 1.
8. An execution with no start item, which n8n's execution id alone would link, never finds a record.

P5, `platform-api/tests/invariants/test_test_run_writes_nothing.py`:

9. A bound draft test run asks nobody. The gateway refuses its writes, and its Tell sends nothing.
10. A draft test run never starts while a block it would run for real has no pin, or while its pins changed since the press.
11. A stopped draft test run offers Do a test run again, never Retry and never n8n's own retry.

Other tests:

12. P3, `test_actions_logged.py`: the press and who pressed are logged, and the record's end is logged with why.
13. P1 or deploys: a passing draft test run writes no deploy record that counts, and the workflow stays a draft.
14. Portal, vitest: Home's Do a test run again, the run page's step and the draft page's Test run show only when the platform's check says the start would go. Otherwise Deploy to live is the step.

The sketch (`docs/design/chat-first/prototype.html`) shows it first, as AGENTS.md asks. `GLOSSARY.md`'s Draft and Test run entries gain "and an Operator may test-run it again for 7 days after its deploy's test run failed".

## The team lead's answers, 3 Dec 2026

1. **The block's name.** Renamed to Ask an Approver. Its node type stays `CUSTOM.wabAskForYes`, so workflows set up before keep working, and the platform knows the block by its type.
2. **Two Approvers at deploy.** No. Two Approvers come only through the Ask an Approver step inside a workflow.
3. **A second Approver to confirm turning the switch off.** No. One Approver turns it off. It is logged, and the banner shows.
4. **Planner layouts.** They go through Deploy to live too.
5. **Allowed places for our Read block.** The check goes. The key on Systems decides what a workflow reads.
6. **Turn on after deploy.** Deploy to live also turns the workflow on, in one step, once the test passes.
7. **Words.** As the sketch has them, in its README's lists. "Put back the approved version" keeps its words.
8. **Deciding in Teams.** The Teams deploy card offers Approve and deploy. Principle 6 and its Never line allow deciding a deploy in Teams.

The team lead also decided that the sponsor's requirements must not limit what the app can do. They become options, the switch and the step. The sponsor's sign-off is not a condition of this ADR.

## For the sponsor

The team lead may forward this paragraph.

> We're changing how approval works. Until now, every change a workflow made in Jira or another system waited for an Approver in Teams, each time it ran. Now your staff can build any workflow they want, with the AI's help, and the check comes once, when a workflow goes live. An Approver who didn't build it sees what it reads, what it changes and anything that looks risky, and approves it, in the app or straight from the Teams card. After that it runs on its own. Where you want a person to look on every run, such as the access review with its two Approvers one after the other, your staff add an approval step to that workflow. Drafts are built and tried with fake logins, so nothing real is touched before go-live. There is a switch in Settings that turns the go-live approval off. It is on unless an Approver turns it off, and you can keep it on. Every action is still logged with who did it.
