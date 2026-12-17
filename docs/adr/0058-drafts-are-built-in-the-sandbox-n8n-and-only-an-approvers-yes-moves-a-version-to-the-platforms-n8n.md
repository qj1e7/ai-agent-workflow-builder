---
status: accepted, amended by ADRs 0066 and 0070
---

# Drafts are built in the sandbox n8n, and only an Approver's yes moves a version to the platform's n8n

> Amended by ADR 0070 (15 Dec 2026): while approval is on, Roll back and Undo to a high-risk version that two people never approved go through Deploy to live.

> Partly superseded by ADR 0061 (3 Dec 2026): only Deploy to live moves a version, and with the approval switch on it waits for one Approver who is not a party. The two Approvers for a change to someone's access go. Everything else stays.

On 2 Dec 2026 the team lead decided that every draft is built in a sandbox first: "once everything is ok, an approval will be needed to shift it to the actual n8n". The same day they decided a live workflow changes the same way: "no work directly from open in n8n. must go through sandbox". The sandbox is the simulation n8n of ADR 0054, renamed the **sandbox n8n** in `GLOSSARY.md` because it now holds drafts too.

This changes how the approval gate and the platform's n8n are reached, so `AGENTS.md` asks for this ADR. It builds on ADR 0051 (drafted workflows and the set-up approval), ADR 0054 (Simulation mode) and ADR 0057 (every task goes to the drafter). It amends ADR 0051's Edit in n8n (section 1, step 6), ADR 0053's Open in n8n on every workflow page (item 5), ADR 0045's Open in n8n, which lends a workflow to a person in the platform's n8n, and ADR 0054's rule that nothing in the sandbox stack publishes a port. n8n-mcp is a separate decision (ADR 0060).

## Context

**Where a draft lives today.** A drafted workflow is a revision the builder keeps in PostgreSQL. Edit in n8n would put a copy in the person's own space in the platform's n8n, without keys, and Done reads it back (ADR 0051, step 6). On a set-up approval, the platform creates the approved version in its n8n and checks its digest (step 9). Since #330, staff access to the platform's n8n is behind `N8N_STAFF_ACCESS`, which is off, because the platform's n8n now loads every built-in block (ADR 0051, step 12). So today nobody can edit a draft in n8n at all.

**Why staff accounts in the platform's n8n are a risk.** ADR 0045 leaves a gap of up to a minute between a member adding their own key in the platform's n8n and the credential sweep removing it. A change made there also runs without an Approver seeing it, and the live version stops matching the approved one.

**The sandbox.** `deploy/compose.simulation.yaml` runs the sandbox n8n with only mock keys, on internal networks, with its database in memory and no published port. There is none on Azure yet (ADR 0054, spike item S6).

## Decision

1. **A draft is built in the sandbox n8n.** When the drafter's plan passes the catalogue check, the builder lays it out and grades it as today. Orchestration then creates it in the sandbox n8n through n8n's own API, with the same n8n client the platform uses for its own n8n, pointed at the sandbox. n8n accepting the workflow and the read-back matching the revision are the first checks. Simulation mode then runs the version's scenarios there (ADR 0054). A draft the sandbox n8n refuses goes back to the drafter once, as an Edit (ADR 0051, step 6), with n8n's words as the findings.

2. **The builder's revision stays the record.** The sandbox n8n's database lives in memory. The builder's revision, with its digest, is what an Approver approves. The builder re-creates a draft's sandbox copy from that revision whenever it is missing, such as after a restart. Creating a copy is idempotent by revision.

3. **People edit in the sandbox n8n.** Edit in n8n opens the draft's copy in the sandbox n8n. Done reads it back as a new revision, checks it again and runs its scenarios again. The staff access code that ADR 0045 built for the platform's n8n moves to the sandbox n8n. The sandbox n8n's editor becomes reachable to signed-in Operators: on a laptop through one port on localhost, and on Azure through its own ingress with sign-in. It still reaches nothing outside its stack, so a key a person adds there can't reach a real system.

4. **Only an Approver's yes moves a version to the platform's n8n.** Sending for approval, who may approve, and two Approvers for a change to someone's access stay as in ADR 0051. After the yes, platform-api creates the approved version in the platform's n8n, attaches the real keys there, reads it back and compares its digest with the approved one (ADR 0051, step 9). Then it removes the sandbox copy. The real test run and Turn on follow as in ADR 0053. The platform's n8n only ever holds versions an Approver approved.

5. **A live workflow changes only through the sandbox n8n.** Nobody changes a workflow in the platform's n8n by hand. Open in n8n on a live workflow puts a copy of its live version in the sandbox n8n, with mock keys in place of real ones, and people change the copy there. The change goes through the same checks and an Approver's yes, which moves the new version to the platform's n8n in place of the live one. Fix it for me (ADR 0055) already works this way.
   - **Stopping needs no yes.** Pause and Turn off stay instant, because stopping a workflow changes no data. They stop a broken workflow while its fix waits for a yes.
   - **The approval leads with what changed.** For a change to a live workflow, the approval page shows first what differs from the live version, then the rest of the report.
   - **No staff accounts in the platform's n8n.** `N8N_STAFF_ACCESS` goes. Only the platform's own account works there.
   - **A drift check.** The platform compares each live workflow in its n8n with its approved digest. A workflow changed outside the platform is turned off and marked as changed outside the platform. The words need the team lead's OK.

6. **Where there is no sandbox n8n.** On Azure today, and anywhere without the sandbox stack, drafts stay as revisions in the builder, and the card says nothing about the sandbox (principle 5). A draft or a live workflow changes only through the chat's Edit and an Approver's yes. Edit in n8n and Open in n8n aren't shown there, rather than shown dead (principle 9).

## Considered options

- **Keep drafts in the builder, and use the sandbox only for throwaway checks.** Not chosen. The team lead wants the draft itself built and changed in the sandbox, with an Approver's yes as the only way into the platform's n8n.
- **Keep Open in n8n on live workflows, as ADR 0053 has it.** Rejected by the team lead. A change made there runs without an Approver seeing it.
- **Use n8n-mcp's n8n tools to build in the sandbox.** Not chosen. platform-api already creates workflows through n8n's API, so n8n-mcp would add a second way into n8n, a container and a long list of tools to keep switched off, for checks our pipeline mostly does already (ADR 0060).

## Consequences

- **Staff never need accounts in the platform's n8n.** That closes ADR 0045's one-minute key gap, and what runs always matches what an Approver approved.
- **A fix to a live workflow waits for a yes.** Pause covers the time in between. Approvers get the request in Teams.
- **The sandbox n8n is no longer sealed inward.** Its editor takes signed-in people. Its outward rule, no route to any real system, is unchanged, and `scripts/simulation.sh check` must keep proving it.
- **A sandbox run proves the workflow on mock systems only.** For a system with no mock, it shows only that the workflow is built right. The real test run after the yes stays the final check.

## Open questions

- **Sandbox accounts.** On n8n's free edition each member has one personal space. How Operators sign in to the sandbox n8n, and whose space a draft sits in.
- **The words** for the drift mark, the sandbox's findings on the draft card, and the button labels, which need the team lead's OK.

## Decided on 2 Dec 2026, while mapping the build

Mapping the code for this ADR found nine points the decision above didn't settle. The team lead said to implement without stopping, so each has a default here that the team lead can change.

1. **platform-api reaches the sandbox n8n only through the simulation gateway.** ADR 0054 and `scripts/simulation_isolation.py` keep platform-api off the sandbox n8n's network, and the gateway already holds an n8n client for it. The gateway gains signed routes to create, read and remove a draft's copy, and to make and end Operators' accounts there. Decision 1's "the same n8n client" means the gateway's.
2. **The digest is checked on the sandbox form.** The approved document holds the platform's keys and settings, which a sandbox copy drops. The gateway compares a copy with its revision in that sandbox form. Done puts the platform's keys back with `attach_keys`, as layout does, before the revision's digest is made.
3. **A copy may hold any block n8n loads.** A copy built for editing is stored, not run, so it keeps blocks such as HTTP Request and Code that the simulation refuses. A simulation still refuses them and shows them as not tried (ADR 0054).
4. **What changes the platform's n8n without a new Approver's yes.** Pause, Resume and Turn off. Undo and Roll back to a version an Approver approved before. Add the yes back, which only makes a workflow safer. A Planner layout from our own blocks, which ADR 0051 already sets up without a set-up approval because every write in it waits for a yes on each run. Saving a new schedule time. Everything else needs a yes. Made in n8n's publish and `VersionsSweep` adopting a change made in n8n go, because nobody changes workflows in the platform's n8n any more (point 6 and decision 5).
5. **A change to a live workflow is its own record,** as a fix is (ADR 0055), with its own approval, reusing the fix's way of trying the new version beside the live one and then putting it live.
6. **Made in n8n moves to the sandbox.** A person can build a workflow from nothing in the sandbox n8n. Done reads it back as a new drafted workflow, and it goes through the same checks and approval. Made in n8n's direct publish and ADR 0051's "edited in n8n" set-up path go.
7. **Sandbox accounts are made when needed.** Because the sandbox's database lives in memory, an Operator's account there is made, or made again, each time they open Edit in n8n, keyed by their email so it is idempotent. Their space holds only their own copies.
8. **Azure.** `infra/envs/dev/main.tf` turns staff access on whenever the editor is external. The code sets it off for good, and the change reaches Azure only on a deploy the team lead approves.
9. **Words.** The drift mark, the sandbox findings on the card and the button labels are written as proposals and listed for the team lead's OK.

## Amended on 3 Dec 2026, as the editor was opened

- **The draft and account routes have their own secret,** `SANDBOX_ROUTES_SECRET`, held only by platform-api and the gateway, never by the sandbox n8n or its task runner. `scripts/simulation_isolation.py` fails if any other service holds it.
- **The editor is published only through a small forwarder** (`platform_api.orchestration.sandbox_editor`, in the `deploy/compose.simulation-editor.yaml` overlay), on `http://sandbox.localhost:<port>` bound to 127.0.0.1. Its own host name keeps the browser from sending the platform n8n's cookies to it, because n8n 2.42.6 can't rename its `n8n-auth` cookie. The forwarder accepts only that host, refuses a foreign Origin, and forwards only the editor's own paths, so a sandbox webhook or form is never reachable from a browser.
- **The probe** (`docs/evidence/2026-12-03-sandbox-editor-isolation/`) signed in as a member and made 117 attempts on secrets, other people's work and the gateway's routes. None found a secret or reached a route.

## Amended on 3 Dec 2026, after a review of the sandbox copies

- **A revision the sandbox n8n refused can't be sent** (decision 1). The platform's n8n would refuse it too at set-up. Its findings show on the card, and in place of Turn on the card says "Ask for a change first". A revision whose copy is still building can't be sent either, and the card says "Waiting for the sandbox". When the sandbox didn't answer, the card offers Try again. The platform refuses to send in all three cases, in the card's words, and gives the sandbox's reason after every other reason, as the card does. Where there is no sandbox n8n (decision 6), nothing changes.
- **Each copy has an owner** (decision 2). Two drafted workflows with the same plan and settings have the same digest, because the use case's address is only in each block's id and webhook id, which the digest leaves out. So the gateway keeps each copy by an owner key and the digest. The caller names the owner key, such as `drafted:<drafted_id>`, and each route acts only on that owner's copy. A change to a live workflow (decision 5) will name an owner key of its own. Making a copy stays idempotent, now for each owner and revision.

## Amended on 3 Dec 2026, as the drift check was built

- **What the digest covers** (decision 5, the drift check). Each version the platform writes to its n8n records a run digest: its blocks, how they connect and its settings, as n8n runs them. The workflow's name, sticky notes and pinned output are left out, because n8n runs none of them. A version written before this gets its digest at the sweep's next look from the platform's own record of it, the workflow it wrote, never from what n8n holds then, which someone may already have changed. Only a version with no record the platform can read takes n8n's, and only while n8n runs the version the platform wrote. n8n running another version counts as changed outside, and records no digest. The log says which way each digest came.
- **What counts as changed outside.** n8n runs the live version with the workflow's settings, so the check compares both. While the platform's own draft sits beside the live version, as a fix or a change is tried, the settings are the draft's, so the live version is compared with the settings the platform kept. n8n running a workflow the platform has off, with the approved blocks, is only turned off again.
- **The mark is a state,** `changed_outside`, beside on, paused and draft. Pause and Resume leave it as it is, and Run now is refused. A change made in n8n is never kept as a version, and the turn-off is kept in the workflow's moves with what changed. The run activity log holds only runs, so it isn't there. Versions published in n8n before this stay in the records as they were.
- **The way back.** A change opened on a marked workflow starts from the approved version. Its yes and its passed test run put the new version live and clear the mark. The workflow goes back to how it was before it was changed outside: on, or paused when an Operator had paused it, so a pause is never lost. A fix does the same.
- **Save schedule** changes only the Schedule Trigger's rule in the version in use, and the time zone and error workflow it runs with, so an approved change keeps every step. Undo puts back the version before as it was. A workflow with more than one schedule is changed through the sandbox.
- **Words.** The pill reads Paused, marked as a problem, as the sketch has it, and the Planner's facts say paused. The banner's words are listed for the team lead's OK.

## Amended on 3 Dec 2026, as the holds went

- **Put back the approved version.** A workflow marked changed outside the platform has a second way back, which needs no sandbox n8n. An Operator presses Put back the approved version on the workflow's page. The platform writes the version in use, the one an Approver approved, back to its n8n over whatever n8n holds there, and compares the read-back run digest with the one it recorded. The mark clears, and the workflow goes back to how it was before it was changed outside: on, or paused when an Operator had paused it. It makes no new version, and the workflow's moves keep it with who pressed it. It is point 4's roll back to a version an Approver approved before, so it needs no new yes. Where there is a sandbox n8n, a change made from the approved version stays the way to change the workflow. On Azure, which has no sandbox yet, Put back is the only way back. Approvers don't see the button: the banner tells them an Operator can put it back. The words are listed in the sketch's README for the team lead's OK.
- **The holds code went, and a drain stays until it is done.** Open in n8n, Take back and the In n8n view's holder are gone. What they may have left on a deployed system, a workflow held in someone's space, one stranded outside the platform's project, or a staff account, is drained by `platform_api/legacy_n8n_drain.py` at start and each minute after. It takes each workflow back off, puts only the version in use live again, ends each staff account once its live workflows are off, clears a record only once n8n confirms the step, and stops once nothing is left. n8n's public API can't disable a member or end their sessions or API keys, so someone could publish again between the turn-off and the end of their account. So after the account ends, every workflow that came from their space into the platform's project is read and taken off, and the account's record clears only once n8n shows each of them off. Until then `builder/held_before.py` refuses every write and run on a workflow still held, and Pause still works. Both go once every deployed system has logged "the legacy n8n drain has nothing left". Azure was last deployed before staff access existed, so the drain is expected to find nothing there. The columns and the table that recorded holds stay, so no record is lost; dropping them is the team lead's call.

## Amended on 3 Dec 2026, after a security review of the holds' removal

- **Roll back, Undo and Put back take only an approved version** (point 4). A version counts when an Approver approved it, or when point 4 lets the platform write it: a fix or a change after a yes, a Planner layout from our own blocks, or a schedule edit, roll back or yes put back of one of those. A version kept from n8n's editor before the drift check, and a workflow made in n8n, never count. Those three refuse it, and the person changes the workflow through a sandbox copy instead.
- **More of point 4's list.** Four more ways write to the platform's n8n with no new yes. Each is safe for the reason given.
  - Restore of a deleted workflow (`Builder._bring_back`) saves again only the version that was in use when it was deleted, from the platform's record, so nothing runs that didn't run before.
  - Restore after n8n lost its workflows (`Moves.restore`) saves the version in use again from the platform's record. It goes in only if it grades safe now, and goes live only if the records say on.
  - Bootstrap's load of the platform's own workflows (`bootstrap._upsert`) writes only the error workflow and the self-test from the repository, each checked against the one shape it may have. No person's workflow.
  - The legacy drain (`legacy_n8n_drain.py`) moves a held workflow home off, puts back only the platform's keys and the version in use's settings, publishing nothing, and ends staff accounts. It puts only the version in use live again, and only when what n8n would run has the run digest the platform recorded for it.
- **Nothing else runs there.** The drift check takes off a draft n8n runs, and each live workflow in the platform's project that is neither a use case's nor the platform's own, including a deleted use case's.

## Amended on 3 Dec 2026, after a safety review of the walkthrough fixes

- **Done and Stop editing take the copy out of the person's space first** (decision 3). Done moves the copy back to the gateway's own space before it reads it, so what it reads is final and nothing the person saves after Done goes unseen. Stop editing does the same before it frees the drafted workflow. While the sandbox won't take the copy back, neither changes anything. Each answers "The sandbox didn't show it, so nothing changed. Try again.", and the drafted workflow stays open in n8n, so it can't be sent. What an Approver approves is still the stored revision and its digest, never the copy.

## Amended on 9 Dec 2026: Edit in the sandbox for a Planner-built draft

I1 in the drafter branch's handoff. A Planner layout (ADR 0061, section 1) is kept as a draft until Deploy to live, and the platform refused a sandbox copy of it with "Turn it on first. A draft can’t be changed through a sandbox copy." So the only way to change its blocks was to deploy it first. On 7 Dec 2026 the team lead decided to allow it.

- **Edit in the sandbox.** A Planner-built draft's page offers Edit in the sandbox where a live workflow offers Make a sandbox copy to change. It is decision 5's copy: the draft's version, without its keys, in the person's own space in the sandbox n8n. Only an Operator with n8n access opens it, one at a time for each workflow, and nobody else can open it while it is open. Only a draft the Planner laid out: a drafted workflow's draft is changed on its card, as decision 3 says, and the platform refuses a copy of it with "This draft can’t be edited from here."
- **Done.** The copy is taken back and read back as decision 5 reads a change: keys back on, the platform's settings and pins from the draft's version, and the same refusals for a key, a field our blocks never take, or nothing changed. The safety checker grades it. A version it stops is refused at Done with the checker's reason, and the copy goes back to the person's space to fix, as a change's does. Otherwise it becomes the draft's next version, still a draft, made by the person, and is tried on practice systems as any version is. The platform's n8n never holds it, and nothing runs for real. The copy goes.
- **Done needs the draft it copied.** Done takes the workflow's own lock, so it can't race a schedule save, a deploy or a delete. If the draft moved on while the copy was open (a newer version, a time saved in place under I8, or a delete), Done keeps nothing, ends the copy and says so. Opening a copy changes nothing, so it leaves a waiting Deploy to live alone. Done ends a request that waits for the version before (I8's own rule), so nobody approves a version that is no longer the draft. A draft's read-back is never kept as a live change: when the draft can't take a version from this page, as when n8n lost it while the copy was open, Done refuses, and a change's own Deploy to live refuses a workflow that is still a draft.
- **Deploy to live.** The draft's own Deploy to live, as before (ADR 0061, section 1): with the approval switch on, one Approver who isn't a party approves its digest. Everyone who shaped the version is a party, beside the workflow's owner and the person who pressed: each person who edited it in the sandbox, and each person who saved its time (I8), kept in the version's authors, so a second edit or a later time doesn't drop an earlier one. (Replaced on 13 Dec 2026, ADR 0061's I28 amendment: an author is only someone whose work is in the version.) A version made through a copy also counts its maker, so one kept before its authors named the editor still counts them. The authors stay with the version once it is live, so Deploy to live again (ADR 0061) counts them too, with the workflow’s owner. Then the deploy's test run, which writes nothing, and only then does it turn on.
- **Why the version may say "changed".** A version made through a sandbox copy is recorded as changed by the person, as a change that went live is. Point 4 lets the platform write such a version again only when n8n held it: Roll back and Undo need a version that went live, Put back needs a workflow changed outside, and a restored workflow brings back no edited draft. A time saved on an edited draft makes the next version without writing to n8n, as I8 does for a draft n8n doesn't hold. A draft's edited version is held by nothing until its own Deploy to live, so nothing writes it to the platform's n8n without that yes.
- **Words.** "Turn it on first" goes. A draft's page says Edit in the sandbox, and Done says "Kept as version N of the draft. Deploy it to live when it’s ready."

**Tests (amended 9 Dec 2026).**

1. platform-api: an Operator with n8n access opens a sandbox copy of a Planner draft. An Approver can't.
2. platform-api: Done keeps the read-back as the draft's next version, still a draft, with nothing written to the platform's n8n, and claims its try on practice systems. A key, a field our blocks never take, or nothing changed, keep nothing, as for a change.
3. platform-api: the draft's Deploy to live asks an Approver, and everyone who edited the draft, and whoever saved its time, is a party. An editor stays an author once it is live, so none of them approves Deploy to live again.
4. platform-api: Roll back to the edited version is refused while n8n never held it.
5. platform-api: a version the safety checker stops is refused at Done, and can't be deployed. Done ends a request for the version before, and keeps nothing when a time was saved while the copy was open. A drafted workflow's draft gets no copy.
6. platform-api: an Approver's yes takes the edited draft live, and its Versions line says what changed.
7. Portal, vitest: a draft's page offers Edit in the sandbox, no page says "Turn it on first", and Done says which version it kept.

## Amended on 17 Dec 2026, as a key's old name stopped Save schedule and Roll back

On 16 Dec 2026 (#551) the platform gave each of its System keys one name in n8n, its system's, such as "Slack". A version stored before then names the same key the old way, such as "The platform's Slack key, posts only". n8n finds a key by its id and type, and writes the key's present name over the old one on every save. We checked this on n8n 2.42.6. So what n8n read back never had the digest of what the platform sent, and Save schedule, Roll back, Undo and Put back the approved version were refused on a workflow nobody had changed.

This is about point 4 of the decision, point 4 of the 2 Dec list, and the 3 Dec line "What the digest covers".

- **What may differ.** Only the display name of one of the platform's own keys, and only from an old name to the present one, by the exact table in `platform_keys.py`. An entry is one n8n credential type with one old name. It counts only on a key id of the two kinds the platform makes.
- **What may not.** Everything else: the key's id and type, every other key and name, and every block, setting, link and time. Any such change is still refused, or turned off by the drift check.
- **Old words.** "Each version the platform writes to its n8n records a run digest: its blocks, how they connect and its settings, as n8n runs them. The workflow's name, sticky notes and pinned output are left out, because n8n runs none of them."
- **New words.** The same, and then: "One of the platform's own keys under its name from before 16 Dec 2026 counts as the same key under its present name."
- **How.** The platform puts the present name on as it writes a stored version to n8n, and as it works out a run digest. The stored version isn't rewritten. Stored run digests and deploy records are worked out again from the platform's own stored document, as ADR 0061's I28 amendment says, so each record still names the deployed version it came from, and a yes on its way stays with that same stored document.
- **Drafted workflows, changes and fixes.** The digest an Approver's yes is bound to covers the whole document, names included, and stays that strict. A draft that has no yes yet takes the present name first, so the Approver sees and approves exactly what goes live. A yes asked for the old document isn't carried to the new one.

**Stronger, the same or weaker: the same.** The name never chose which key a block uses. The id and the type do, and both stay in the digest, so another key put on a block is still caught. The version that goes live does what the approved one did, with the same key. No new path writes to n8n, and nobody who had to approve before is left out.

**Tests (17 Dec 2026).**

1. platform-api: a workflow live since November with the old name saves a new time, rolls back, undoes, is put back, and is deleted and restored. Only the key's name differs in what n8n holds, and the record names the version it came from.
2. platform-api: in the same workflow, another key, a name the platform never gave, or another channel set in n8n still turns it off, and a save n8n keeps differently is still refused.
3. platform-api: another id, another credential type, or any other name is left as it is.
