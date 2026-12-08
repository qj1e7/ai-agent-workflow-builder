# Handoff: the drafter branch

Last updated: 7 Dec 2026. Kept by the team lead.

The team lead tests the app by hand and logs each problem here. A teammate picks the next open issue, fixes it with their own AI tool, and marks it done. Give this whole file to your AI tool as its brief.

## How to use this file

- **Team lead:** add a new issue at the top of the Issue log with the template at the end.
- **Teammate:** work the open issues from the top. When you finish one, set its status to Done and add the commit.
- **AI tools:** read `AGENTS.md`, `docs/design/ai-native-principles.md` and the ADRs named in the issue before you change code.

## Start here

All the work is on the branch `spike/drafter-anything`. It is not on `main` yet.

```sh
git fetch origin
git switch spike/drafter-anything
cp deploy/.env.example deploy/.env   # ask the team lead for values; never commit .env
scripts/local-up.sh                  # builds and starts the app and the sandbox n8n, then runs smoke checks
```

- Portal: http://localhost:8080. Local mode lets you act as the seeded people (see `platform-api/src/platform_api/auth.py`): alice is an Operator and an Approver, bob is an Approver, carol is an Operator with n8n access.
- Sandbox n8n editor: http://sandbox.localhost:5690. It has practice keys only.
- Teams from Settings needs `TEAMS_FLOW_HOSTS` in `deploy/.env` (your Power Automate host).

## What the branch adds

- The Planner takes any request. What the rules can't lay out goes to an AI drafter that builds a real n8n workflow (ADRs 0057, 0059, 0060).
- Drafts are built in a separate sandbox n8n and tried on practice cases (ADR 0058).
- One approval, at Deploy to live, with a Settings switch to turn it off (ADR 0061).
- Fix it for me, also for a change whose test run failed (ADR 0055).
- Operators connect Teams on Settings (ADR 0063).
- ADR 0062 (practice runs read the real systems) is written but on hold. Don't build it.

## Rules for every fix

- Write a failing test first, then the fix. Run the whole suite of each package you touched:
  - platform-api: `uv run pytest -q -p no:randomly`, `uv run ruff check`, `uv run pyright`, `uv run lint-imports`
  - agent-runtime: `uv run pytest -q`, `uv run ruff check`, `uv run pyright`
  - portal: `npm run generate`, `npx tsc -b`, `npx eslint .`, `npx vitest run`
- Keep the safety rules: only a deployed version runs, nobody approves their own work, a test run writes nothing, and approval stays at Deploy to live.
- Anything that touches approval, the safety checker, or a new way to write to n8n needs an ADR change first, then a safety review by the strongest model before it merges.
- Words on screens: short and clear, one wording per fact, no HTTP codes, no em dashes, names from `GLOSSARY.md`.
- Before you say an issue is done, walk it in a browser as each role it touches.
- Never put keys, tokens or passwords in code, logs, issues or this file.

## Issue log

| ID | Date | Issue | Status |
|---|---|---|---|
| I11 | 9 Dec | `scripts/local-up.sh` stops at the isolation check on Windows | Open |
| I10 | 9 Dec | The GitHub check says "didn't answer" for a repo that moved | Open |
| I9 | 9 Dec | Saving a schedule on a live workflow can turn it off | Open |
| I8 | 9 Dec | A schedule set on a draft is lost at Deploy to live | Open |
| I7 | 8 Dec | Run now is hidden in More actions | Done (5e72ee3f) |
| I6 | 8 Dec | A draft has no Test run before Deploy to live | Decided, to do |
| I5 | 8 Dec | Unfinished Planner cards show as extra rows in Workflows | Decided, to do |
| I4 | 8 Dec | Fix it for me waits for a failed deploy, even when practice already failed | Decided, to do |
| I3 | 7 Dec | A sandbox change doesn't say what changed before Deploy to live | Decided, to do |
| I2 | 7 Dec | The Approver's Deploy to live page is too wordy | Decided, to do |
| I1 | 7 Dec | A Planner-built draft can't be edited in the sandbox | Decided, to do |
| I0 | 6 Dec | False "I didn't follow this part" on a release check | Done (65d76dbc) |

### I11: `scripts/local-up.sh` stops at the isolation check on Windows

- **What the team lead saw:** seen by a teammate on Windows (Git Bash). `scripts/local-up.sh` builds and starts the stack, then fails at "Check the sandbox holds no real key and reaches only the mocks" with "could not render deploy\compose.simulation.yaml: ... The process cannot access the file because it is being used by another process." The steps after it (the smoke checks) don't run. The Portal and the API still answer.
- **Expected:** the check runs on Windows as it does elsewhere. The cause looks like `tempfile.NamedTemporaryFile` in `scripts/simulation_isolation.py` (around line 1187), which Windows won't let docker open while Python holds it.
- **Status:** Open

### I10: The GitHub check says "didn't answer" for a repo that moved

- **What the team lead saw:** seen by a teammate. As Carol, a release check of `facebook/react` (the repo moved to `react/react` on GitHub) gets the check "GitHub didn't answer, so I can't check facebook/react." every time, so Deploy to live never shows. GitHub answers with a redirect, and the platform's check doesn't follow it. Without a key, a repo that didn't move, such as `langchain-ai/langgraph`, passes.
- **Expected:** the check follows the move, or says the repo moved and names the new one. It never says GitHub didn't answer when GitHub did.
- **Status:** Open

### I9: Saving a schedule on a live workflow can turn it off

- **What the team lead saw:** seen by a teammate, after I8. As Carol, on the live workflow from I8 (no schedule), set Every day at 8:00 under When and pressed Save. The page said "Saved.", but no new version was published. About 40 seconds later the workflow was turned off: "changed in n8n outside the platform", with "Now runs every day at 8:00. Added Daily 8:00." The save wrote the trigger into n8n, then compared the new schedule with the stale one left from the draft (8:00), saw no change, and published no version. The sweep then took the platform's own write for an outside change.
- **Expected:** a schedule saved on the page is published as a new version and the workflow stays on. On a workflow with no stale schedule the same save works (version 2, stays on).
- **Status:** Open

### I8: A schedule set on a draft is lost at Deploy to live

- **What the team lead saw:** seen by a teammate. As Carol, made a release check draft with no time, set Every day at 8:00 under When on the draft's page, pressed Deploy to live, and Bob approved. The draft's page said "Every day at 8:00". The live workflow has no schedule ("Runs only when you press Run now."). Bob's approval page doesn't say when it runs, so he can't catch it. A schedule saved on a draft that isn't in n8n yet goes only to `orchestration.schedules`, and Deploy to live moves version 1's document, which has no Schedule Trigger (`_layout` in `platform-api/src/platform_api/builder/planner_deploys.py`). A time the Planner knows when it lays out the draft is in that document, so the Home path may not hit this.
- **Expected:** the version that goes live runs on the schedule the draft's page shows, and the approval page says when it runs (as I2 asks). One source for the schedule, so the pages never disagree (principle 7).
- **Status:** Open

### I7: Show Run now as its own button

- **What the team lead saw:** as Carol, on a live workflow's page, Run now is inside the More actions menu.
- **Where:** `portal/src/screens/workflows/WorkflowPage.tsx` (the menu items, around line 306).
- **Decision (team lead, 8 Dec):** Run now should not be hidden.
- **What to build:** on a live workflow that an Operator may run, show Run now as a visible button beside Pause, and take it out of More actions. Keep one primary action per state (principle 3): pick which button leads and say why in the PR.
- **Done when:** Carol sees Run now next to Pause without opening a menu, and Bob (Approver only) doesn't see it.

### I6: Test run on every draft

- **What the team lead saw:** as Carol, on a Planner-built draft before Deploy to live, there is no Test run button.
- **Cause:** Test run on a draft is offered only after its Deploy to live test failed (`deployable && testAgain` in `portal/src/screens/workflows/DraftActions.tsx`, ADR 0061's 6 Dec amendment).
- **Decision (team lead, 8 Dec):** offer Test run on every draft, before Deploy to live.
- **What to build:** Test run on any draft an Operator owns or may change. It runs on practice systems only, writes nothing, and shows its result in plain words. Deploy to live and its approval stay as they are.
- **Steps:** amend ADR 0061 first (a test run of a draft no longer needs a failed deploy), then build test first and get a safety review that a test run still writes nothing (P5). Walk it as Carol.
- **Done when:** Carol can press Test run on a fresh draft, sees the practice result, and nothing is written anywhere real.

### I5: Unfinished Planner cards show as extra rows in Workflows

- **What the team lead saw:** as Carol, after asking the Planner twice about react js and pressing Set up once, Workflows showed three "react js release check" rows.
- **Cause:** each Planner card that isn't set up is kept as a saved draft (`builder.drafts`), and the Workflows page lists those beside real workflows (`useDrafts` in `portal/src/screens/workflows/WorkflowsPage.tsx`).
- **Decision (team lead, 8 Dec):** keep unfinished cards in the Home chat only. Workflows lists only real workflows.
- **What to build:** drop the saved-draft rows from Workflows (and from its counts, so the rail count agrees). The card stays in the chat with its Set up button. Check nothing else reads those rows for a count.
- **Done when:** after two Planner answers and one Set up, Workflows shows one react js row, and the rail count says 1.

### I4: Offer Fix it for me when a change's practice cases fail

- **What the team lead saw:** as Carol, a sandbox change of the live react js workflow with a broken "Newer?" block. The panel said "Tried 6 cases on practice systems: 3 passed." with each failure ("It failed at "Newer?". n8n said: Referenced node doesn't exist."). There was no Fix it for me. Today it appears only after Deploy to live, an Approver's yes, and a failed test run.
- **Cause:** Fix it for me on a change is offered only for a change whose deploy test run failed (ADR 0055, 6 Dec amendment, decision 4). A failed practice check doesn't offer it, and Deploy to live is still allowed (`_why_not_deploy` in `platform-api/src/platform_api/builder/changes.py` only waits on the checks).
- **Decision (team lead, 8 Dec):** offer Fix it for me as soon as the practice cases fail, beside the failures.
- **What to build:**
  1. When a checked change has failed practice cases, show Fix it for me in the change panel, under the failures.
  2. The fix starts from the change's own copy (the version the cases ran), proves itself on the same cases, and comes back as the next read-back of that change. Nothing goes live without Deploy to live and its one approval.
  3. Keep Fix it for me after a failed deploy test run as it is.
- **Steps:** this widens when Fix it for me runs, so amend ADR 0055 first, then build test first and get a safety review (no write, approval stays at Deploy to live, nobody approves their own fix). Walk it as Carol, then Bob.
- **Done when:** Carol sees Fix it for me beside the 3 failed cases, the fix's read-back passes all 6, and Deploy to live still needs Bob.

### I3: Show what changed before Deploy to live

- **What the team lead saw:** as Carol, made a sandbox copy of the live react js workflow, changed the Schedule block from 8:00 to 9:00 in n8n, and pressed Done in the sandbox. The panel said "Checked on practice systems. Deploy it to live when it's ready." and "Tried 6 cases on practice systems: 6 passed." Nothing said what changed, and the page below still shows 8:00 (the live version), which looks like the change was lost. The copy did read back 9:00.
- **Cause:** "See what changed" is drawn only once the change is sent for approval (`change.state === 'sent'` in `portal/src/screens/workflows/Change.tsx`), and it opens the Approver's page.
- **Decision (team lead, 7 Dec):** show the changes in the panel before Deploy to live.
- **What to build:**
  1. After Done in the sandbox, the change panel shows one short line per change under the practice result, for example "Changed: time 8:00 to 9:00."
  2. Use the same comparison the Approver's page uses (see `changes_between` in `platform-api/src/platform_api/builder/versions.py`), so both pages always say the same thing (principle 7). Add it to the change view from the API if it isn't there.
  3. When nothing changed, say "Nothing changed yet." and don't offer Deploy to live.
  4. Keep it short: no heading, no diff of raw n8n settings.
- **Steps:** draw it in the chat-first prototype first, then build it test first. Walk it as Carol: change the time, press Done, read the line, then Deploy to live and check the Approver's page lists the same change.
- **Done when:** Carol sees "Changed: time 8:00 to 9:00." before pressing Deploy to live, and Bob's page lists the same change.
- **Seen again:** 8 Dec test run, step E3.

### I2: The Approver's Deploy to live page is too wordy

- **What the team lead saw:** as Bob, opening Carol's react js deploy. The page says "needs your approval" twice (the badge and "This needs your approval to go live."), puts a heading over "Nothing looks risky", and ends with a long "Who approves changes" paragraph. Too many words and too many text styles.
- **Where:** `portal/src/screens/drafted/DeployApprovalPage.tsx`, words in `portal/src/screens/drafted/drafted.ts` (`NEEDS_YOUR_APPROVAL`, `WHO_APPROVES_A_PROPOSAL`).
- **Decision (team lead, 7 Dec):** the three-line summary layout:

  ```text
  From Carol's draft          (Needs your approval)
  react js release check

  When      Every day at 8:00
  Does      Checks react/react for a new release
  Changes   1 Jira ticket in MOCK, after an
            Approver's yes. Nothing else.

  ✓ Nothing looks risky   ✓ Practice check passed

  [ Approve and deploy ]  [ Decline ]
  ▸ Details
  ```

- **What to build:**
  1. Keep the badge, drop the line "This needs your approval to go live."
  2. Three rows, When, Does and Changes, read from the version being approved, not from the AI's summary (principle 6). Changes lists every write and says "Nothing else." only when there is no other write.
  3. Risk and practice as two short ticks. When something is risky, show each risk as its own line in place of the tick, never hidden.
  4. Move "Who approves changes" and the per-run approval words into Details.
  5. One text size for the rows, one muted size for labels. No extra headings.
- **Steps:** draw it in the chat-first prototype first (`docs/design/chat-first/prototype.html`), then build it. Keep the existing tests that the page names what can't happen and who may approve. Walk it as Bob, and as Carol (who must not see Approve).
- **Done when:** Bob sees the page above for the react js deploy, and a risky deploy still shows each risk.

### I1: Edit in the sandbox for a Planner-built draft

- **What the team lead saw:** on a draft made by the Planner ("react js release check"), there was no way to open its blocks in the sandbox n8n. The only sandbox button nearby, Build it in the sandbox on the Workflows page, starts an empty workflow, so it looked like the edit had lost all the blocks.
- **Cause:** the platform refuses a sandbox copy of a draft: `TURN_ON_FIRST` in `platform-api/src/platform_api/builder/changes.py` ("Turn it on first. A draft can't be changed through a sandbox copy."). Today a person must deploy to live first, then make a sandbox copy.
- **Decision (team lead, 7 Dec):** allow it.
- **What to build:**
  1. The draft's workflow page offers **Edit in the sandbox**. It opens the draft's own blocks in the sandbox n8n.
  2. **Done in the sandbox** brings the result back as the next revision of the same draft. It runs the same checks and practice cases as any draft.
  3. **Deploy to live** then works as usual, with its one approval and test run.
  4. Remove the old "Turn it on first" wording. The app now says "Deploy to live".
- **Steps:** amend ADR 0058 first (a new path that writes to the sandbox n8n). Build test first. Get a safety review. Walk it in the browser as carol (Operator) and bob (Approver).
- **Done when:** carol opens the react js draft in the sandbox, changes a block, presses Done, sees the new revision with its practice result, and bob approves Deploy to live.

### I0: False "I didn't follow this part" on a release check (done)

- **What the team lead saw:** "i would like to keep track of the react js version" showed a can't row, although the card's Watch line covered it.
- **Fix:** a lone "I" was not in the watch words. Added "i" and "i'd" to `WATCH_WORDS` in `agent-runtime/src/agent_runtime/answers.py`, with 7 tests (commit 65d76dbc).
- **Left open:** "...and its security advisories" goes down the vulnerabilities path and also flags the first clause. This was there before the fix.

## Other open items

- Merging this branch into `main`. It is very large (about 1,450 commits), so plan it as a few pull requests. The team lead decides when.
- This branch has not been deployed to Azure. Deploying it needs the team lead's yes.

## Template for a new issue

```md
### I<n>: <short title>

- **What the team lead saw:** <screen, who you acted as, what you pressed, what you saw>
- **Expected:** <what should happen>
- **Screenshot:** <file in docs/handover/screens/, if any>
- **Status:** Open
```
