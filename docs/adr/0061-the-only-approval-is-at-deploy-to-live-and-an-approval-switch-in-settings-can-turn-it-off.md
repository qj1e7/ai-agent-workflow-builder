---
status: proposed
---

# The only approval is at Deploy to live, and an approval switch in Settings can turn it off

On 3 Dec 2026 the team lead decided:

- Operators get complete freedom to build any workflow they want, as creative as they like, with no limits. The app's AI helps them.
- The only approval gate is one final approval when a workflow is deployed to the real environment, which means moved from the sandbox n8n to the platform's n8n.
- An approval switch in Settings. On, the deploy needs an Approver's approval. Off, nothing needs approval at all.

The team lead's defaults, which they may change: the switch is on by default, only an Approver can turn it off, turning it off is logged and a banner says approval is off, and an Approver never approves their own deploy.

This changes the approval gate and the safety checker, so `AGENTS.md` asks for an ADR. It changes rules the sponsor gave, so the team lead tells the sponsor before any of it ships. The paragraph for the sponsor is at the end.

## The decision in one paragraph

A workflow is built in the sandbox n8n, with any block n8n loads and only practice keys. Pressing **Deploy to live** moves one version to the platform's n8n, where it runs with real keys. With the **approval switch** on, Deploy to live waits for one Approver who is not a party to approve that exact version. With it off, the version goes live when the Operator presses the button. After that, a run waits for nobody, unless the Operator put an Ask for approval step in the workflow. The safety checker no longer refuses. It explains what a workflow reads, what it changes and what looks risky, and the Approver reads that before deciding. What protects the platform stays: only a deployed version runs in the real environment, real keys never go into the sandbox, and every action is logged with who did it.

## Context

Today a person meets three kinds of approval and several refusals:

- **An approval on each run.** Code puts Ask for approval before every write by our blocks (`add_yes`), and the write gateway refuses a write that no Approver approved (ADR 0026).
- **A set-up approval with ticked flags.** A drafted workflow goes to the platform's n8n only after an Approver ticks each flag and writes why (ADR 0051, sections 2 and 3, and ADR 0058, decision 4). A workflow that changes someone's access needs two Approvers at set-up.
- **Refusals while building.** The class file turns unknown operations `off` (ADR 0045). The drafter sends back a native Jira or Confluence write (ADR 0051, exception 7). The sandbox editor shows HTTP Request, Code and Jira as off. A Systems row lists "Not available yet" actions.

The sponsor built a Confluence to Teams n8n workflow himself in a few hours on 14 Nov. The team lead wants the platform to be at least that free, with the AI's help and one clear check at go-live.

## Decision

### 1. Deploy to live is the only approval gate

- **What it does.** Deploy to live moves one version from the sandbox n8n to the platform's n8n as ADR 0058, decision 4, says: platform-api creates it there, puts the real keys on its blocks, reads it back and compares its digest. Then it runs the real test run, which writes nothing, and turns the workflow on if the test passes. If the test fails, the workflow stays off with the reason, as a failed Turn on does today (ADR 0053, item 1). One press takes a version from the sandbox to on.
- **What goes through it.** A drafted workflow, a workflow built in the sandbox, a change to a live workflow (ADR 0058, decision 5), and a fix (ADR 0055).
- **What doesn't.** ADR 0058's point 4 list stays as it is: Pause, Resume, Turn off, Undo, Roll back to a version that was deployed, Put back, Save schedule, restores and bootstrap. Each puts back a version that was deployed before, or changes no step. A Planner layout from our own blocks also keeps its Turn on with no deploy approval, because the Planner lays out an Ask for approval step before each write. Removing that step later is a change to a live workflow, so it goes through Deploy to live.
- **What can't be deployed.** A version with a setting still needed, a version the sandbox refused, and a version with a block that can't run on this platform (section 5). Each card says why, in place of the button (principle 9).

### 2. The approval switch

- **On** (the default). Deploy to live sends a deploy approval request to Teams and to Needs you. Any Approver who is not a party may decide it. One Approver decides. The approval is bound to the version's digest, as the set-up approval is today, and it expires as ADR 0024 says.
- **The parties** are everyone who described, changed or answered a question on that version, and the person who pressed Deploy to live. For a change to a live workflow, whoever made the change. For a fix, the person who asked for it. None of them may approve.
- **Off.** Deploy to live goes live at once. No request goes out, and no Approver is asked.
- **Who may flip it.** Only an Approver. Turning it off asks to confirm first, in words that say what changes. Turning it on happens at once, because it only adds a check.
- **The log.** Each flip is an activity event with who and when, and the settings history keeps it (ADR 0029). Each deploy records the version's digest, who pressed Deploy to live, and who approved it, or that approval was off.
- **What people see while it is off.** A quiet banner at the top of every screen: "Approval is off. Workflows go live without an Approver." with who turned it off and when. The draft card says it beside Deploy to live. Settings shows the switch and its history. Everyone sees the banner, so nobody mistakes a live workflow for an approved one.
- **What it doesn't change.** A request already waiting when the switch goes off keeps waiting. Nothing deploys by itself. Its author may press Deploy to live again, which withdraws the request and deploys at once. Turning the switch on changes no live version. An Ask for approval step inside a workflow keeps asking on each run whatever the switch says, because the Operator chose it.

### 3. What the Approver sees

The deploy approval page leads with what the Approver decides on, in code's own words, never a model's:

1. **In short.** When it runs, what it reads and what it changes.
2. **What it reads and changes,** by system and place, such as "Changes GitLab, project codesparks/portal. Closes issues with no activity for 90 days, with the key 'GitLab ops'."
3. **What looks risky.** The checker's notes (section 5), in plain words, with no tick and no reason to write. One line also says whether anything waits for an Approver on each run.
4. **Approve and deploy,** and Decline with a reason from a short list.

Under those sit its settings, what the platform added for you, and the checks that passed. The Teams card leads with the same three facts, then Approve and deploy for an Approver who may decide, and Open in AI Workflow Builder for everyone else. For a change to a live workflow, the page leads with what changed (ADR 0058, decision 5).

### 4. How writes run once a version is deployed

No write waits for an approval on each run, unless the workflow has an Ask for approval step before it. The check is on the version instead. Each run starts with our Record the run block or another of our blocks (ADR 0051, amended 3 Dec 2026), whose first call links the run and checks that n8n runs the deployed version. A run of any other version stops there.

- **Real keys stay in the platform.** An Operator adds a system's key on Settings, Systems, with no approval. It goes to Key Vault. The platform puts it in its own n8n only on the blocks of a deployed version, and never in the sandbox. One kind of key: ADR 0051's write keys become the keys on Systems.
- **Systems whose address can't be changed.** Some n8n keys carry no address of their own, such as Slack's bot token, Google Sheets, Notion and the Jira Cloud key. For those, n8n holds the key, on the deployed version's blocks only. The drift check turns off any version whose run digest differs from the deployed one, within a minute, and the credential sweep deletes any key the platform didn't make. Nobody has an account in the platform's n8n (ADR 0058), so that minute is open only to someone with the platform's own n8n login.
- **Systems whose address can be changed.** Some n8n keys carry an address, such as Jira Data Center, GitLab, ServiceNow, Header Auth and OAuth2 for HTTP Request. For those, the key in n8n points at the write proxy of ADR 0045, option C. Its secret is a run token. Our API issues the token at the run's first call, only for a run of the deployed version, and it ends with the run. The proxy checks "this run is of a deployed version", then forwards the request with the real key from Key Vault and logs it with the run. So the real key never sits in n8n for those systems. The proxy no longer checks what an Approver approved for each write, and needs no field map.
- **Our own blocks.** Propose a change and Make the approved changes still write to Jira and Confluence through the write gateway, with its subject key, so a rerun never makes the same ticket twice, and with the practice Jira rule (ADR 0041). The gateway checks that the run is of a deployed version. It checks an approval only when an Ask for approval step stands before the write, and then exactly as ADR 0026 says.
- **Ask for approval, when an Operator adds it.** It works as today: named Approvers (ADR 0024), never the run's own parties, two Approvers one after the other when the step asks for two, the digest of what will be written, expiry, and our own request ID. The access review uses it with two Approvers. It is a block the Operator chooses, never one the platform adds.
- **Test runs** still write nothing and post nothing. The pins on test output stay (ADR 0045, amendment 7), and the gateway and the proxy refuse a test run.

### 5. The safety checker explains instead of refusing

The checker reads a version and says three things: what it reads, what it changes, and what looks risky.

- **Risk notes.** Every finding that an Approver could accept under ADR 0051 becomes a risk note: a write by one of n8n's own blocks, HTTP Request to any address, Code, a post of words a run read, a Webhook, a block set to go on past a failure, an operation the class file doesn't name, and the like. A note never blocks building, deploying or running.
- **Fixed for you stays.** Code still adds Record the run, Start from the Portal, the team time zone, the error workflow, saved progress and the pins for test runs, and lists them.
- **What still stops a version, and why.** These don't limit what a workflow may do. They guard the platform itself, or name what can't run at all:
  - The seven blocks n8n never loads, which reach n8n's own secrets, disk or host (ADR 0051, amended 17 Nov 2026).
  - The held blocks, until a version's digest covers the workflows it calls, and the n8n block.
  - A setting still needed, since a placeholder can't run.
  - Anything shaped like a key in a block, since real keys never go into the sandbox.
- **The class file** (`node_classes.json`) no longer decides what may run. It labels each operation as a read or a change, for the explanation, and says which ones look risky. An unknown operation is a risk note: "Does something the checker can't describe."
- **Building has no allow list.** Any block n8n loads works in the sandbox, HTTP Request and Code included. The sandbox editor shows no block as off.

### 6. How the AI helps build

- The workflow drafter drafts anything (ADR 0057), with any block n8n loads.
- It never guesses a run time, a project, a channel, an address, an Approver or a key, and asks for each one at a time, as today (ADR 0051, section 5).
- It suggests without refusing. It prefers our blocks for a Jira or Confluence write, because they never make the same ticket twice, and says so on the card. It no longer sends a plan back for a native write.
- When a change alters who can use a system, it offers to add an Ask for approval step, with two Approvers for the access review. The person decides. When the person's own words ask for approval, the step is in the draft, marked as from their words, and they can remove it.
- It explains the draft in code's words, tries it on practice systems (ADR 0054), and drafts fixes (ADR 0055).

### 7. What the log keeps

Every action, with who did it: drafting, each change and answer, Deploy to live, the Approver's decision on the deploy, each flip of the switch, each system added or updated, each run with the deployed version and who deployed and approved it, each approval on an Ask for approval step, and each write the gateway or the proxy made. What one of n8n's own blocks changed with a key n8n holds is in n8n's execution, which the run page shows, as today.

## What this supersedes or amends

When the team lead accepts this ADR:

- **ADR 0026.** Its first check at the write gateway, "the proposal was approved under the rules", holds only for a write with an Ask for approval step before it. Otherwise the gateway checks that the run is of a deployed version. "No yes for this run" goes. Its acceptance line "n8n holds no write key" goes for systems whose address can't be changed (section 4). Whose work a run is, one waiting run per workflow, our API's clock, retries, repeated calls, run linking, test runs and the Tell rule stay.
- **ADR 0045.** Its title rule, "a write still needs a yes our API checked", goes. The class file stops being an allow list, and `off` stops meaning "can't run". Option C's token comes from a run's first call, not from Ask's Yes exit, and proves the deployed version, not an approval, so its field map goes. Amendment 1's missing keys for Teams, Outlook and Gmail, and amendments 5 and 11's rule that a key may only read or post, give way to keys on Systems, which may write. Amendment 6's invariant becomes "nothing runs in the platform's n8n but a deployed version, matched by its run digest". Amendment 12's written-out notice words become a risk note. The credential sweep, amendment 4's keys made anew and never changed in place, amendments 7, 8 and 13, and the 25 Nov API key labels stay.
- **ADR 0051.** Section 2's kind "An Approver may accept" becomes risk notes. Ticking each flag with a reason, accepted flags, `unaccepted()` and the override log go. The deploy log replaces the log. Section 3's amended rule ("No write runs without a person's approval: …") is replaced by section 2 above. Two Approvers at set-up for a workflow that changes someone's access goes, with the access marks and the "not access" host list. Section 4's invariant becomes the one above. Exception 7 and the drafter's rule against native Jira and Confluence writes become advice. Exceptions 4 and 6 become questions of a key on Systems. Write keys become Systems keys. Flow step 7, Send for approval, becomes Deploy to live. Step 9's set-up then Turn on becomes section 1's deploy, test and turn on. The drafter, the catalogue, the report built by code, the never-guess rule, exceptions 1 to 3 and 5, Record the run, the pins, the digest and the external task runner stay.
- **ADR 0057.** Item 5, "Nothing else changes", no longer keeps the flags or the set-up approval. Its consequence that drafts with n8n's own write blocks wait for step 10 goes: they run once deployed.
- **ADR 0058.** Decision 4, "only an Approver's yes moves a version to the platform's n8n", becomes "only Deploy to live moves a version, and with the switch on it waits for one Approver who is not a party". Its two Approvers for a change to someone's access go. Decision 5's change to a live workflow goes through Deploy to live, still leading with what changed. Everything else stays: the sandbox, practice keys only, no accounts in the platform's n8n, point 4's list, the drift check and Put back.
- **Also amended.** ADR 0053, item 3, "Nothing is written until an Approver says yes", is replaced by section 2. ADR 0055's fix goes live through Deploy to live and follows the switch, with one Approver. ADR 0023's two Approvers for an access tool apply inside an Ask for approval step, when the workflow has one.

**`AGENTS.md`'s product safety rules**, as they would read once this is accepted. This ADR doesn't edit the file.

- "No write action runs without approval in Teams. The safety checker denies write actions by default." becomes "Nothing reaches the platform's n8n except through Deploy to live. With the approval switch on, which is the default, one Approver who is not a party approves that exact version first. Only an Approver may turn the switch off, it is logged, and a banner shows while it is off. The safety checker explains what a workflow reads, changes and risks, and refuses only what would open the platform (ADR 0061)."
- "An Approver can never approve their own work. The access review needs two Approvers, one after the other." becomes "An Approver can never approve their own work, a deploy included. A workflow waits for Approvers on each run only where an Operator puts an Ask for approval step, such as the access review's two Approvers, one after the other."
- "Approval tokens key off our own request ID …", "n8n error workflows must be active …" and "Wait a short delay before a retry." stay.
- "Log every agent action with who approved it." becomes "Log every action with who did it, and every deploy with who deployed it and who approved it, or that approval was off."
- "n8n holds no write key. …" becomes "Real keys never go into the sandbox. n8n holds a real key only on the blocks of a deployed version, for a system whose address can't be changed. For a system whose address can be changed, n8n holds a run token, and the write proxy adds the real key only for a run of a deployed version. Our own blocks write to Jira and Confluence through the write gateway (ADR 0061)."
- The line about which n8n blocks load keeps its first two sentences. "In the platform's n8n project, n8n's own nodes may only read, or post a notice …" becomes "Only a deployed version runs in the platform's n8n. Only the platform creates credentials there, from the keys on Settings, Systems."
- The Tell rule's line loses "A change to data always needs approval."
- The principles list's sixth line, "People approve every write", becomes "People approve each deploy to live, unless an Approver turned approval off". Principle 6 in `docs/design/ai-native-principles.md`, and its Never list's "a write without an Approver's yes", change with it. The AI's summary stays help for the reader, never the check.

## Risks

- **Nobody sees what a run writes before it writes.** An approval on each run was the one check on the data itself: a model's odd answer, a bad read, a bug. Now a deployed workflow changes Jira, GitLab or anything else straight away, and a mistake shows only afterwards in the run log. An Ask for approval step, the test run, practice systems and Pause reduce this. They don't remove it.
- **With the switch off, one Operator decides alone.** They can put HTTP Request, Code or an access change live, and nobody else looks. The log names them, but only after the fact.
- **The access review's two Approvers become a choice.** The sponsor asked for two Approvers, one after the other. Under this ADR the platform asks for them only when the Operator adds the step. A workflow that removes people from GitLab can go live with one Approver at deploy, or none with the switch off.
- **One Approver can turn the switch off.** No second person confirms it.
- **Keys n8n holds can be used by any deployed version.** A deployed workflow with HTTP Request can send what it read to any address. The deploy approval is the only look at that, and the drift check closes a changed version within a minute, not at once.
- **Notes are easier to skip than ticks.** An Approver can approve without reading the risk notes.
- **The write proxy is not proven.** Spike P8 must show that an n8n key's secret can be an expression read at run time on 2.42.6. Until then, systems whose address can be changed fall back to n8n holding the key.
- **The sponsor's rules change.** "No write action runs without approval in Teams" came from the sponsor. The team lead tells the sponsor before the first pull request merges.

## Considered options

- **Keep an approval on each run for writes (today).** The safest for data: an Approver sees each change before it happens. But every write waits for a person, people must answer Teams all day, and a workflow is never fully automatic, which is the opposite of the team lead's request.
- **Approval only for risky changes.** The checker would decide which versions or writes need an Approver: access changes, deletes, HTTP Request to an unknown host, Code. Fewer approvals than today, and risky work still gets a person. But the checker would become the gate again, its lists can never be complete (ADR 0051 found that for access hosts), and people meet refusals they can't predict. The team lead chose one simple rule.
- **Switch off, with no approval at all.** The most freedom and the fewest steps. Nobody else ever looks before go-live, so the sponsor's conservative stance and his rules are gone for everyone. This ADR keeps it as a choice an Approver can make, not the default.
- **Two Approvers at deploy for a workflow that changes someone's access.** It would keep the sponsor's access review rule without anyone adding a step. Not in the team lead's decision, so it is an open question below.
- **A second Approver confirms turning the switch off,** as a new Approver is confirmed today (the glossary's Confirmation). Safer, one more step. Also an open question.

## Consequences

- **Built in small pull requests,** each after the team lead's OK, in this order:
  1. The switch, its log and the banner.
  2. Deploy to live, with the deploy approval page and the Teams card.
  3. Risk notes in place of flags, and the class file as labels.
  4. The write gateway's check for a deployed version.
  5. Keys on Systems.
  6. The write proxy, after spike P8.

  `add_yes`, ticks, accepted flags, `unaccepted()`, the access marks and the override log go in the pull requests that replace them.
- **Evals change.** The drafter's golden cases that expect two Approvers at set-up, or a native Jira write sent back, expect the new behaviour.
- **The glossary changes on acceptance.** Safety checker, Approval gate, Set-up approval, Moving a version, n8n block, Platform key and Write action change to match. Deploy to live, Approval switch, Deploy approval and Risk note are added now, marked proposed.
- **The chat-first sketch shows it,** marked proposed in its README: Deploy to live on the draft card, the deploy approval page and Teams card, the switch in Settings, the banner, Systems rows that say what workflows can read and change, risk notes, and an Ask for approval step in the access review example.

## Open questions for the team lead

1. **The block's name.** The decision calls the optional step "Ask an Approver". It is the node pack's Ask for approval block, so this ADR and the sketch keep that name. Rename the block, or keep it?
2. **Two Approvers at deploy** for a workflow that changes who can use a system, so the access review never depends on someone adding a step?
3. **A second Approver to confirm** turning the switch off?
4. **Planner layouts.** They keep Turn on with no deploy approval while each write has its Ask for approval step. Should they go through Deploy to live too, for one rule everywhere?
5. **Allowed places for our Read block.** Our API still refuses a Jira project or Confluence page the team hasn't allowed, at run time. Keep it, or let a Systems key decide what a workflow reads?
6. **Turn on after deploy.** Deploy to live turns the workflow on once the test passes. Or should it wait for the Operator to press Turn on?
7. **Words.** "Deploy to live", "Approve and deploy", the banner, "Approval is off", "What looks risky" and the switch's confirm, all listed in the sketch's README. Also "Put back the approved version" reads wrong for a version deployed with approval off. "Put back the deployed version"?

## For the sponsor

The team lead may forward this paragraph.

> We'd like to change how approval works, and we want your view first. Today, every change a workflow makes in Jira or another system waits for an Approver in Teams, each time it runs. With this change, your staff can build any workflow they want, with the AI's help, and the check comes once, when a workflow goes live. An Approver who didn't build it sees what it reads, what it changes and anything that looks risky, and approves it. After that it runs on its own. Where you want a person to look on every run, such as the access review with its two Approvers one after the other, your staff add an approval step to that workflow. Drafts are built and tried with fake logins, so nothing real is touched before go-live. There is a switch in Settings that turns the go-live approval off. It is on unless an Approver turns it off, and you can keep it on. Every action is still logged with who did it.
