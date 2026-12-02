---
status: accepted
---

# Drafts are built in the sandbox n8n, and only an Approver's yes moves a version to the platform's n8n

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
