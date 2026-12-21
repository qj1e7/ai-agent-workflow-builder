---
status: accepted
---

# An unanswered request gets two reminders and a backup Approver, and is never approved by silence

**Accepted on 17 Dec 2026, before it was built.** The team lead let the AI agents that finish the lanes accept an ADR after an independent review, when no rule gets weaker. The review of the first draft found no weaker rule here and asked for the changes this version has.

When nobody answers an approval request for 4 working hours, the platform reminds the people who may decide it and also asks the team's backup Approver. It reminds them once more, 4 working hours before the request ends. Then the request expires as it does today, and the person who asked is told. No reminder changes who may decide.

This is step 6 of the approval lane (#515). It builds the part of ADR 0024 that never got built, for the one kind of step that exists. A reminder shows the request's own card, which ADR 0075 describes. Neither ADR needs the other first.

## Context

Code facts are from `0da70918c`, read on 17 Dec 2026.

**A request is posted once, then it is silent.** A deploy approval and a run's Ask an Approver step each post one card in the approval requests channel, and wait two working days (`EXPIRES_AFTER`, 18 hours of Monday to Friday, 9:00 to 18:00, in `orchestration/working_hours.py`). Then a check every 5 seconds ends them: `_expire_request` in `service.py` for a run, `_expire` in `deploy_approvals.py` for a deploy. Nothing is written and nothing goes live. No code sends a reminder.

**The person who asked may not notice.** The channel gets a short outcome card. Home's Needs you lists a declined request for them, and has no row for an expired one (`builder/home.py`).

**What ADR 0024 planned.** Each step names a first Approver and, if the Operator wants, a backup. After 4 working hours the backup is asked and the first is reminded. After two working days the request expires. "Escalation changes who is asked, never who may decide." It was accepted on 13 Nov 2026.

**Why the backup wasn't built.** The plan for the n8n engine listed "backup and expiry in the tick", and the change that shipped it (PR #246, 13 Nov 2026) has only the expiry. Every step was, and still is, "Any Approver on the team". The rule that names people (`OneOf` in `approvals.py`) has never been used. With nobody named first, there was nobody for a backup to stand behind. No note gives any other reason.

**Nobody may be left to ask.** At least two people are always Approvers (ADR 0069). But a workflow's maker and the person who pressed Deploy to live can be those two, and then nobody else may approve it. Only a version that needs two Approvers is checked for that before it is sent (`enough` in `builder/deploys.py`).

## Decision

### 1. When a reminder goes, and to whom

| When | Who hears | What they get |
|---|---|---|
| At once | The whole channel, as today | The request, as today: any Approver who isn't part of the work may decide it |
| After 4 working hours with no answer | Every Approver who may decide it at that moment, backups too | "Still waiting for an Approver", with the same card |
| 4 working hours before it ends | Every Approver who may decide it at that moment, backups too | When it ends, such as "This ends tomorrow at 10:00", with the same card |
| When it ends | Whoever asked for it. For a run its schedule started, the workflow's owner | A row in Needs you: "Nobody answered in time", with the next step |

So each step sends at most two reminders, and none goes out after the request has ended.

- **Who may decide is worked out each time.** Each message names the people who are Approvers when it goes, without the parties and without whoever approved first. So someone who became an Approver since is asked, and someone who lost the role isn't.
- **Where it goes.** To the approval requests channel. The card names who it is for, because a webhook can't mention a person (ADR 0036). A person's own chat isn't planned (ADR 0077, rejected).
- **How it goes.** The platform's regular check queues a reminder when it is due, and sends it as it sends a request's card (section 8). It holds no lock on the request while Teams answers, so an answer, an expiry or a withdrawal never waits for a reminder.
- **It stops** when someone decides, or the request is withdrawn, replaced or ends. Just before a reminder goes, the platform reads the request again and drops the reminder if it no longer waits. An answer given in the moment after that can't call it back. The reminder is then out of date, and its button opens a page that says what happened.
- **When the two would meet.** The last reminder is skipped when the first one goes at the same moment or later. A first reminder that would come at the end or after it isn't sent. The last one then still goes, if the step has begun by then. As built, a first reminder that would go within an hour of the last one isn't sent either, so the two never come close together.
- **A late second step gets none.** With the usual 4 hours, a second step that starts in the last 4 working hours gets no reminder. Its own card still goes out at once, and it says when the request ends.
- **An example.** Alice asks on Monday at 10:00. Bob is reminded and Dan, the backup, is asked at 14:00. The last reminder goes on Tuesday at 15:00. The request ends on Wednesday at 10:00.

### 2. The backup Approver

- **Who.** Anyone who is an Approver now. Backup is a mark on an Approver, not a role. It goes when the role goes.
- **Who names them.** One Admin, on Settings, People. The other Admins are told, with a row in Needs you that says who marked whom, and the settings history keeps it. It needs no second Admin's confirm, because a mark gives nobody a new power and takes none away.
- **A mark hides nothing.** The first card doesn't change, and Needs you still lists the request for every Approver who may decide it, a backup too. The reminder is what asks a backup by name. There may be several backups, or none, which is the default.
- **What it means.** "Ask me only when nobody else has answered." A backup may decide from the first minute, as ADR 0024 said, so the clock never decides who may approve.
- **Never a party.** The same check that refuses a party at the gate leaves them out here. If the backup made or sent the version, they aren't asked, and the card says "Dan is the backup, but this is their own work."
- **When only backups may decide,** the first card names them. A request always asks somebody.

### 3. Two Approvers

- Each step has its own first reminder, counted from when that step began to wait. The whole request still waits two working days (ADR 0070, section 3), so the last reminder doesn't move.
- A backup may be the first or the second Approver, never both. Whoever approved first is left out of every later message.
- A backup who was asked for the first step stays asked for the second.
- When a version comes to need one more Approver, the request gets two working days again, as today, and its reminders start again with it.

### 4. When nobody may decide

A request with nobody left to ask says so instead of waiting in silence.

- Deploy to live doesn't send it, and says "Nobody else can approve this. Ask an Admin to add an Approver." Today only a version that needs two says this.
- A run finds out only when it reaches its step. Its request then tells the Admins at once, in the channel, with the same words. It waits, so an Approver added in time can still answer.
- If it happens while a request waits, because someone lost the role, the next reminder goes to the Admins.

### 5. Silence never approves

- An expired request writes nothing and puts nothing live. It can't be decided afterwards. The person who asked can ask again, and that is a new request.
- No setting approves, skips a step or lowers the number of Approvers when time runs out.
- `AGENTS.md` gains the line ADR 0024 promised and nobody added: "A request that nobody answers expires, and never approves itself."

### 6. Quiet hours

Working hours are the quiet hours. A reminder goes only Monday to Friday, 9:00 to 18:00, in the team's time zone. There is nothing else to set. The platform doesn't know public holidays or leave, so a request sent before a long weekend loses that time. The backup covers leave.

### 7. The setting

On Settings, People, beside the approval choices, "When nobody answers" has two things an Admin can change. Everyone else sees them.

| Setting | Default | Choices |
|---|---|---|
| Remind after | 4 working hours | 2 hours, 4 hours, 1 working day |
| Backup Approvers | None | Any Approvers |

Reminders can't be turned off, because then a request could sit unseen. A change of Remind after counts from the next request, and one that already waits keeps the times it was sent with. A new backup counts from the next message of any request.

### 8. What is kept, and how a reminder is sent

- Each request keeps its reminder times, and one row for each reminder: the step, when it was due and sent, who it named, where it went, and whether Teams took it.
- **It uses the queue that sends the request.** A run's reminder is a row in the run outbox, and a deploy's is a deploy job. Both already take a row with a lease, so two copies of platform-api don't send the same one at once (`_tick` in `service.py`, `work_once` in `deploy_approvals.py`). A key for the request, the step and the moment means each reminder is queued once. The deploy jobs allow one row of a kind for each request today, so their key gains the step and the moment. Each reminder goes in a task of its own, as a stop's card does, so a slow Teams holds up nothing behind it.
- **A restart can send one twice.** If platform-api stops after Teams took the message and before it kept that, the lease runs out and the message goes again. Both open the same page, and a decision counts once, as ADR 0036 says of the request's own card.
- After a definite delivery failure, the platform retries the reminder until the next moment is due. Since 21 Dec 2026 an uncertain reply ends that attempt without resending the same reminder (ADR 0036). Neither outcome changes the request.
- The run's or the deploy's log says "Reminded Bob. Asked Dan, the backup." The waiting page says when the request ends and who was asked.
- The settings history keeps each change of the two settings.

**As built, 17 Dec 2026.** All seven build steps are in. Four things the text above left open:

- **The deploy's line is on its approval page.** The builder's log of a deploy holds only its states. So the reminder's own row keeps the sentence, and the deploy's approval page reads it from there, with the time, under the line that says when the request ends. A copy in the builder's log would have said the same thing twice.
- **The other Admins hear in Needs you.** A row says who changed what, such as "Bob made Dan a backup Approver.", until each Admin puts it away. It covers Remind after too. With Act as on, it names who was really acting.
- **One Approver left where two must approve.** The request still asks the one who can, and tells the Admins as well: "This needs two Approvers, and only Bob can approve it. Ask an Admin to add an Approver."
- **A backup who can't decide is named on the reminder,** as "Dan is the backup, but this is their own work." Nobody asks them.

## The rules this touches

| Rule | Before | After | |
|---|---|---|---|
| An Approver never approves their own work (`AGENTS.md`) | The gate refuses a party | The same gate. A backup who is a party isn't asked either | Same |
| Two different Approvers for a version that deletes or changes access (`AGENTS.md`, ADR 0070) | Any two who aren't parties | The same. A backup counts as one of them | Same |
| A second Admin confirms what lowers a check or makes someone an Approver or an Admin (ADR 0069) | Moving to Ask by risk or Off, and each new Approver or Admin | The same. One Admin marks a backup and the other Admins are told, because the mark gives no new power | Same |
| A request never approves itself (ADR 0024) | Built, and not in `AGENTS.md` | The same, and in `AGENTS.md` | Stronger |
| Escalation changes who is asked, never who may decide (ADR 0024) | Planned | Built as written | Same |
| A request waits two working days in all (ADR 0070) | Built | The same | Same |
| A request needs someone who can approve it (ADR 0070, section 3) | Checked when two are needed | Checked for one as well | Stronger |
| A run with nobody left to ask writes nothing (ADR 0024) | Planned: the run stops and its owner is told. Built: it waits in silence and expires | It waits, the Admins are told, and it expires | Same |
| The Operator sets the waits on each workflow (ADR 0024) | Planned, not built | One setting for the team, and only an Admin changes it | Stronger |
| Only the two people a step names may decide it (ADR 0024) | Planned, not built. Any Approver may decide | Unchanged, and still not built | Same |

The last line is on purpose. Naming who may decide each step is a separate job, which the access review may need. If a step gets names, its own backup takes the team backup's place and everything else here stays.

## Considered options

- **Build ADR 0024 as written, with names on each step.** It is the fuller design. It also changes who may decide, the workflow's versions and the Planner's questions. None of that is needed to stop a request going unseen.
- **One reminder, with no backup.** It is smaller. But when the only Approver is away, a reminder to them changes nothing.
- **One backup for the whole team.** Simpler to say. A request the backup made themselves would then have none, so the mark can go on more than one person.
- **Keep the one card to everyone, and nothing more.** This is today, and everyone can think someone else will answer.
- **Let the backup decide only after the wait.** ADR 0024 turned this down, because a link opened a minute early would be refused for no safety gain.
- **Send a reminder while holding the request's lock.** No reminder could then follow an answer. But the answer would wait for Teams, up to 10 seconds, and a late reminder does no harm.
- **A reminder every few hours.** People learn to ignore it.
- **Approve when time runs out.** Never.
- **Send reminders with an n8n workflow.** The wait belongs to the platform, which already ends requests on time (ADR 0007, ADR 0024).

## Consequences

- One new table, one job beside the expiry that exists, and two settings. The gate doesn't change, and no new service or dependency comes in.
- ADR 0024 has a note that its backup is now a mark on an Approver for the whole team, and that its names for each step are still not built.
- With no backup named, a team still gets both reminders.
- A team with many waiting requests gets many reminders. If that happens, joining them into one message is the next step. It isn't built now.
- A second Admin's confirmation (ADR 0069) lasts 24 hours and gets no reminder here. It asks an Admin about a setting, and Settings shows it.

## Build order

Each step is one small pull request. Steps 1 to 4 need nothing first, so they can go in parallel.

1. **The end time on every waiting page.** The deploy page, the run page and Needs you say when the request ends. *Needs nothing first.* Check: a request sent on Friday at 16:00 shows Tuesday at 16:00, in the team's time zone.
2. **The person who asked hears of an expiry.** A row in Needs you for both kinds of request, with the next step. A run its schedule started tells the workflow's owner. *Needs nothing first.* Check: it goes when they ask again or put it away, and nobody else sees it.
3. **Nobody left to ask, at the press.** Deploy to live says so and sends nothing. *Needs nothing first.* Check: a maker and a presser who are the only two Approvers.
4. **The clock and the table.** One function gives a step's reminder times from when it began to wait, when the request ends and the setting. *Needs nothing first.* Check: tests over weekends, a second step that begins at each hour of the wait, two working days given again, and a clock change.
5. **The two reminders, in the channel and the practice copy.** *Needs step 4.* Check: an answer before a reminder goes stops it, two copies of platform-api send it once, a restart in the middle of a send may repeat it and changes nothing else, an answer never waits while Teams is slow, an Approver added or removed since is handled, and nothing goes outside working hours. `AGENTS.md` gains its line.
6. **Nobody left to ask, while a request waits.** The Admins are told, at a run's step and at the next reminder. *Needs step 5.* Check: an Approver added then can still answer.
7. **Backup Approvers and the setting.** *Needs step 5.* Check: only an Admin may change them, the other Admins are told, the history keeps it, a backup who is a party or approved first isn't asked, the first card names a backup when only backups may decide, Needs you still lists the request for every Approver, and the gate's own tests pass unchanged.

## How we'll know it works

- On the local stack, with a test clock: a request nobody answers sends two reminders, asks the backup once, expires, and writes nothing.
- The file of who approved what shows how many requests expired. That number should fall after this goes live.
