---
status: accepted
---

# Practice replays what a stopped run read, and its made-up data takes the shape the system answers now

Fix it for me repairs 2 of the 7 broken runs in our set that a small fix would cure (`docs/evidence/fix-it-for-me/`, #516). A throwaway version of this design repaired 6 of the 7 on 16 Dec 2026, with the free mock model handing in a fix known to be right. The set measures whether a right fix can be proven, not whether a real model finds it.

It amends ADR 0054, section 6 (recorded samples), and ADR 0055's replay of the stop. It changes nothing about who approves. The team lead accepted it on 16 Dec 2026.

## Context

**A fix is proven by replay.** Before a fix is tried, the stopped version must stop again in practice. If it doesn't, practice can't show the stop, and the fix is handed back (ADR 0055).

**Practice never sees what the run read.** It serves made-up data, always the same two full releases. Three of the five misses stop only on an early release, so the stopped version passes and the fix is thrown away. ADR 0054 planned for this: `record_run` keeps a real run's reads with private details removed, and the practice gateway takes such samples in each request. Nothing calls `record_run`.

**One shape for ever.** In the fourth miss, a yes or no field now comes as text. The right fix compares text, so it fails every other case, where the made-up field is still a yes or no.

**The fifth miss is a field that moved.** It isn't offered a fix at all, because practice can't show a missing field (ADR 0064).

## Decision

1. **The replay serves what the stopped run read.** For each practice run of a fix, platform-api reads the stopped run's execution from the platform's n8n, removes private details with ADR 0054's allow lists, and sends the result with the request. Only `replay_the_stop` uses it.
2. **The other cases keep made-up data, in the shape of the real read.** Each field the allow list names is there only if the real read had it, and has the type it came with. Their values stay made up, so the cases still try both sides of a condition.
3. **A value we can't keep becomes a made-up one of the same type.** It is never left out, because a field left out would look like one that moved. The allow lists also keep a yes or no that comes as text. A whole number that comes as text becomes a made-up one, since it may be an account number. A field that is there and empty stays empty.
4. **The platform stores nothing new.** n8n already keeps a run's data for 30 days. platform-api reads it at the first practice run of a fix and holds it in memory for that fix, so every practice run of it replays the same data even if n8n deletes its record meanwhile. It writes no copy. The gateway holds it for one practice run, as it does today. When n8n doesn't answer, the practice run isn't started and can be tried again. It never falls back to made-up data, because the stopped version could then pass and a right fix be thrown away.
5. **No real data, then as today.** An older run, a block no allow list covers, or a run that stopped before it read anything is replayed with made-up data. So is a change's ended test run, whose data n8n deletes soon after it ends.

**What leaves the platform's n8n.** Only what ADR 0054 already allows: versions, dates, yes or no values, whole numbers, Jira ticket keys and one of three ticket states. Names, emails, links, titles and any text people wrote never leave. The gateway removes them a second time. One limit remains: a release tag that has a version in it is kept whole, so a name someone put in a tag, such as `fix-by-alex-1.2`, would go with it. A tag with an account in it, such as `alex@corp.1.2`, is replaced.

### Next step, in its own pull request: a field that moved

Offer Fix it for me when a step names a field its data doesn't have. This amends ADR 0064. Practice would then stop a step that names a field the real read didn't have, which the shape in point 2 makes possible. The Fix drafter would see the names of the fields the read has now, never their values.

## Considered options

- **Every case serves the real read.** Rejected: an early release would fill every case, and no case would try the other side of the condition.
- **Read the system again for each practice run (ADR 0062).** It doesn't cover GitHub, and the data may have changed since the run stopped. It stays the way to check a new draft's query.
- **Keep each run's reads in our own database.** Rejected: n8n already has them, and a second copy is one more place to protect.

## Consequences

- A fix is still stored only when the stopped version fails the replay, the fix passes every case, the checker passes it, and an Approver approves the deploy.
- The change is in platform-api alone: `builder/stopped_reads.py`, `orchestration/recorded_samples.py` and the practice client. agent-runtime doesn't change.
- A practice run stays one request. It carries two samples for each read, the real one and its made-up twin, and each case names the one it serves. The gateway takes 20 samples, so the first 10 reads of a run are replayed as they were and any others play made-up data.
- `FIX_REAL_READS` turns it on. It is off unless set, and the local stack sets it on.
- Refine it, and the practice check on a workflow's own page, still play the old made-up shape. The fixed version isn't checked there by itself. If someone runs that check after a fix for a changed type, it can show cases that stop, though the workflow runs.
- Steps after an HTTP Request, GitLab or any other block without an allow list still replay on made-up data. Each new system needs its own list.
- **Before DevNet:** ADR 0054 says samples never come from NCS data. This would be the first use of a live run's reads, so it stays off in DevNet until NCS agrees to the list above.

## How we'll know it works

- The set of 16 broken runs: at least 6 of the 7 that need a fix run again, and none of the other 9 is offered one it wasn't offered before.
- A run whose release has a person's name, an email and a key-shaped value in it: none of them is in the practice request, the sandbox n8n or the fix's record.
- A release tag our rule can't keep: the replay still has a tag.
