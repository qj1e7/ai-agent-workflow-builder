---
status: proposed
---

# An unanswered request gets two reminders and a backup Approver, and is never approved by silence

When nobody answers an approval request for 4 working hours, the platform reminds the people it asked and also asks the team's backup Approver. It reminds them once more, 4 working hours before the request ends. Then the request expires as it does today, and the person who asked is told. No reminder changes who may decide.

This is step 6 of the approval lane (#515). It builds the part of ADR 0024 that never got built, for the one kind of step that exists. The card a reminder shows is ADR 0075's. Neither ADR needs the other first.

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
| At once | Every Approver who may decide it, except backups | The request, as today |
| After 4 working hours with no answer | The same people, and each backup | "Still waiting for an Approver", with the same card |
| 4 working hours before it ends | Everyone asked so far | "This ends tomorrow at 10:00", with the same card |
| When it ends | Whoever asked for it | A row in Needs you: "Nobody answered in time", with the next step |

So a request sends at most two reminders for each step, and never one after it has ended.

- **It stops at once** when someone decides, or the request is withdrawn, replaced or ends. Each reminder checks the request again, under its lock, just before it goes.
- **Where it goes.** To the approval requests channel, and the card names who it is for, because a webhook can't mention a person (ADR 0036). Once a person has the Teams app of ADR 0075, the reminder goes to their own chat, and the channel gets it only for those who don't.
- **The last reminder is skipped** when it would come before the first one, or at the same moment. That happens when a second Approver is asked late.
- **An example.** Alice asks on Monday at 10:00. Bob is reminded and Dan, the backup, is asked at 14:00. The last reminder goes on Tuesday at 15:00. The request ends on Wednesday at 10:00.

### 2. The backup Approver

- **Who.** Anyone who is an Approver now. Backup is a mark on an Approver, not a role. It goes when the role goes.
- **Who names them.** An Admin, on Settings, People. It needs no second Admin, because it gives nobody a power they don't have. The first card in the channel still goes to everyone, so a mark can't hide a request. There may be several backups, or none, which is the default.
- **What it means.** "Ask me only when nobody else has answered." A backup may decide from the first minute, as ADR 0024 said, so the clock never decides who may approve.
- **Never a party.** The same check that refuses a party at the gate leaves them out here. If the backup made or sent the version, they aren't asked, and the card says "Dan is the backup, but this is his own work."
- **When only backups may decide,** they are asked at once. A request always asks somebody.

### 3. Two Approvers

- Each step has its own first reminder, counted from when that step began to wait. The whole request still waits two working days (ADR 0070, section 3), so the last reminder doesn't move.
- A backup may be the first or the second Approver, never both. Whoever approved first is left out of every later message.
- A backup who was asked for the first step stays asked for the second.
- When a version comes to need one more Approver, the request gets two working days again, as today, and its reminders start again with it.

### 4. When nobody may decide

A request with nobody left to ask says so instead of waiting.

- Deploy to live doesn't send it, and says "Nobody else can approve this. Ask an Admin to add an Approver." Today only a version that needs two says this.
- A run finds out only when it reaches its step. Its request then tells the Admins at once, in the channel, with the same words.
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

Reminders can't be turned off, because then a request could sit unseen. A change counts from the next request. One that already waits keeps the times it was sent with.

### 8. What is kept

- Each request keeps its reminder time, and one row for each reminder: the step, when it was due and sent, who it named, where it went, and whether Teams took it. One row for each step and moment means a restart can't send it twice.
- The run's or the deploy's log says "Reminded Bob. Asked Dan, the backup." The waiting page says when the request ends and who was asked.
- The settings history keeps each change of the two settings.
- When Teams doesn't take a reminder, it is tried again until the next moment is due. The request itself never waits on a reminder.

## The rules this touches

| Rule | Before | After | |
|---|---|---|---|
| An Approver never approves their own work (`AGENTS.md`) | The gate refuses a party | The same gate. A backup who is a party isn't asked either | Same |
| Two different Approvers for a version that deletes or changes access (`AGENTS.md`, ADR 0070) | Any two who aren't parties | The same. A backup counts as one of them | Same |
| A request never approves itself (ADR 0024) | Built, and not in `AGENTS.md` | The same, and in `AGENTS.md` | Stronger |
| Escalation changes who is asked, never who may decide (ADR 0024) | Planned | Built as written | Same |
| A request waits two working days in all (ADR 0070) | Built | The same | Same |
| A request needs someone who can approve it (ADR 0070, section 3) | Checked when two are needed | Checked for one as well | Stronger |
| The Operator sets the waits on each workflow (ADR 0024) | Planned, not built | One setting for the team, and only an Admin changes it | Stronger |
| Only the two people a step names may decide it (ADR 0024) | Planned, not built. Any Approver may decide | Unchanged, and still not built | Same |

The last line is on purpose. Naming who may decide each step is a separate job, which the access review may need. If a step gets names, its own backup takes the team backup's place and everything else here stays.

## Considered options

- **Build ADR 0024 as written, with names on each step.** It is the fuller design. It also changes who may decide, the workflow's versions and the Planner's questions. None of that is needed to stop a request going unseen.
- **One reminder, with no backup.** It is smaller. But when the only Approver is away, a reminder to them changes nothing.
- **One backup for the whole team.** Simpler to say. A request the backup made themselves would then have none, so the mark can go on more than one person.
- **Ask everyone at once, backups too.** This is today, and everyone can think someone else will answer.
- **Let the backup decide only after the wait.** ADR 0024 turned this down, because a link opened a minute early would be refused for no safety gain.
- **A reminder every few hours.** People learn to ignore it.
- **Approve when time runs out.** Never.
- **Send reminders with an n8n workflow.** The wait belongs to the platform, which already ends requests on time (ADR 0007, ADR 0024).

## Consequences

- One new table, one job beside the expiry that exists, and two settings. The gate doesn't change, and no new service or dependency comes in.
- ADR 0024 gets a note that its backup is now a mark on an Approver for the whole team, and that its names for each step wait.
- With no backup named, a team still gets both reminders.
- A team with many waiting requests gets many reminders. If that happens, joining them into one message is the next step. It isn't built now.
- A second Admin's confirmation (ADR 0069) lasts 24 hours and gets no reminder here. It asks an Admin about a setting, and Settings shows it.

## Build order

Each step is one small pull request.

1. **The end time on every waiting page.** The deploy page, the run page and Needs you say when the request ends. Check: a request sent on Friday at 16:00 shows Tuesday at 16:00, in the team's time zone.
2. **The person who asked hears of an expiry.** A row in Needs you for both kinds of request, with the next step. Check: it goes when they ask again or put it away, and nobody else sees it.
3. **The clock and the table.** One function gives a step's reminder times from when it began to wait, when the request ends and the setting. Check: tests over weekends, a late second Approver, two working days given again, and a clock change.
4. **The two reminders, in the channel and the practice copy.** Check: an answer a moment before stops it, a restart sends nothing twice, Teams being down delays nothing, and nothing goes outside working hours. `AGENTS.md` gains its line.
5. **Nobody left to ask.** The press says so, and a waiting request tells the Admins. Check: a maker and a presser who are the only two Approvers.
6. **Backup Approvers and the setting.** Check: only an Admin may change them, the history keeps it, a backup who is a party or approved first isn't asked, only backups left means asked at once, and the gate's own tests pass unchanged.
7. **In the person's own chat,** once ADR 0075's step 5 is built. Check: one message for each person, in one place.

## How we'll know it works

- On the local stack, with a test clock: a request nobody answers sends exactly two reminders, asks the backup once, expires, and writes nothing.
- The file of who approved what shows how many requests expired. That number should fall after this goes live.
