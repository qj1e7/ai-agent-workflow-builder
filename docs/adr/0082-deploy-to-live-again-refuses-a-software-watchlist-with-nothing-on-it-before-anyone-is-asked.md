---
status: accepted
---

# Deploy to live again refuses a Software watchlist with nothing on it, before anyone is asked

**Accepted on 20 Dec 2026,** by the team member who asked for this fix, with its pull request (#630). It changes when Deploy to live again can be pressed, which is part of the approval gate, so AGENTS.md asks for an ADR. No rule gets weaker: it adds reasons a press or a removal is refused, and it changes nothing about who approves or when a version goes live.

## What happened

On 20 Dec 2026, on a local stack, the Software watchlist was paused because GitHub's address had changed. Its list was empty. Alice pressed Deploy to live again, and Bob approved it. Then the deploy's test run couldn't start, because a check of an empty list has nothing to do. The deploy ended with "The check didn't start, so it never went live." Bob's yes went nowhere, and nobody was told why.

The words are fixed in the same pull request: the deploy now says the watchlist is empty. This ADR is about the earlier step, the request that should never have been sent.

## Options

1. **Refuse the press before anyone is asked.** Deploy to live again is refused while the version in use is a Software watchlist with nothing on its list.
2. **Ask as today, and warn on the decision card.** The Approver reads that it can't go live, and still has to decide.
3. **Let an empty list pass its test and go live.** The test counts nothing to check as a pass, as it counts nothing to write.

## Decision

We take option 1.

- **Where.** Deploy to live again's answer gives `can_deploy: false`, with `why_not_deploy`: "The watchlist is empty, so its check would have nothing to do. Add software first, then press Deploy to live again." The press gets 409 with the same words. No deploy record and no approval request are made.
- **What the person sees.** The workflow page's banner shows those words in the button's place, as it does for every other reason a press is refused. Home's Needs you and the chat's answer say the same step, because they read the same answer.
- **Which version.** Each list edit is a version of the watchlist. The check reads the version in use, the one the deploy would test.
- **Only the watchlist.** A drafted workflow has no list that can empty, so nothing changes for it.
- **The list can't empty while a deploy is on its way.** From the press until the deploy ends, removing the last software is refused with "It's the last software on the watchlist, and a Deploy to live is on its way that needs something to check. Remove it once the deploy has ended." The list stays as it was. Other software can still be removed, and the last one can go once the deploy has gone live, failed, been declined or expired. It can also go when the deploy gave up after its yes, as when n8n kept failing. Such a deploy goes on only at a new press, and nothing ends it by itself, so it must not hold the list. While the list is empty, that new press is refused, so the yes still never meets an empty list.
- **Both steps hold the same lock.** Deploy to live again reads the list and records its press under the workflow's lock. Removing software takes that lock first, so neither can slip between the other's read and write.

## Why not the others

- **Option 2** asks an Approver to spend time on a decision that can't succeed. It only moves the bad news earlier.
- **Option 3** would let a changed address or key go live untested. With nothing on the list, the test run reaches no system, so it can't show that the new GitHub address works. That makes the test weaker, which is a rule we keep.

## What stays open

- **Other list edits while a deploy waits.** Each list edit is a new version, and Deploy to live again's move stops when the version in use isn't the one pressed ("The live version changed after the press"). So, from reading the code, adding or removing software while the request waits would also end the deploy after the Approver's yes. That is not tested yet. A fix would let a list edit, which never changes what n8n runs, keep the press, and it needs its own look at the version check.
- **A warning when the last software is removed** from a live watchlist, so scheduled checks don't quietly do nothing. It is a separate small change.
- **A drafted workflow with no Start from the Portal block** also fails only after its approval. The deploy now says so. Whether the safety checker should catch it before Deploy to live is a separate question.

## Consequences

- An Approver is never asked about a watchlist deploy that can't go live for this reason, and a yes is never left with an empty list to test.
- One more refusal reason in `platform-api/src/platform_api/builder/redeploys.py`, and one in `builder/watchlist.py` for removing the last software, which answers 409. Both are tested in `tests/test_redeploys.py`. The helper that reads the list is in `builder/watchlist.py`, beside the query that reads it for a check, so the two can't disagree.
- Removing software now waits for the workflow's lock, so it can wait briefly behind a run that is starting.
