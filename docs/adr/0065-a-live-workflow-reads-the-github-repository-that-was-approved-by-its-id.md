---
status: accepted
---

# A live workflow reads the GitHub repository that was approved, by its id

**Accepted on 13 Dec 2026, as built (ADR status sweep).**

**Proposed on 13 Dec 2026** for I18 in the drafter branch's handoff. The team lead chose "Pin and tell" on 13 Dec 2026. This ADR amends ADR 0061, section 4, which says what a deploy record holds, and builds on I10 (#445), which taught the GitHub check to follow a repository that moved.

## Context

A workflow names a GitHub repository by its name, such as `facebook/react`. GitHub gives every repository a fixed id as well, which stays the same when the repository is renamed or moves to another owner.

Since I10, the platform follows GitHub's redirect when a name moved, and reads the repository at its new name. That is right when the same repository moved. It is wrong when someone else now owns the old name: GitHub then answers the name with their repository, and a live workflow reads it with nobody told. The Approver approved `facebook/react` as it was at Deploy to live, not whatever holds that name later.

This changes only what a workflow reads. No write is added, and a write that asks an Approver still asks.

## Decision

1. **The deploy record keeps each repository's id.** A deploy record already names each system with its address and account (ADR 0061, section 4). It now also keeps, for each GitHub repository its version reads, the id GitHub gives that name. The repositories are the ones code's workflow report names for GitHub: our Read block, an agent card's repository and n8n's own GitHub block.
2. **The id is recorded at the press.** The deploys' worker records the ids as soon as it sees the record, in its next round after Deploy to live is pressed. That is seconds after the press, and before the version moves into the platform's n8n: the move waits until the ids are recorded. A repository that GitHub says was made after the press is not the one that was approved. It is recorded as replaced, and a run reads nothing from it. A carried record, such as Save schedule makes, keeps the ids of the record it came from.
3. **Each read is checked at run time.** When a run of a version reads a repository, through our Read block, an Agent block's newest release, or an agent's read through our API, the platform first asks GitHub which repository the approved name leads to now:
   - **The same id, at the same name.** It reads as before.
   - **The same id, at a new name.** The repository moved. It reads it, by its id. The workflow's page and Needs you say "facebook/react moved to react/react." until a version that reads the new name goes live. (Amended 18 Dec 2026, below: Needs you's row has one action.)
   - **A different id.** Another repository holds the name now. The read stops the run before anything is read from it, in words: "facebook/react is now a different GitHub repository than the one approved, so I read nothing from it." The run page and Needs you show it, as for any stopped run. Retrying stops again, so Retry isn't offered. The way back is a change that names the right repository, and Deploy to live.
   - **A name the record has no id for.** The version reads a repository its approval didn't record. It stops the same way: "facebook/react wasn’t checked when this version was approved, so I read nothing from it." Deploy to live's own test run reads first, so this shows before the version goes live.
   - **GitHub doesn't answer, or can't find the name.** As before: a try again, or "not found".
4. **The releases are read by the id.** After the name check, the releases are read at GitHub's address for that id. So what a run reads is always the approved repository, even if the name changes between the two calls.
5. **Existing live workflows get their ids at the platform's next start.** A record from before this change has no ids. The deploys' worker records them in its first round after the upgrade, with the same rule: a repository GitHub made after the record's press is recorded as replaced. Until the worker has recorded them, a run of that record reads by name, as before. Whether the name pointed to a different repository between the approval and the upgrade can be known only when that repository was made after the press. A repository moved into the name from another owner in that time can't be told apart.

## What it doesn't change

- Nothing is written. Only reads change, and n8n holds no write key.
- No new n8n key and no new node class. n8n's key for GitHub still only reads.
- The watchlist. Its software is a list the Operator keeps, not part of an approval, and it already says when a repository moved.
- Practice runs in the sandbox, which read practice systems and have no deploy record.

## Amended 18 Dec 2026: one action on the Needs you row

The walk of every flow on 18 Dec found that the Needs you row for a moved repository asked for nothing and could never be cleared. The team lead chose to keep "Pin and tell", with a row that leads to one action.

- **Use react/react.** An Operator's row says "It still reads the same repository. Use react/react makes a new version for Deploy to live." Its button opens a change that holds the version in use with each moved repository's name changed to the new one, and nothing else. The name is part of the version, so a new name is a new version, with a new digest. Like Roll back through Deploy to live (ADR 0070, section 4), the change needs no sandbox copy, and it is tried on practice copies.
- **Only through Deploy to live.** The new version reaches the platform's n8n only when someone presses Deploy to live on that change, with approval as the approval control says. It is never on ADR 0058's point 4 list. The version it makes says how it was made: "repository_renamed".
- **Only the block that reads it changes.** The name is changed only in the blocks code's report says read the moved repository. A write's text that happens to be the same name stays as it was.
- **The new name must lead to the repository approved.** The change keeps the id approved for the old name. If the record says the repository moved again before Deploy to live, the press and the button refuse: "facebook/react moved again since this change was made, so it can’t go live. Discard it, then use the new name." At the press, the worker records the id the new name leads to, as for any deploy. If that id isn't the one approved for the old name, it records no repository for it, so a run reads nothing from it and says "react/react is now a different GitHub repository than the one approved, so I read nothing from it." The same id goes live, and the row clears.
- **While it is on its way,** the row says where that change stands, in its own names: "A new version that reads react/react waits for Deploy to live.", "… waits for an Approver." or "… is being deployed to live." It opens the workflow, where the change is, and doesn't offer the button again.
- **Who sees it.** The row is in Needs you for an Operator, who may change the workflow. Anyone else reads the line on the workflow's page, with no button. A change opened in n8n is a change like any other, and stops counting as a rename. A name set in a way the platform can't change, such as n8n's own GitHub block, which keeps the owner and the name apart, is refused in words: open it in n8n to change it.
- **Logged** with who pressed it. Under Act as, the log line names the real person too.

## Risks

- **Two calls to GitHub per read.** One for the name and one for the releases. A Read block's answer is kept for its run, so a retry asks again only for a block that got no answer. GitHub's limit without a key is 60 calls an hour.
- **n8n's own GitHub block reads by name in n8n.** The platform records its repository's id, but it can't check that block's read, since n8n makes the call itself. A run checks the ids at each read of ours only. This is a known limit, recorded in the handoff.
- **A gap in the workflow report.** If code's report missed a repository a version reads, the version's reads of it stop. The deploy's own test run shows it before the version is live.

## Considered options

- **Only tell, keep reading by name.** Rejected by the team lead: a different repository under the approved name would still be read.
- **Read only by the id, and never stop.** It would keep reading the approved repository at its new name even when someone else took the old one. Rejected by the team lead: a name that now leads elsewhere should stop the run and say so.
- **Record the id at the Approver's yes.** With approval off there is no yes, and the press is what the request binds. The press time works for both.
- **Record the id at the next run for old records.** It needs a run to write to the deploy record. The worker already fills in what old records lack, so it does this too.

## Tests

1. platform-api: a run of a version whose repository was renamed, with the same id, reads it by its id and passes, and the workflow's page and Needs you say it moved.
2. platform-api: a run of a version whose approved name now leads to a different id stops at the read, reads nothing from that repository, and says why.
3. platform-api: a record with no ids gets them from the worker. One whose repository GitHub made after the press is recorded as replaced, and its run stops at the read.
4. platform-api: a version's move waits until its ids are recorded.
5. platform-api (amended 18 Dec 2026): Use react/react makes a change whose version differs from the one in use only in the repository's name. It goes live only through Deploy to live, with an Approver while approval is on, as a version made "repository_renamed", and the row then clears. Only an Operator may press it, and only for a repository that moved. A repository that moved again is refused at the button and at Deploy to live. A new name that GitHub says leads to another id is pinned as no repository. A write's text keeps the old name.
