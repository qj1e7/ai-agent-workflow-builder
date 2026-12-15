---
status: proposed
---

# Approval scales with risk, and Admins choose Always ask, Ask by risk or Off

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
- an HTTP Request whose method is GET, whose address is written out in full, and which takes nothing from the run's data
- a Tell, which goes only to the team channel and the email list on Teams posts. Only an Admin changes those (ADRs 0063 and 0069)
- our own blocks that change nothing, and n8n's triggers and data blocks that the class file labels as reads.

A workflow that posts or emails anywhere else is Normal, even when the address is fixed. A report can carry the team's data outside, and one person typed that address.

**High risk.** Code sees at least one of these in the version, on any path:

- a delete: an operation labelled as one, or an HTTP Request whose method is DELETE
- a change to who has access: an operation labelled as one, such as adding someone to a project, sharing a file or removing an account.

**Normal.** Everything else. That includes what code can't judge: a Code block, an HTTP Request that sends something, an operation nobody has labelled, a Webhook, and a method or an operation picked by an expression. These get one Approver, as they do today, and a risk note that says what code can't tell.

**New labels.** The class file can't say any of this yet. Of the 303 operations it names on n8n's blocks for outside systems, 46 are reads, 4 are notices, and the other 253 say only that the checker can't describe them. It gains three labels for those: change, delete and access change. A person adds each one after reading what the operation does. A label never lets a block run in a test run. Only a block known to only read runs there, as today.

### 3. Two Approvers at Deploy to live

- They are two different people, and neither is a party (ADR 0061, section 2). Either may go first. The second is asked once the first has approved, as at an Ask an Approver step.
- Both approve the same digest. If either declines, the request ends. It waits two working days in all, as today.
- The first Approver's button and the Teams card say that a second Approver comes next, so nobody thinks one press put it live.
- When fewer than two people could approve, the version isn't sent. In place of the button, the page says so and names what to do: "This needs two Approvers who didn't make it. Only Erin can approve it. Ask an Admin to add an Approver."

### 4. When the level is read

- The draft shows its level, and the reason, before anyone presses. With no Approver needed, the button says Deploy to live and the line beside it says why: "Only reads and reports, so it goes live without an Approver." Otherwise it says Send for approval (ADR 0066).
- Platform-api works the level out again at the press. If it is now higher than the page showed, nothing goes live, and the page shows the new level.
- It works it out once more after the last approval, before anything moves. If more Approvers are needed by then, the request asks for one more. If fewer are, the request keeps the number it was sent with, and its author may withdraw it and press again.
- Everything else about Deploy to live stays: the stops of ADR 0061, section 5, the practice cases, the checks before deploy, the live check, the read-back and the real test run. No Approver doesn't mean no checks.
- The level covers every path ADR 0061, section 1, sends through Deploy to live: a draft, a Planner layout, a change, a fix, and Deploy to live again. The paths that put back a deployed version, or change no step, still need no approval.

### 5. Many records: asked during the run

At deploy, nobody knows how many records a run will change. A rule on a limit written in the workflow would be easy to dodge, because taking the limit out would hide the number. So the number of records never sets the level. The run checks it, when the number is known.

- **A condition on Ask an Approver.** The step may ask only when it holds more than a set number of records, such as "only if more than 20". Our API counts them, never n8n. At or under the number, the run goes on, and the run's log says nobody was asked and why.
- **The write gateway.** For a write that comes after such a step, the gateway takes either an approved request, or our API's own record that this run was at or under the number (ADR 0026). The number is part of the version, so changing it is a new version that goes through Deploy to live.
- **The usual number.** Admins set it under Team defaults. It starts at 20. The Planner and the workflow drafter offer the step with that number before a write with no limit. The Operator decides, as for any Ask an Approver step.
- **Until the condition is built,** a write with no limit gets a risk note at deploy: "No limit on how many records one run can change."
- **What stays.** The agents in one run can't propose more than 10 changes.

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
- **Let Operators or Admins set the level of one workflow.** People would learn to lower it. An Admin who trusts the team more changes the choice for everyone, with a second Admin.

## Consequences

- **Once accepted, these change:**
  - ADR 0061: section 1's "the only approval gate" stays, but a version that only reads and reports may pass it without an Approver under Ask by risk. Section 2's "One Approver decides" becomes one or two, by level. Answer 2 is reversed.
  - ADR 0069, section 4: the switch becomes the control. Its rules on who may change it stay.
  - ADR 0066, point 2: the button's words follow the level as well as the choice.
  - ADR 0055: under Ask by risk, a fix to a workflow that only reads and reports goes back on without an Approver.
  - ADR 0026: the gateway also takes our record that a run was at or under the step's number.
  - `AGENTS.md`, Product safety rules: the first rule names the three choices and the levels. "A run waits for Approvers only at an Ask an Approver step" adds the condition. Principle 6, there and in `docs/design/ai-native-principles.md`, changes to match.
  - `GLOSSARY.md`: Approval switch becomes Approval control. Risk level is new. Deploy approval says one or two Approvers.
- **Until this is accepted,** the rules in `AGENTS.md` stand, and the switch works as it does now.
- **Teams need enough Approvers.** ADR 0069 keeps at least two. If one of them makes a workflow that deletes, only one is left to approve it, so that team needs a third.
- **The default gets stricter.** On a platform that never touches the control, a workflow that deletes or changes access needs two Approvers from the day this ships. One that is already live keeps running, and needs two at its next deploy.
- **Screens.** The control, the level on a draft, and the page for the first and the second Approver are drawn in the chat-first sketch before they are built.
- **Building order:**
  1. The new labels, and the level as pure functions with tests. Nothing on screen changes.
  2. Two Approvers at Deploy to live for high risk.
  3. The three-choice control, and going live with no Approver under Ask by risk.
  4. The condition on Ask an Approver, and the usual number.
  5. The rest of issue #515: approving only what changed on a redeploy, one decision card, reminders and a backup Approver, and an export of who approved what. Approving only what changed needs its own look at this ADR, because the level here covers the whole version.

## Risks

- **A wrong label.** An operation labelled as a read that really changes something would go live with no Approver under Ask by risk. So a label counts only for the block versions it names, the checks that keep the class file true to n8n's image still run, and tests list every operation that can lead to no Approver. Correcting a label doesn't recheck workflows that are already live.
- **A delete code can't see.** A Code block or an HTTP Request that posts can delete. It gets one Approver and a risk note, as today.
- **A report can hold private data.** A workflow that only reads can still post what it read to the team's own channel with no Approver. The key on Settings, Systems decides what it can read, so Admins should add keys that see only what the whole team may see.
- **The count is per run.** A workflow that changes 20 records every five minutes never goes over 20. The approval page shows when it runs, beside what it changes.
