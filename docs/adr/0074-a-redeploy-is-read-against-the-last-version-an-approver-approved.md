---
status: accepted
---

# A redeploy is read against the last version an Approver approved, and the yes still covers the whole version

**Accepted on 17 Dec 2026, before it is built.** The team lead let the AI agents that finish the lanes accept an ADR after an independent review, when no rule gets weaker. No approval rule gets weaker.

An Approver who is asked again about a workflow should read what changed since it was last approved, and not the whole workflow from the top. The app does most of this today. This ADR closes what is left. It is the third later step of the approval lane (#515), which ADR 0070 left for its own decision because the risk level covers the whole version.

## What the app does today

Code facts are from `c9c139156` (PR #593), read on 17 Dec 2026.

- The card has a What changed row (ADR 0075). For a change or a fix, code lists every difference, setting by setting (`changes_between` in `builder/versions.py`). For Deploy to live again, it lists each system that moved.
- The yes is bound to the digest of the whole version. The risk level is worked out from the whole version too (`risk_of`, ADR 0070, section 2).

Four things are missing:

1. **The comparison starts from the wrong version.** A change is compared with the version in use. That version may never have had an Approver: it went live while approval was off, or under Ask by risk, or through Save schedule. Say version 5 added a delete while approval was off. The change that makes version 6 then doesn't list the delete as new. The delete still makes version 6 high risk, but the card doesn't say that nobody ever approved it.
2. **A moved system is not listed on a change or a fix.** A system's address can move, and the workflow can go back on through a change instead of Deploy to live again. The card then shows the new address under Systems. It doesn't say that it is new.
3. **Risk doesn't say what is new.** A delete that two people approved last month reads the same as one added today.
4. **A value the platform won't show isn't explained.** A line says "code changed" and stops there.

## Decision

### 1. Compare with the last approved version

The **last approved version** is the version with the latest yes: of the workflow's deploys that an Approver approved and that went live, the one whose last yes came latest. Code finds it in the deploy records, never from the newest draft or the highest version number. So after an approved roll back to version 2, what version 2 holds is the start, and not the later version it replaced.

| A version that | Counts? |
|---|---|
| went live after every Approver it was sent to said yes | Yes. Deploy to live again counts too, and brings the addresses it was approved with |
| was made by Save schedule or another path that carries an approval over | No. Its source counts, so the new schedule shows as a change |
| went live while approval was off, or with nobody needed under Ask by risk | No |
| went live before Deploy to live existed, with no Approver on record | No |
| was declined, withdrawn or expired, or was approved and never went live | No |

- **When no version counts,** the card says "No version of this workflow was approved before, so read all of it." A workflow that was never live still says "New workflow."
- **The request keeps which version it was compared with.** Code picks it at the press and stores it on the deploy record. Without that, a request read a month later would be compared with itself.
- **When the version in use is a different one,** the card says so: "Versions 5 and 6 went live without an Approver." The differences from the version in use are one press away on the page.

What each case does:

- **Roll back.** The card says which version it goes back to, as today, and whether an Approver approved that one. The list still starts from the last approved version. When the two are the same workflow, it says "The same as version 4, which Bob approved on 3 Nov."
- **A declined request.** It moves nothing. The next request is compared with the same version as the declined one, so a declined edit that is sent again shows again.
- **A deleted workflow that was restored.** Restore keeps the workflow with its versions and records, so the last approved version stays. A workflow built again from nothing is new and has none.
- **A moved address or account.** Each system is compared with the place in the last approved version's deploy record. A moved system leads the list, before any edit, on every kind of request. A system the last approved version didn't use says that it is new. When the old record names no place, the line says "not recorded". The Tell flow follows the same rule, in the words of ADR 0063, with no address shown.
- **A risk label that changed.** Code reads both versions with today's labels. When the old version's level comes out higher than the level its record kept, the card says "The risk rules changed since version 4 was approved. It counts as high risk now." An old record may keep no level. That counts as unknown, never as the same level or a lower one. The card then says "Version 4’s risk level wasn’t recorded. By today’s rules it is high risk.", with whichever level today's rules give.
- **The approval control.** Changing it makes no version approved. What went live while it was off shows as a change once it is back on.

### 2. The whole version's risk still counts

- The level and the number of Approvers come from the whole version, as ADR 0070 says. A version that deletes or changes access needs two different Approvers, also when the edit only renames a block.
- The yes still covers the whole version. The digest, the parties and the gate stay as they are. Only the place where an Approver starts reading moves.
- The Risk row keeps every reason and every note. It puts the new ones first, and says about each of the others:
  - "It was in version 4 too." only when all of this is the same: the block, every step and connection that leads to it, and the address, the account and the key of its system
  - "It was in version 4 too, but GitLab’s address changed." when one of those three moved. It names each one that did
  - "It was in version 4 too, but a step before it changed." when a changed block or connection leads to it. Both can be true, and then it says both
  - "It was in version 4 too. We can’t tell if GitLab’s account is the same." when a record is missing one of them. It is never called unchanged.

  The address and the account are in the deploy record and not in the workflow, so comparing the workflow alone isn't enough. An old delete aimed at another GitLab is a new risk, though its block is the same. So is one behind a filter that now lets everyone through.

### 3. What the card leads with

The order of ADR 0075's rows stays, with What will happen first. The What changed row reads in this order:

1. what it is compared with, who approved that and when: "Since version 4, approved by Bob and Dan on 3 Nov:"
2. each system that moved or is new
3. each difference in the workflow, as today
4. what code can't compare or won't show, named
5. the versions that went live without an Approver since.

One press away on the page: the whole version (what it reads and changes, its settings, its checks), the differences from the version in use (the card says how many), and the last approved version's own approval page. A card that is cut still says so (ADR 0075).

For item 4, there are two cases:

- **A value the platform won't show.** The setting is named, and the card says "The new value isn’t shown, because it may hold a secret." Which values may show doesn't change here.
- **A version code can't read.** The card says "We can’t compare this with version 4, so read all of it."

### 4. Code compares, never a model

Code works out the comparison, the risk and each line from the stored versions and the deploy records. The AI summary stays in its own box, and no rule reads it.

### 5. No new fast path

Issue #515 asks for a fast path for small edits. Two exist. Save schedule needs no Approver, and neither does a version that only reads and reports under Ask by risk. This ADR adds no third, since each one would ask fewer people than today.

**Two Approvers stay.** A small edit to a version that deletes or changes access still needs two different Approvers, whatever the edit touches.

## Considered options

- **Compare with the version in use, as today.** It is simple, and it says what will be different tomorrow. But an unapproved version becomes the start, so its edits are never shown as new. We keep that list one press away.
- **Compare with the last request, or the last draft.** A declined edit would then count as seen.
- **Compare with the last version this Approver approved.** Each person would read only what is new to them. But two Approvers would read different cards about one request, and ADR 0075 wants one.
- **Set the level from the change alone.** Most redeploys would need one Approver. But an edit before a delete can change what is deleted, and code can't judge how much.
- **Hide risks that were there before.** The card would be shorter. But the yes covers them, so the Approver must see them.

## Consequences

- **These change with it, once it is accepted:** ADR 0058, decision 5, where "what differs from the live version" becomes the last approved version. ADR 0075, the What changed and Risk rows. ADR 0070's building order 5 points here.
- `GLOSSARY.md` gains Last approved version.
- `AGENTS.md` doesn't change, since no safety rule moves.
- A team that keeps approval off for long gets a long list at the next request. That is the true size of what nobody approved.
- On a test environment, an approval made with Act as counts, as it does everywhere else (ADR 0069, section 5).

## Risks

- **An Approver reads only the list.** Many small edits can add up. The Risk row and what the workflow reads and changes always describe the whole version, above the buttons.
- **A key the platform made again looks like an edit.** A new key has a new id, so an old version names another one. Steps 3 and 5 test this. The line must say that the platform made the key again only when the records show it, and "Changed the key" otherwise.

## Build order

Steps 1 and 2 are built.

Each step is one pull request. The order keeps every line an Approver can read today: the page gets the list against the version in use before the card stops leading with it.

1. **Find and keep the last approved version.** One function over the deploy records, and a field on the deploy record set at the press. Nothing on screen changes. *Check:* a test for each row of the table in section 1, for a roll back, for a version approved twice and for a restore. A request from before the field draws as it does today.
2. **The page lists what differs from the version in use,** in a part of its own, with the link to the earlier approval. The card stays as it is. *Needs step 1.* *Check:* browser tests at a narrow and a wide window, by keyboard, and as an Approver.
3. **The card's edits start from the last approved version,** for a change, a fix, a roll back and Deploy to live again. It says what it is compared with, what isn't shown and which versions had no Approver, and it points to step 2's list. The short words sent to Teams say the same. *Needs step 2.* *Check:* a story where version 5 added a delete while approval was off and the request for version 6 lists it, one where version 6 takes that delete out and the card still points to the difference, and one where version 5 is deployed to live again and the card lists its edits since version 4, not "same version".
4. **The card lists moved and new systems** on every kind of request, Deploy to live again included. *Needs step 1.* *Check:* a change after GitLab's address moved names the old and the new one. An old record with no place says "not recorded".
5. **Risk says what is new.** *Needs steps 1 and 4.* *Check:* an old delete says what moved when its address, its account or its key did, and that a step before it changed when a filter did. Missing records never read as unchanged. The level and the number of Approvers are the same as before for every story.
