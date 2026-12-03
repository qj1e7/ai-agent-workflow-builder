---
status: accepted
---

# The only approval is at Deploy to live, and an approval switch in Settings can turn it off

**Accepted on 3 Dec 2026 by the team lead,** with the answers to its open questions folded in. They are listed under "The team lead's answers". The build plan is `docs/design/chat-first/DEPLOY-GATE-PLAN.md`.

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
- **What doesn't.** ADR 0058's point 4 list stays as it is: Pause, Resume, Turn off, Undo, Roll back to a version that was deployed, Put back, Save schedule, restores and bootstrap. Each puts back a version that was deployed before, or changes no step.
- **What can't be deployed.** A version with a setting still needed, a version the sandbox refused, and a version with a block that can't run on this platform (section 5). Each card says why, in place of the button (principle 9).

### 2. The approval switch

- **On** (the default). Deploy to live sends a deploy approval request to Teams and to Needs you. Any Approver who is not a party may decide it. One Approver decides. The approval is bound to the version's digest, as the set-up approval was, and it expires as ADR 0024 says.
- **The parties** are everyone who described, changed or answered a question on that version, and the person who pressed Deploy to live. For a change to a live workflow, whoever made the change. For a fix, the person who asked for it. None of them may approve.
- **Off.** Deploy to live goes live at once. No request goes out, and no Approver is asked.
- **Who may flip it.** Only an Approver, alone. No second Approver confirms it. Turning it off asks to confirm first, in words that say what changes. Turning it on happens at once, because it only adds a check.
- **The log.** Each flip is an activity event with who and when, and the settings history keeps it (ADR 0029). Each deploy records the version's digest, who pressed Deploy to live, and who approved it, or that approval was off.
- **What people see while it is off.** A quiet banner at the top of every screen: "Approval is off. Workflows go live without an Approver." with who turned it off and when. The draft card says it beside Deploy to live. Settings shows the switch and its history. Everyone sees the banner, so nobody mistakes a live workflow for an approved one.
- **What it doesn't change.** A request already waiting when the switch goes off keeps waiting. Nothing deploys by itself. Its author may press Deploy to live again, which withdraws the request and deploys at once. Turning the switch on changes no live version. An Ask an Approver step inside a workflow keeps asking on each run whatever the switch says, because the Operator chose it.

### 3. What the Approver sees

The deploy approval page leads with what the Approver decides on, in code's own words, never a model's:

1. **In short.** When it runs, what it reads and what it changes.
2. **What it reads and changes,** by system and place, such as "Changes GitLab, project codesparks/portal. Closes issues with no activity for 90 days, with the key 'GitLab ops'."
3. **What looks risky.** The checker's notes (section 5), in plain words, with no tick and no reason to write. One line also says whether anything waits for an Approver on each run.
4. **Approve and deploy,** and Decline with a reason from a short list.

Under those sit its settings, what the platform added for you, and the checks that passed. For a change to a live workflow, the page leads with what changed (ADR 0058, decision 5).

The Teams card leads with the same three facts. An Approver who may decide gets **Approve and deploy** and Open in AI Workflow Builder. Everyone else gets Open in AI Workflow Builder only. Approve and deploy posts the same decision as the page, bound to the same digest, so the same rules decide, as the practice panel's Approve has done since 26 Nov 2026 (ADR 0036). Declining needs a reason, so it happens on the page.

### 4. How writes run once a version is deployed

No write waits for an approval on each run, unless the workflow has an Ask an Approver step before it. The check is on the version instead. Each run starts with our Record the run block or another of our blocks (ADR 0051, amended 3 Dec 2026), whose first call links the run and checks that n8n runs the deployed version. A run of any other version stops there.

- **Real keys stay in the platform.** An Operator adds a system's key on Settings, Systems, with no approval. It goes to Key Vault. The platform puts it in its own n8n only on the blocks of a deployed version, and never in the sandbox. One kind of key: ADR 0051's write keys become the keys on Systems.
- **Systems whose address can't be changed.** Some n8n keys carry no address of their own, such as Slack's bot token, Google Sheets, Notion and the Jira Cloud key. For those, n8n holds the key, on the deployed version's blocks only. The drift check turns off any version whose run digest differs from the deployed one, within a minute, and the credential sweep deletes any key the platform didn't make. Nobody has an account in the platform's n8n (ADR 0058), so that minute is open only to someone with the platform's own n8n login.
- **Systems whose address can be changed.** Some n8n keys carry an address, such as Jira Data Center, GitLab, ServiceNow, Header Auth and OAuth2 for HTTP Request. For those, the key in n8n points at the write proxy of ADR 0045, option C. Its secret is a run token. Our API issues the token at the run's first call, only for a run of the deployed version, and it ends with the run. The proxy checks "this run is of a deployed version", then forwards the request with the real key from Key Vault and logs it with the run. So the real key never sits in n8n for those systems. The proxy no longer checks what an Approver approved for each write, and needs no field map.
- **Our own blocks.** Propose a change and Make the approved changes still write to Jira and Confluence through the write gateway, with its subject key, so a rerun never makes the same ticket twice, and with the practice Jira rule (ADR 0041). The gateway checks that the run is of a deployed version. It checks an approval only when an Ask an Approver step stands before the write, and then exactly as ADR 0026 says.
- **Our Read block reads what the key can reach.** The allowed Jira projects and Confluence pages no longer limit it at run time. The key on Systems decides. Which places a workflow reads is in its workflow report and on the deploy approval page.
- **Ask an Approver, when a workflow has it.** It works as Ask for approval did: named Approvers (ADR 0024), never the run's own parties, two Approvers one after the other when the step asks for two, the digest of what will be written, expiry, and our own request ID. It is the only way a workflow gets two Approvers, and the access review uses it that way. Code never adds it on its own. Whether the Planner laid it out, the drafter offered it or the person's words asked for it, the Operator keeps it or removes it.
- **Test runs** still write nothing and post nothing. The pins on test output stay (ADR 0045, amendment 7), and the gateway and the proxy refuse a test run.

### 5. The safety checker explains instead of refusing

The checker reads a version and says three things: what it reads, what it changes, and what looks risky.

- **Risk notes.** Every finding that an Approver could accept under ADR 0051 becomes a risk note: a write by one of n8n's own blocks, HTTP Request to any address, Code, a post of words a run read, a Webhook, a block set to go on past a failure, an operation the class file doesn't name, a write with no Ask an Approver step before it, and the like. A note never blocks building, deploying or running.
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
- It never guesses a run time, a project, a channel, an address, an Approver or a key, and asks for each one at a time, as before (ADR 0051, section 5).
- It suggests without refusing. It prefers our blocks for a Jira or Confluence write, because they never make the same ticket twice, and says so on the card. It no longer sends a plan back for a native write.
- When a change alters who can use a system, it offers to add an Ask an Approver step, with two Approvers for the access review. The person decides. When the person's own words ask for approval, the step is in the draft, marked as from their words, and they can remove it.
- The Planner keeps laying out an Ask an Approver step before each write it lays out. Its set-up card shows the step, and the Operator may remove it before Deploy to live. A request for no approval on each run is laid out as asked. The Planner still refuses a request to approve one's own work.
- It explains the draft in code's words, tries it on practice systems (ADR 0054), and drafts fixes (ADR 0055).

### 7. What the log keeps

Every action, with who did it: drafting, each change and answer, Deploy to live, the Approver's decision on the deploy, each flip of the switch, each system added or updated, each run with the deployed version and who deployed and approved it, each approval at an Ask an Approver step, and each write the gateway or the proxy made. What one of n8n's own blocks changed with a key n8n holds is in n8n's execution, which the run page shows.

## What this supersedes or amends

Since 3 Dec 2026:

- **ADR 0026.** Its first check at the write gateway, "the proposal was approved under the rules", holds only for a write with an Ask an Approver step before it. Otherwise the gateway checks that the run is of a deployed version. "No yes for this run" goes. Its acceptance line "n8n holds no write key" goes for systems whose address can't be changed (section 4). Whose work a run is, one waiting run per workflow, our API's clock, retries, repeated calls, run linking, test runs and the Tell rule stay.
- **ADR 0045.** Its title rule, "a write still needs a yes our API checked", goes. The class file stops being an allow list, and `off` stops meaning "can't run". Option C's token comes from a run's first call, not from Ask's Yes exit, and proves the deployed version, not an approval, so its field map goes. Amendment 1's missing keys for Teams, Outlook and Gmail, and amendments 5 and 11's rule that a key may only read or post, give way to keys on Systems, which may write. Amendment 6's invariant becomes "nothing runs in the platform's n8n but a deployed version, matched by its run digest". Amendment 12's written-out notice words become a risk note. The credential sweep, amendment 4's keys made anew and never changed in place, amendments 7, 8 and 13, and the 25 Nov API key labels stay.
- **ADR 0051.** Section 2's kind "An Approver may accept" becomes risk notes. Ticking each flag with a reason, accepted flags, `unaccepted()` and the override log go. The deploy log replaces the log. Section 3's amended rule ("No write runs without a person's approval: …") is replaced by section 2 above. Two Approvers at set-up for a workflow that changes someone's access goes, with the access marks and the "not access" host list. Section 4's invariant becomes the one above. Exception 7 and the drafter's rule against native Jira and Confluence writes become advice. Exceptions 4 and 6 become questions of a key on Systems. Write keys become Systems keys. Flow step 7, Send for approval, becomes Deploy to live. Step 9's set-up then Turn on becomes section 1's deploy, test and turn on. The rule that our Read block reaches only the team's allowed places goes (section 4). The drafter, the catalogue, the report built by code, the never-guess rule, exceptions 1 to 3 and 5, Record the run, the pins, the digest and the external task runner stay.
- **ADR 0057.** Item 5, "Nothing else changes", no longer keeps the flags or the set-up approval. Its consequence that drafts with n8n's own write blocks wait for step 10 goes: they run once deployed.
- **ADR 0058.** Decision 4, "only an Approver's yes moves a version to the platform's n8n", becomes "only Deploy to live moves a version, and with the switch on it waits for one Approver who is not a party". Its two Approvers for a change to someone's access go. Decision 5's change to a live workflow goes through Deploy to live, still leading with what changed. Everything else stays: the sandbox, practice keys only, no accounts in the platform's n8n, point 4's list, the drift check and Put back.
- **ADR 0059.** Its class rows stay, as labels for the explanation. A block the class file doesn't class no longer needs a flag, because flags go.
- **Also amended.** ADR 0053, item 3, "Nothing is written until an Approver says yes", is replaced by section 2, and item 1's Turn on becomes Deploy to live for every card. ADR 0044's draft that is turned on after its test becomes a Planner layout that goes through Deploy to live. ADR 0055's fix goes live through Deploy to live and follows the switch, with one Approver, and its Turn back on is part of Deploy to live. ADR 0023's two Approvers for an access tool apply inside an Ask an Approver step, when the workflow has one. ADR 0027's rule that Read reaches only the team's allowed places goes for Read. ADR 0036's card gains Approve and deploy for a deploy approval (section 3). ADR 0037's and ADR 0047's refusal to skip a yes narrows to a request to approve one's own work (section 6).

`AGENTS.md`'s product safety rules and principle 6 in `docs/design/ai-native-principles.md` changed with this ADR on 3 Dec 2026. Principle 6 now reads "People approve each deploy to live, unless an Approver turned approval off". Its Never list allows deciding a deploy in Teams. The AI's summary stays help for the reader, never the check.

## Risks

- **Nobody sees what a run writes before it writes.** An approval on each run was the one check on the data itself: a model's odd answer, a bad read, a bug. Now a deployed workflow changes Jira, GitLab or anything else straight away, and a mistake shows only afterwards in the run log. An Ask an Approver step, the test run, practice systems and Pause reduce this. They don't remove it.
- **With the switch off, one Operator decides alone.** They can put HTTP Request, Code or an access change live, and nobody else looks. The log names them, but only after the fact.
- **The access review's two Approvers become a choice.** The sponsor asked for two Approvers, one after the other. The platform asks for them only when the workflow has the step. A workflow that removes people from GitLab can go live with one Approver at deploy, or none with the switch off.
- **One Approver can turn the switch off.** No second person confirms it.
- **Keys n8n holds can be used by any deployed version.** A deployed workflow with HTTP Request can send what it read to any address. The deploy approval is the only look at that, and the drift check closes a changed version within a minute, not at once.
- **Notes are easier to skip than ticks.** An Approver can approve without reading the risk notes.
- **A deploy can be approved from a Teams card.** The card shows the three facts, not the whole page. The page is one press away, and the card names the risk notes.
- **The write proxy is not proven.** Spike P8 must show that an n8n key's secret can be an expression read at run time on 2.42.6. Until then, systems whose address can be changed fall back to n8n holding the key.
- **The sponsor's rules become options.** "No write action runs without approval in Teams" and the access review's two Approvers came from the sponsor. A team keeps them by leaving the switch on and adding Ask an Approver, but nothing in the platform makes it do so.

## Considered options

- **Keep an approval on each run for writes (the old rule).** The safest for data: an Approver sees each change before it happens. But every write waits for a person, people must answer Teams all day, and a workflow is never fully automatic, which is the opposite of the team lead's request.
- **Approval only for risky changes.** The checker would decide which versions or writes need an Approver: access changes, deletes, HTTP Request to an unknown host, Code. Fewer approvals than before, and risky work still gets a person. But the checker would become the gate again, its lists can never be complete (ADR 0051 found that for access hosts), and people meet refusals they can't predict. The team lead chose one simple rule.
- **Switch off, with no approval at all.** The most freedom and the fewest steps. Nobody else ever looks before go-live, so the sponsor's conservative stance and his rules are gone for everyone. This ADR keeps it as a choice an Approver can make, not the default.
- **Two Approvers at deploy for a workflow that changes someone's access.** It would keep the sponsor's access review rule without anyone adding a step. The team lead declined it on 3 Dec 2026: two Approvers come only through the step.
- **A second Approver confirms turning the switch off,** as a new Approver is confirmed (the glossary's Confirmation). Safer, one more step. The team lead declined it on 3 Dec 2026.

## Consequences

- **Built in small pull requests,** in the order `docs/design/chat-first/DEPLOY-GATE-PLAN.md` gives. `add_yes`, and the rule that turns every flag into "can't run", go in the pull requests that replace them. Ticks, accepted flags, `unaccepted()`, the access marks and the override log were never built (ADR 0051, build step 10), so nothing has to be removed for them.
- **Evals change.** The drafter's golden cases that expect two Approvers at set-up, or a native Jira write sent back, expect the new behaviour. So do the Planner's cases that expect a refusal to skip a yes.
- **The glossary changed on 3 Dec 2026.** Deploy to live, Approval switch, Deploy approval, Risk note, Ask an Approver and System key are current. Safety checker, Approval gate, Moving a version, n8n block and Write action changed to match. Set-up approval, Platform key and Connection are retired.
- **The chat-first sketch shows it,** and its README marks it accepted. The sketch still draws the block as Ask for approval and the Planner's set-up card with Turn on. Both are redrawn before the pull requests that build them.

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
