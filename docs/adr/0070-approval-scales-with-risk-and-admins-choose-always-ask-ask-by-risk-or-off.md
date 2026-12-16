---
status: accepted
---

# Approval scales with risk, and Admins choose Always ask, Ask by risk or Off

**Accepted on 15 Dec 2026 by the team lead, before it is built.**

**Amended on 16 Dec 2026,** before building order 4: section 5 says what counts as a record and when a count can be trusted. An item with a list in it counts as one, and the step asks every time when a block after it could change more than one record for an item.

**Amended on 16 Dec 2026,** as building order 3 landed: section 2 says who counts as connecting a system.

**Amended on 16 Dec 2026,** after the team lead went through the risk labels: section 2 says what they decided, how a setting that picks from a system's own list is labelled, and which labels a person checks. Until then it asked a person to check every one.

**Amended on 15 Dec 2026,** as building order 1 landed: section 2 says what each risk label means and where the labels live, a setting can count as a delete or an access change, and the Tell flow matters only to a version with a Tell.

Today every Deploy to live gets the same check. A workflow that only reads release notes waits for an Approver, and so does one that deletes accounts, and one Approver is enough for both. The only other choice is to turn approval off for everything. So the check is slow where nothing can go wrong, and thin where a mistake can't be undone.

This ADR lets code set a risk level for each version, and replaces the approval switch with one control of three choices. It changes the approval gate, so `AGENTS.md` requires an ADR. It amends ADR 0061, sections 1 and 2, and reverses the team lead's answer 2 there, "Two Approvers at deploy: No". The work is lane issue #515.

## Decision

### 1. One control, three choices

The approval control takes the switch's place on Settings, People.

| Choice | Only reads and reports | Normal | High risk |
|---|---|---|---|
| **Always ask** (the default) | 1 Approver | 1 Approver | 2 Approvers |
| **Ask by risk** | None | 1 Approver | 2 Approvers |
| **Off** | None | None | None |

- **High risk needs two whenever approval is on.** The two choices differ only in whether a version that only reads and reports waits. So Always ask never checks less than Ask by risk.
- **Who may change it.** Only an Admin, as ADR 0069, section 4, says. Moving to Always ask happens at once. Moving to Ask by risk or Off waits until a second Admin confirms, and that request ends after 24 hours, when its asker stops being an Admin, or when anyone moves to Always ask. Moving from Off to Ask by risk waits too, although it adds a check. An Admin who wants a check now picks Always ask.
- **Off keeps its banner** on every screen, with who asked for it, who confirmed it and when. Ask by risk shows no banner, because every version that could change something still waits.
- **The switch-over.** On becomes Always ask, and Off stays Off. No live workflow changes.

### 2. How code sets the level

Code sets the level from the version that would go live, the whole version and not only what changed in it. A model never sets it, and no one can lower it by hand. Every version starts at Normal. It moves only when code can show a reason.

**Only reads and reports.** Every block in the version must be on this list:

- a block or operation the class file (`node_classes.json`) labels as a read, with its rules on addresses and switches met (ADR 0059)
- a Tell, which goes only to the team channel and the email list on Teams posts. Only an Admin changes those (ADRs 0063 and 0069)
- our own blocks that change nothing, and n8n's triggers and data blocks that the class file labels as reads.

Two more things must hold. The Tell flow is already connected, when the version has a Tell. And nobody who is a party to the version connected that flow, or a system the version uses. Otherwise one person who is both Admin and Operator could point a report at a place of their own and put it live alone. A version that misses either one is Normal.

Everyone who saved a system's key since its address or account last changed counts as connecting it. For Teams posts it is everyone who saved the Tell since its flow changed and nobody on the email list before was left, as the list is part of where a report goes. Until 16 Dec 2026 the platform kept only who saved the key last, so a colleague's renewal hid who had chosen the place. For a key or a flow saved before then, everyone the platform still knows counts: who added or connected it, and who saved it last.

A workflow that posts or emails anywhere else is Normal, even when the address is fixed. A report can carry the team's data outside, and one person typed that address. An HTTP Request is never on this list, a GET included. A GET can start an automation or change something in a system, and ADR 0059 leaves a narrower rule for it to an ADR of its own.

**High risk.** Code sees at least one of these in the version, on any path:

- a delete: an operation labelled as one, or an HTTP Request whose method is DELETE, read from the field that version of the block uses
- a change to who has access: an operation labelled as one, such as adding someone to a project, sharing a file or removing an account
- a setting labelled as either, where a block deletes or changes access beside its operation, such as moving a file to the trash in an update, clearing a store before an insert, or making a project private.

**Normal.** Everything else. That includes what code can't judge: a Code block, any other HTTP Request, an operation nobody has labelled, a Webhook, and a method or an operation picked by an expression. These get one Approver, as they do today, and a risk note that says what code can't tell.

**New labels.** The class file can't say any of this yet. Of the 303 operations it names on n8n's blocks for outside systems, 46 are reads, 4 are notices, and the other 253 say only that the checker can't describe them. So every operation of every block n8n loads gets a risk label: delete, access change, change, or other, which says code can't tell. AI wrote them, and a person checks the ones that matter most, as "Who checks the labels" below says.

The labels live in a file beside the class file (`node_risks.json`), not in it. The class file alone says what only reads, and the checker grades every stored version again when it changes.

- **Delete:** a record, a file or what a store holds is gone, or in the trash. Archiving counts only where it is how that system deletes, as in Notion.
- **Access change:** an account of the system, a member, a role, a share or a permission is added, changed or removed. A customer or a contact is not an account.
- **Change:** everything else that makes, edits, sends or moves something, and taking a mark off, such as a tag, a star or a place on a mailing list.
- In doubt between two, the label takes the stricter one.

On something the workflow makes new, a setting counts only when it opens it to the outside or shares it with someone, such as a public video. Nobody had access to it before, so choosing who inside the system sees it is part of making it.

**Three calls the team lead made** on 15 Dec 2026:

- Archiving is a change, so it needs one Approver, except where it is how the system deletes.
- Creating or editing an account of a system is an access change, as removing one is, so it needs two.
- RSS Read at a public address typed in full only reads, though it sends a GET as an HTTP Request does. All it opens is an address its author already has.

**What the team lead decided** on 16 Dec 2026, after Claude checked the rows in question against the code of n8n 2.42.6:

- These need two Approvers only when a setting makes them risky:
  - Slack's profile update, when it changes an email or another person's profile.
  - A customer in HaloPSA, WooCommerce or Magento, when it sets a password. In HaloPSA, also when an update switches the login on or off.
  - An email that goes to the trash, by a Gmail label, or a move or an update in Outlook.
  - A Teams online meeting, when everyone may skip the lobby.
  - A record in any table of ServiceNow, Odoo, ERPNext or Dataverse, unless the table is a known ordinary one.
  - A Chromebook in Google Admin, when it is disabled, which locks its user out.
  - An organization in Zendesk or Zammad, when it sets an email domain, since everyone with that address can join.
- These always need two:
  - BambooHR's update of a file or an employee document. It sends whether the employee may see it on every edit, even when nobody set that.
  - BambooHR's upload of a file and SecurityScorecard's update of a portfolio, for the same reason. A review found these two.
  - Uptime Robot's reset of a monitor, which deletes its history.
  - Firebase Realtime Database's Create, which replaces all that is stored at the path.
  - MISP's publishing of an event, which other organizations can then see.
  - Metabase's adding of a database, which the people who use Metabase may then read.
- A customer contact in Freshservice or Freshdesk and an employee in BambooHR need one. n8n sets no password or role there, and can't tell whether a company makes logins from them. One setting is the exception: in Freshdesk, whether a contact may see all the tickets of their company. A review found it after the team lead answered, and the rules above decide it.
- The other rows stay as they were.

**A list only the system knows.** n8n can't name ServiceNow's tables or Gmail's labels, since each system has its own. For such a setting the label file names some values, and says what every other one is.

- **Labels and folders.** The file names the trash. Every other label or folder is ordinary.
- **Tables.** The file names the ordinary tables, such as incidents, change requests and sales orders, and they need one Approver. Every other table needs two, one a team made itself included, and so does a table an expression picks. At first the file named the risky tables. Four checks in a row found one it had missed, so the team lead turned it around. A gap now costs one more approval, not a missed risk.
- **A record's id.** ServiceNow and ERPNext put it in a web address as it is, so an id that could lead to another table counts as changing access.

Two limits follow:

- An Outlook folder's id doesn't say which folder it is. The name n8n keeps beside it does, so Deleted Items counts by its English name. Any other folder says code can't tell, and gets one Approver. So does a label or a folder an expression picks.
- Other blocks put a record's id in a web address as well, and a made-up id there could reach another record. Those versions still get one Approver.

**Who checks the labels.** n8n has 3,591 operations, too many for the team to read one by one. So a person checks:

- every operation that can lead to no Approver
- the systems the team is most likely to use
- each label another AI questions
- the rules behind the labels.

AI checks the rest, and the stricter label wins in doubt. Operations a new version of n8n brings are checked the same way.

On 16 Dec 2026 the team lead answered all 61 rows of the review page, which show 495 operations. No person has read the others, apart from the rules they follow. A second AI read the 1,842 that ask for one Approver, leaving out plain reads such as "get".

Those 303 operations belong to only ten blocks. GitLab, which Settings offers, has no entry, and neither do the blocks for Microsoft Entra ID and Okta. The sponsor's access review would remove access through blocks like these, and unlabelled they would need one Approver. So:

- Before high risk needs two Approvers, every delete and every access change is labelled, on every block n8n loads.
- A check that holds the labels to n8n's image fails when an operation has none, or when a setting sounds like a delete or an access change and nobody has labelled it or said why not. So a new n8n version can't add one unseen.
- A label never lets a block run in a test run. Only a block known to only read runs there, as today.

### 3. Two Approvers at Deploy to live

- They are two different people, and neither is a party (ADR 0061, section 2). Either may go first. The second is asked once the first has approved, as at an Ask an Approver step.
- Both approve the same digest. If either declines, the request ends. It waits two working days in all, as today.
- The first Approver's button and the Teams card say that a second Approver comes next, so nobody thinks one press put it live.
- When fewer than two people could approve, the version isn't sent. In place of the button, the page says so and names what to do: "This needs two Approvers who didn't make it. Only Erin can approve it. Ask an Admin to add an Approver."

### 4. When the level is read

- The draft shows its level, and the reason, before anyone presses. With no Approver needed, the button says Deploy to live and the line beside it says why: "Only reads and reports, so it goes live without an Approver." Otherwise it says Send for approval (ADR 0066).
- Platform-api works the level out again at the press. If it is now higher than the page showed, nothing goes live, and the page shows the new level.
- It works it out once more right before any version moves to the platform's n8n, whether or not anyone had to approve it, and holds it against the choice as it is then. If more Approvers are needed by then, nothing moves, and the request asks for them. So a press made just before a move to Always ask doesn't slip through. If fewer are needed, the request keeps the number it was sent with.
- A withdrawal or a new version ends a request that one Approver has already approved, and that approval doesn't carry over.
- Everything else about Deploy to live stays: the stops of ADR 0061, section 5, the practice cases, the checks before deploy, the live check, the read-back and the real test run. No Approver doesn't mean no checks.
- The level covers every path ADR 0061, section 1, sends through Deploy to live: a draft, a Planner layout, a change, a fix, and Deploy to live again.
- **Deploy to live again** always needs at least one Approver while approval is on, even for a version that only reads and reports. It comes after a system or the Tell flow moved, so someone other than the person who moved it looks at the new place. A change or a fix counts like any other version, even when a moved system turned its workflow off. Two people are still involved there: the one who moved the system and the one who presses. When they are the same person, section 2 asks for an Approver.
- **Roll back and Undo** still need no approval, with one exception. While approval is on, going back to a high-risk version that two people never approved goes through Deploy to live. It may have gone live while approval was off, or before this ADR. The other paths that put back the version in use, or change no step, stay as they are. Undo is one of them, since it only puts back when a workflow runs. Roll back opens a change that holds the older version, and that change goes through Deploy to live like any other.

### 5. Many records: asked during the run

At deploy, nobody knows how many records a run will change. A rule on a limit written in the workflow would be easy to dodge, because taking the limit out would hide the number. So the number of records never sets the level. The run checks it, when the number is known.

- **A condition on Ask an Approver.** The step may ask only when it holds more than a set number of records, such as "only if more than 20". Our API counts them, never n8n, and adds up every such step in the run. At or under the number, the run goes on, and the run's log says nobody was asked and why.
- **What counts as a record.** Each change the run proposed through our blocks, and each item the step holds when one of n8n's own blocks after it could change something, or when nothing was proposed. An item counts as one, even with a list inside it. Every Jira Cloud ticket holds a list, since its description is one, so a step that asked about every list would ask on every Jira run.
- **Trying a run again counts its records again,** since a step that makes a record would make it again. The same call in the same n8n execution counts once. n8n's own retry starts after the step, so nothing would be counted. Our API refuses it for a run nobody was asked about when a block that could change something would run again.
- **When the count can't be trusted, it asks every time.** One item isn't always one change. So the number counts only when code can show, from the version's document, that each item can change at most one record:
  - Each of n8n's own blocks after the step that could change something is on a short list of operations that change one record for each item, such as Jira's update of a ticket. The list names the block, its versions, the resource and the operation, and a setting picked by an expression is never on it. Deleting rows by a filter, clearing a sheet, an HTTP Request and a Code block are not on it, since one item can change many records there.
  - Each block between the step and such a change gives out at most one item for each item it gets, such as an If or a Filter. One that splits a list up, or reads more records, does not.
  - Nothing after the step loops back.
  - Each setting n8n puts in a web address, such as a ticket's key, is written out or read straight from the step's items, and our API checks that each value is a plain id. n8n doesn't escape them, so an id such as `../boards/1` would reach a whole board.
  - When such an id comes from the items, no block that could write to an item runs after Yes before that item's own change, on any branch. n8n hands one item to several blocks without copying it, so a block such as Edit Fields could put another id in the place of the one our API checked. Edit Fields belongs before the step.

  Otherwise the step asks on every run, whatever its number, and the draft, the workflow's page and the approval page name the block that is why.
- **The number is from 1 to 100.** The step shows its Approvers at most 100 items, and a run that brings more stops there, as today. A number code can't read, such as an expression, means the step asks every time.
- **The write gateway.** For a write that comes after such a step, the gateway takes either an approved request, or our API's own record that the step was at or under the number (ADR 0026). That record is bound to the digest of what the step saw, as an approval is, so a change proposed after the step is refused, as today. The number is part of the version, so changing it is a new version that goes through Deploy to live.
- **The usual number.** Admins set it under Team defaults. It starts at 20. The Planner and the workflow drafter offer the step with that number before a write with no limit by one of n8n's own blocks. The Operator decides, as for any Ask an Approver step. The step the Planner lays out before our own writes keeps asking on every run (ADR 0061, section 6).
- **Until the condition is built,** a write with no limit gets a risk note at deploy: "No limit on how many records one run can change."
- **What stays.** Each Agent block can propose at most 10 changes.

The step itself never changes the level. A workflow that removes access after an Ask an Approver step still needs two Approvers at deploy. The deploy approves the design, and the step approves each run. The control never turns the step off.

### 6. What the log keeps

- Each deploy keeps the choice at the press, the level, the reasons in code's words, how many Approvers it needed, and each person who approved. When it needed none, it says why: the version only reads and reports, or approval was off. With Act as on, the activity log also names the real person (ADR 0069).
- A workflow that went live with no Approver says so on its page.
- The settings history keeps each change of the choice, with who asked and who confirmed, and each change of the usual number.

## Considered options

- **Two Approvers only under Ask by risk.** Always ask would stay exactly as it is today. But then one Admin alone could move to Always ask and take a workflow that deletes from two Approvers to one.
- **Two Approvers whenever code can't tell.** It is the strictest choice. But many workflows use a Code block only to tidy data, and each would need two people. Teams would turn approval off instead.
- **Count the records at deploy.** Either a write with no limit needs two, or only a limit above the Admins' number does. The first slows most workflows that write. The second rewards taking the limit out.
- **Treat any fixed address as a report.** The class file does that today for Gmail, Outlook, Slack and Teams messages, under the Tell rule. One Operator could then send the team's data outside and nobody would look.
- **One Approver at deploy when a step with two guards the delete.** It saves one approval. But code would have to prove that the step stands before the delete on every path, and the rule would be harder to explain.
- **Let a model set the level.** A model can be talked out of a warning by the words in a workflow. Principle 6 keeps the AI as help, never the check.
- **Count a GET to a fixed address as a read.** Workflows that read a public web address would go live without waiting. But a fixed GET can also start something, and code can't tell which. It can come later, with its own ADR.
- **Let Operators or Admins set the level of one workflow.** People would learn to lower it. An Admin who trusts the team more changes the choice for everyone, with a second Admin.

## Consequences

- **These change with it:**
  - ADR 0061: section 1's "the only approval gate" stays, but a version that only reads and reports may pass it without an Approver under Ask by risk, and some roll backs go through it. Section 2's "One Approver decides" becomes one or two, by level. Section 3's approval page shows the level and who approved first. Section 4's rule for a write after an Ask an Approver step adds the condition. Section 5's class file sets the level, as well as explaining. Answer 2 is reversed.
  - ADR 0058, point 4: Roll back and Undo to a high-risk version that two people never approved need Deploy to live.
  - ADR 0069, section 4: the switch becomes the control. Its rules on who may change it stay.
  - ADR 0066, point 2: the button's words follow the level as well as the choice.
  - ADR 0055: under Ask by risk, a fix to a workflow that only reads and reports goes back on without an Approver.
  - ADR 0026: the gateway also takes our record that a step was at or under its number.
  - ADR 0063, section 5: its reasons stand. Deploy to live again after a Tell flow moved still needs an Approver.
  - `AGENTS.md`, Product safety rules: the first rule names the three choices and the levels. "A run waits for Approvers only at an Ask an Approver step" adds the condition, and so does the write gateway's rule. "Log every deploy with who approved it, or that approval was off" adds "or that it needed none, and why". Principle 6, there and in `docs/design/ai-native-principles.md`, changes to match.
  - `GLOSSARY.md`: Approval switch becomes Approval control. Risk level is new. Deploy approval says one or two Approvers.
- **Built so far** (16 Dec 2026): building orders 1 to 3, and, of order 4, the condition in the engine, and setting it in the app. A step with a number asks only above it, and the deploy page, the workflow's page and the run's log say so. Admins set the usual number under Team defaults, and a new draft's step starts at it, as a guess, where code can trust the count. A number in a person's words never sets one: the card asks whether they meant it. The workflow drafter offers the step before a change by one of n8n's own blocks, and leaves it out when the person asks for no approval on each run. What it did with a real model is in docs/evidence/2026-12-16-ask-above-real-drafts/. Of order 5, the export of who approved what is built (17 Dec 2026): an Admin downloads it from Settings, People.
- **Teams need enough Approvers.** ADR 0069 keeps at least two. If one of them makes a workflow that deletes, only one is left to approve it, so that team needs a third.
- **The default gets stricter.** On a platform that never touches the control, a workflow that deletes or changes access needs two Approvers from the day this ships. One that is already live keeps running, and needs two at its next deploy.
- **Screens.** The control, the level on a draft, and the page for the first and the second Approver are drawn in the chat-first sketch before they are built.
- **Building order:**
  1. The new labels on every block n8n loads, and the level as pure functions with tests. Nothing on screen changes.
  2. Two Approvers at Deploy to live for high risk.
  3. The three-choice control, and going live with no Approver under Ask by risk.
  4. The condition on Ask an Approver, and the usual number.
  5. The rest of issue #515: approving only what changed on a redeploy, one decision card, reminders and a backup Approver, and an export of who approved what. Approving only what changed needs its own look at this ADR, because the level here covers the whole version.

## Risks

- **A wrong label.** An operation labelled as a read that really changes something would go live with no Approver under Ask by risk. So a label counts only for the block versions it names, the checks that keep the class file true to n8n's image still run, and tests list every operation that can lead to no Approver. Correcting a label doesn't recheck workflows that are already live.
- **A delete code can't see.** A Code block or an HTTP Request can delete without saying so. It gets one Approver and a risk note, as today.
- **A report can hold private data.** A workflow that only reads can still post what it read to the team's own channel with no Approver. The key on Settings, Systems decides what it can read, so Admins should add keys that see only what the whole team may see.
- **A wrong entry on the one-record list.** An operation listed there that can change many records from one item would let a run go past its number with nobody asked. So the list is short, names exact versions, and starts with the systems Settings offers. Anything not on it asks every time.
- **The count is per run.** A workflow that changes 20 records every five minutes never goes over 20. The approval page shows when it runs, beside what it changes.
