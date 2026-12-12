# Handoff: the drafter branch

Last updated: 13 Dec 2026. Kept by the team lead.

The team lead tests the app by hand and logs each problem here. A teammate picks the next open issue, fixes it with their own AI tool, and marks it done. Give this whole file to your AI tool as its brief.

## How to use this file

- **Team lead:** add a new issue at the top of the Issue log with the template at the end.
- **Teammate:** work the issues marked **Decided, to do**, in the order under the Issue log. **Open** means the team lead hasn't decided yet, so leave it. When you finish one, set its status to Done and add the commit.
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
- A run stops when a step uses a field its data doesn't have (ADR 0064).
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
| I28 | 13 Dec | The review of #462 and #463: a schedule's earlier owner could approve its runs, a declined line hid after a release, Done said nothing changed | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I27 | 13 Dec | What the Fix it for me walk and its last safety review left | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I26 | 12 Dec | Smaller wording, layout and contract leftovers from the 12 Dec walks and safety reviews | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I25 | 12 Dec | The third walk: wrong owner under When after a live change, a draft's empty Done, two reasons for one fact, old declined lines | Merged (#462, #463). Follow-ups: see I28 |
| I24 | 12 Dec | Fix it for me still can't undo a flipped "Newer?" after #460 | Merged (#465), walked 12 Dec |
| I23 | 12 Dec | The 12 Dec real-model walk: claims that weren't true, wrong states and names, and Fix it for me never fixed | Merged (#457, #459, #460, #461). Fix it for me: see I24 |
| I22 | 12 Dec | The 12 Dec walk: Bob's change page shows failed practice cases below Approve, and three wordings are wrong | Merged (#456) |
| I21 | 12 Dec | A practice run that got no answer can't be tried again | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I20 | 12 Dec | Several presses of Deploy to live at the same moment can fail | Partly fixed in `fix/handoff-issues-13-dec` (13 Dec). Presses on one workflow are fixed. 8 presses on 8 different workflows at once still time out |
| I19 | 12 Dec | An approval request can outlive its deploy, and its Teams card can still say Approved | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I18 | 12 Dec | A repo that moves after approval changes what a live workflow reads, and nobody is told | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I17 | 9 Dec | The full e2e suite fails on this branch | Fixed (#429 to #448). `scans` passes after the squash |
| I16 | 9 Dec | The e2e mock model can't draft a fix, so a local walk never sees one succeed | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I15 | 9 Dec | Opening a change again after Fix it for me loses the fix | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I14 | 9 Dec | 15 platform-api tests fail on Windows | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I13 | 9 Dec | False "I didn't follow this part" for "js" in "react js" | Merged (#442), walked 12 Dec |
| I12 | 9 Dec | Drafted workflows not set up are listed on Workflows but not counted | Merged (#444), walked 12 Dec |
| I11 | 9 Dec | `scripts/local-up.sh` stops at the isolation check on Windows | Fixed in `fix/handoff-issues-13-dec` (13 Dec) |
| I10 | 9 Dec | The GitHub check says "didn't answer" for a repo that moved | Merged (#445), walked 12 Dec |
| I9 | 9 Dec | Saving a schedule on a live workflow can turn it off | Merged (#426), walked 12 Dec |
| I8 | 9 Dec | A schedule set on a draft is lost at Deploy to live | Merged (#427), walked 12 Dec |
| I7 | 8 Dec | Run now is hidden in More actions | Done (5e72ee3f) |
| I6 | 8 Dec | A draft has no Test run before Deploy to live | Merged (#419), walked 12 Dec |
| I5 | 8 Dec | Unfinished Planner cards show as extra rows in Workflows | Done (47e4ff04) |
| I4 | 8 Dec | Fix it for me waits for a failed deploy, even when practice already failed | Merged (#420, #452), walked 12 Dec |
| I3 | 7 Dec | A sandbox change doesn't say what changed before Deploy to live | Done (0be3e1ed) |
| I2 | 7 Dec | The Approver's Deploy to live page is too wordy | Merged (#418), walked 12 Dec |
| I1 | 7 Dec | A Planner-built draft can't be edited in the sandbox | Merged (#422), walked 12 Dec |
| I0 | 6 Dec | False "I didn't follow this part" on a release check | Done (65d76dbc) |

**Order (13 Dec):** every fix below is in `fix/handoff-issues-13-dec`, one pull request. I20 is only partly fixed. Next, the team lead walks the branch and decides on the known limits.

### I28: What the review of #462 and #463 found (13 Dec)

- **What the review saw:**
  - Dave took a held schedule over without changing it, so he was its owner but not an author. Carol's change moved the time and went live. Dave was then no longer a party to its runs, and could approve their writes.
  - After a release worked a version's digest out again, a draft's "Bob declined it" line disappeared for the very version Bob declined.
  - A draft's Done said "Nothing changed yet." when the person had changed only what the platform doesn't keep, such as sticky notes.
- **Decision (team lead, 12 Dec):** whoever owned the schedule before stays a party to its runs.
- **Fix:**
  - #469: the earlier owner becomes an author of the version, so they can't approve its runs. As an author, they also can't approve that workflow's other deploys, as every earlier time setter already can't.
  - #468: a release's new digest also updates a deploy that ended without going live. A deploy still on its way keeps its digest, because its approval was asked with it.
  - #467: Done says "Nothing to save." and names what isn't kept.
- **Fixed in this branch:**
  - A live change's Done names sticky notes and moved blocks as not kept, and a kept revision says its time zone isn't kept.
  - A release's new digest of the same stored version keeps a deploy's yes, and moves an ended deploy and a put-back draft's record with it (ADR 0061, amended for I28).
  - Only work in the version in use makes an author. Each version keeps whose work each part is, so a roll back gets earlier authors back, the watchlist lets an old owner go once a new time is live, and a refused save adds nobody. A removal is its maker's work while it stays removed. A takeover's join commits before the schedule saves, so a lost save keeps the old owner a party.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec), with #467, #468 and #469 on `main`

### I27: What the Fix it for me walk and its last safety review left

- **Bob can't see what the AI did.** An AI-fixed change's approval page says only "Changed the note.", which is the net change from the live version. It never says Fix it for me made the candidate, or which block and value it changed. No log line names them either.
- **A pass that skips a step.** The "Nothing new to report" case passes, yet "Nothing to change" never ran. Check which branch that case takes.
- **The model warns on every structured call.** langchain_anthropic logs "structured output via forced tool calling ... not supported when thinking is enabled or on claude-sonnet-5-5". It worked, but check the fallback before any model change.
- **A state that isn't true.** When the platform can't read a workflow's details, a change reads "Trying it on practice systems." with nothing running, and Deploy to live is refused. It fails safe, but it needs its own words.
- **Known limits, recorded:**
  - Opening a change can start its outdated practice run, once per outdated result.
  - A re-run that ends without an answer lets the change deploy, with practice shown as not passed, as before.
  - The deploy's move and a draft's Test run also re-run an outdated result. The move counts as one of the two releases.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec)

### I26: Leftovers from the 12 Dec walks and safety reviews

Each is small. None writes anything or weakens approval. Fix them one PR at a time, into `main`.

- **One state, one wording**
  - A draft waiting for approval reads "Waiting for approval" for everyone. The sketch and ADR 0053 show "Needs you" to an Approver who can decide it. A fix or change on a live workflow has the same gap (team lead: after `main`).
  - Needs you rows for a fix or a change say "from X's draft". Their pages say "a fix from X's request".
  - Versions word one kind of change two ways: "Now runs every day at 9:00." and "Carol changed when it runs from ... to ...".
  - A step is named "Daily 8:00" where the page says "Every day at 8:00".
  - Home writes "React js release check 2 needs your approval" with a capital R.
  - "Who approves: Any Approver but Carol" leaves out Alice after she set the time.
  - Needs you still says "stopped at 10:57" after Bob declined it.
  - A failed case says "It ran to the end." without the branch it took.
  - "Normal run: Passed" shows on a case where the step that does the work never ran. The headline says so, but an Approver may read the case mark as proof.
  - "What I can do" lists "Read Confluence pages: Needs setup" and "Not yet: Confluence." in one card.
  - The fix of a stopped run that gives up says "I found no change that works." even when its change passed every case. True words need a new hand-back reason in the runtime, platform-api and monitoring contracts.
  - A free-form "can't" with no registry entry can still be crossed above a working draft. A Slack cross could contradict a draft that uses n8n's Slack block.
  - "Changed 'Newer?': conditions changed" is vague. Our If layout writes filter options from a newer version, so n8n's editor rewrites them whenever a condition is touched.
- **Settings**
  - "Workflows' own Teams steps use Microsoft Teams above", with no Teams entry above.
  - "Tell posts: Not connected. Emails nobody." is unclear.
  - Team defaults says "Teams has one channel connected" while Systems says "Not connected".
  - Bob's `?tab=how` quietly shows Systems.
  - Edit in the sandbox points to "your Settings page" for the set-password link, which is in the person menu.
- **Screens**
  - On a workflow's page at 390 px, the Steps strip scrolls inside its card and a step card is cut at the edge.
  - A dropped sandbox copy's panel stays beside "the change was dropped" until a reload.
  - An agent message on a run page is cut off ("tell me and I'll...") and invites a reply the page can't take.
  - Deploy to live stays enabled while "Fixing it on practice systems" runs.
  - A workflow page that says "Waiting for approval" has no link to its approval page for Bob.
- **Known limits, recorded**
  - I10: the move ("facebook/react moved to react/react.") shows on the change panel only, not on the approval or run page. A moved repo can't deploy if a platform host never resolves.
  - #460: an existing regex comparison's value can still be changed by a fix, as before. A fix already waiting when #460 merged shows the stricter evidence line.
  - #460: platform-api and agent-runtime must deploy together, because the fix result carries `ran`.
  - #462: if marking a change live keeps failing after its version was published, the deploy gives up at "tested" though n8n runs the new version. This kind of failure was there before.
  - #420: an old fix's coordinator gets its old digest back on a repeat `/revisions` after the change lost the fix. Only the coordinator sees it.
  - The AI model's state goes back to working at the next answered call. Check now makes no paid call (#454).
  - Not seen live yet: #454's refusal words (the model kept answering), the practice tick (no run had every step run), and "You can't approve your own draft" (nobody on the local stack is both an Operator and an Approver).
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec)

### I25: What the third walk found (12 Dec, evening)

- **What the walk saw:** on the code that became #458, as Carol, Alice and Bob, with a working model.
  - After an approved change to a live workflow moved its time, When still named whoever set the old time.
  - On a draft, Done with nothing changed kept a new revision.
  - Carol read "You sent it, and only an Approver can decide it" on the draft card, but "Only an Approver can decide a deploy." on the approval page.
  - "An Approver declined it" stayed after newer versions.
- **Fix:** #462 (When names a live change's maker, and keeps the old owner if the maker is no longer an Operator), #463 (one line per fact on a draft's Done, approval page and declined deploy).
- **Status:** Merged (#462, #463). The review of both found more. See I28.

### I24: Fix it for me still can't undo a flipped "Newer?"

- **What the walk saw:** Carol flipped "Newer?" from is true to is false and pressed Fix it for me. It gave up with "It tried a change the platform can't check." The failed cases named "Nothing to change".
- **Causes found:**
  - The explainer wasn't told where the run turned away, so it blamed the last block that ran.
  - The model retyped the whole plan and changed a setting it wasn't asked to touch, which the scope check rightly refused.
  - Practice results graded by older rules were reused, and a change checked before a rule change never ran again.
  - A fix that gave up kept holding the change, so Fix it for me was never offered again.
- **Fix (#465):**
  - The Fix drafter proposes only changes (block, path, value), and code applies them to the version as it was. ADR 0055 is amended.
  - Stale practice runs again at its first read.
  - A gave-up attempt stops holding the change only when its practice result was run again because it was out of date, at most twice for one version, so a version costs at most three paid attempts.
  - Builder migrations 0057 and 0058. The 0057 downgrade refuses once an attempt was released.
  - Three safety reviews by the strongest model, each "safe to merge" after fixes.
- **Walked:** as Carol on the local stack, Fix it for me fixed the flipped "Newer?" in 1 round, and all 6 cases passed.
- **Status:** Merged (#465)

### I23: What the 12 Dec real-model walk found

- **What the walk saw:** with a working model, as Carol, Alice and Bob.
  - The Planner said it couldn't post in Teams while drafting a workflow that does. Practice showed passed cases for steps no case reached.
  - The maker saw "Needs you" while a draft waited for an Approver, and approval and schedule lines named the wrong person.
  - Fix it for me and Refine it never fixed anything.
- **Fix:** #457 (the Planner and practice claim only what is true), #459 (one state per draft, and the true names), #460 (Fix it for me and Refine it can fix what practice shows, ADR 0055 amended). #461 moved the Home design check off an email part, which a draft now sends.
- **Status:** Merged (#457, #459, #460, #461)

### I22: What the 12 Dec walk found

- **What the walk saw:** found in the walk of I1 to I13, as Carol and Bob, with the stand-in model.
  - Bob's page for a change said "Nothing looks risky." just above Approve and deploy. The failed practice cases sat below the buttons.
  - Bob's page still said "Deploy to live tests it once more first" after he approved.
  - A draft's Versions said "Published again" for an edit kept from the sandbox, though the draft was never live. After it went live, version 1 said "The version it was turned on with", though a later version was turned on.
  - The note on each n8n workflow said an Approver says yes "in Teams". It is in the Portal since #439.
- **Expected:** Bob reads the practice run, failed cases too, before the buttons, as on a draft's page. The other words say what is true.
- **Status:** Merged (#456)

### I21: A practice run that got no answer can't be tried again

- **What the walk saw:** when the practice systems were busy and didn't answer, the change said nothing was tried, with no Try again. Pressing Done again kept that result. Deploy to live was still allowed.
- **Expected:** Try again, and Done runs practice again.
- **Decision (team lead, 12 Dec):** after `main`. It is rare, and nothing unsafe happens.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec)

### I20: Several presses of Deploy to live at the same moment can fail

- **What the team lead saw:** not seen by the team lead. Found in the safety review of #441: 7 presses of Deploy to live at the same moment use up the platform's database connections, and some of them fail after 30 seconds. It was there before #441.
- **Expected:** each press is answered, or says at once that the platform is busy.
- **Decision (team lead, 12 Dec):** log it as a known issue, and fix it after `main`. It takes many presses at once, and nothing wrong goes live.
- **Still open after `fix/i20-busy-deploy-presses` (13 Dec):** presses on one item now wait their turn without a connection, and each is answered. Presses on 8 different items at the same moment still wait 30 seconds, because each press takes up to two more connections while it holds its own. The fix is to do each press's work on the connection it holds. That reaches every Deploy to live path and the order #441 relies on (the deploy is saved before its request is sent), so it is a change of its own. The test is in `test_one_deploy_request.py`, marked as a known failure.
- **Status:** Partly fixed in `fix/handoff-issues-13-dec` (13 Dec). Presses on one workflow are fixed. 8 presses on 8 different workflows at once still time out, kept as a strict xfail test

### I19: An approval request can outlive its deploy

- **What the team lead saw:** not seen by the team lead. Found in the safety review of #441. It takes two things: the platform restarts just after it sent the request, and by then the draft has changed or the person who pressed is no longer an Operator.
  - If Bob had already said yes, nothing goes live and the approval page says why, but the Teams card still says Approved.
  - If Bob hadn't decided, the request stays in his Needs you, and a yes on it does nothing.
- **Expected:** the request ends when its deploy does, and the Teams card says so. Nothing wrong goes live either way.
- **Decision (team lead, 11 Dec):** log it as a known issue. It was there before #441.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec)

### I18: A repo that moves after approval changes what a live workflow reads

- **What the team lead saw:** not seen by the team lead. Found while fixing I10. When a GitHub repo moves after Bob approved a workflow, the live workflow reads the new one, and only the watchlist says so. If someone else takes over the old name, the workflow reads their repo.
- **Expected:** a person is told that the repo moved, or the workflow stays on the repo that was approved.
- **Decision (team lead, 12 Dec):** fix it after `main`. It only affects what is read: a write that asks an Approver still asks. Showing or pinning the repo needs an ADR first.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec), by ADR 0065

### I17: The full e2e suite fails on this branch

- **What the team lead saw:** the e2e, browser e2e and DAST jobs run only on a push to `main` or when started by hand, never on a pull request, so they had never run on this branch. A manual run (Actions, CI, Run workflow, on this branch) found 24 failing API tests. #423 and #424 fixed the two shared causes. Run 48242290482 still fails 11 API tests, 4 setups and about 37 browser tests. DAST passes. The causes below are separate. A failed run's own words now show in the e2e output.
- **Decision (team lead, 9 Dec):** fix them on this branch, one pull request per cause, before it goes to `main`.
- **What to build:** for each cause, decide whether the test is out of date or the platform is wrong, and fix that one. Never loosen a safety check to make a test pass.
  1. The watchlist is turned off as "changed outside the platform" after the n8n tests run (`test_n8n_draft`, `test_n8n_engine`, `test_n8n_keys`, `test_n8n_versions`). Later runs get 409 "It was changed outside the platform, so it was turned off", so `test_rejected`, `test_safety` (stale digest) and `test_watchlist` fail. Find which test changes the watchlist's n8n workflow, or what makes the platform think it changed.
  2. `test_failure_retry`: a run that failed because GitHub was down is marked `retryable: False`. The test expects True.
  3. `test_confluence` (4 setup errors): `POST /api/v1/agent-cards` answers 422 "Add a Confluence page detail, so the agent knows which page it may read." The test's card has no page detail.
  4. `test_agent_cards` (4): Deploy to live answers 409 "Fix 1 check first" for the GitHub outage card. The Planner answers `new_agent` where the test wants `cannot_do`. The stale-bug agent lists no bugs where the test wants MOCK-3 and MOCK-4. The second run's words say "created on or after 9 Dec (the last run)", which the test says must not be there.
  5. `test_invariants::test_p5_a_block_added_in_n8n_with_no_pin_never_runs_in_a_test_run`: the words use curly quotes, “Post the release”, and the test looks for straight ones.
  6. `test_n8n_draft::test_set_up_keeps_a_layout_that_only_deploy_to_live_puts_in_n8n`: its deploy ends `test_failed`.
  7. `test_n8n_engine::test_publisher_cannot_approve`: n8n's Schedule Trigger didn't fire, so the run was started by a person, not the schedule.
  8. `test_old_engine_move`: the moved workflow has no grade where the test wants `can_run`.
  9. Browser e2e: mostly text and visibility checks (`toContainText`, `toBeVisible`), plus two 409 "This workflow isn’t on yet" and two "her request went to the other Approvers". Open the Playwright report the job uploads.
- **Progress (11 Dec):**
  - Causes 1 to 7 are fixed. A CI run with all of them passed the whole API suite: 56 passed, 0 failed (run 48592970497).
    - 1: GitHub's User is optional, so a renewal keeps GitHub's account (#429).
    - 2, 3, 5, 7: the tests were out of date (#431).
    - 4: a test run no longer counts as the last run (#432).
    - 6: Deploy to live now says its test run needs an AI model (#433).
  - Cause 8 was a platform bug: a workflow moved off the old engine was refused until its deploy record was filled in (#434).
  - Cause 9, the browser tests, mostly expected a workflow to run without Deploy to live:
    - The run page and Settings specs (#430), Planner Home (#438), and Workflows, Explain, drafted workflow and the design rules (#447).
    - They also showed platform faults, now fixed: no crosses above a drafted card (#438), lists shown as raw text in What the run read (#436), two approval requests from one press (#441, ADR 0061 amended), and a schedule saved from an old page replacing a teammate's on a draft (#447).
  - The drafted workflow tests that failed half the time wait for the sandbox copy now (#437, #440).
  - **The whole suite passes** (run 48841139492): API e2e 56 passed, browser 298 passed, DAST and both simulation jobs passed. The browser tests run in five parts now (#448).
  - 5 browser tests are skipped: 4 need a linked sandbox n8n editor, which the test stack doesn't start, and 1 runs only while the approval switch is planned. Walk the In n8n tabs by hand.
- **Done when:** a manual CI run of this branch passes e2e, browser e2e and DAST. The key-shape commit scan still lists 6 values from old commits. Leave those, because the branch goes to `main` as one squashed commit, which passes it.

### I16: The e2e mock model can't draft a fix

- **What the team lead saw:** found while walking I4, on the local stack with the e2e mock model and `SIMULATION_MODEL=on`. As Carol, on a change whose practice cases failed, Fix it for me showed and started. The mock model answered the fix's first turn in words, with no tool call, so the fix handed back at once with "I couldn't fix it. Nothing it tried passed every case." The same is true of Refine it and of Fix it for me on a stopped run.
- **Expected:** the mock model has a script for a fix, so a local walk or an end-to-end test can see a fix succeed and then Deploy to live.
- **Screenshot:** none.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec)

### I15: Opening a change again after Fix it for me loses the fix

- **What the team lead saw:** found while building I4, not seen in the app yet. As Carol, a change whose practice cases failed was fixed by Fix it for me, so its candidate is now the fixed version. Pressing Edit in the sandbox on the change opens Carol's own sandbox copy as Done read it, without the fix. Done then reads that copy back, so the fix is gone unless Carol makes it again by hand.
- **Expected:** opening the change again puts the fixed version in the sandbox copy, or the panel says first that the fix will be lost.
- **For whoever fixes it:** `Changes.open` clears `refined_by` on reopen, which is right only while the sandbox copy never gets the fix. If the fix puts the fixed version into the copy, that line must stop clearing `refined_by`, or the person who asked for the fix could approve it.
- **Screenshot:** none.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec)

### I14: 15 platform-api tests fail on Windows

- **What the team lead saw:** not seen by the team lead. Found while checking I3: `uv run pytest -q -p no:randomly` in `platform-api` on Windows 11 ends with 15 failed. The same 15 fail on an untouched `spike/drafter-anything`, so no fix caused them. They are in `test_ready.py` (7), `test_team_time_zone.py` (2), `test_app_start.py`, `test_bootstrap.py`, `test_contracts.py::test_every_fixture_file_has_a_parser`, `test_n8n_api.py`, `test_no_raw_block_types.py` and `test_teams_announce.py`. The causes seen are Windows ones: psycopg can't run on the Proactor event loop, and fixture paths read with `\` where the test expects `/`.
- **Expected:** the suite passes on Windows as it does in CI, or those tests are marked to run on Linux only.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec)

### I13: False "I didn't follow this part" for "js" in "react js"

- **What the team lead saw:** seen by a teammate on the I5 walk. As Carol, asked the Planner "i would like to keep track of the react js version". The card watches "New releases of react" and also shows a can't row: "js", "I didn't follow this part.", with Ask about this. The Watch line already covers "react js", as in I0.
- **Decision (team lead, 9 Dec):** fix it the way I0 was fixed.
- **What to build:** a word the Watch line already covers, such as "js" after a software name, never becomes a can't row. Add tests beside I0's (commit 65d76dbc).
- **Done when:** "i would like to keep track of the react js version" shows the Watch line and no can't row.
- **Merged (#442, 11 Dec).** "js" straight after a software's name is part of the name, so the Watch line says "New releases of react js". "native" and "security" still come back crossed. Still to do: the browser walk as Carol.

### I12: Drafted workflows not set up are listed on Workflows but not counted

- **What the team lead saw:** seen by a teammate while fixing I5. I5 took the Planner's saved cards off Workflows. A workflow the AI drafter made that is not set up yet (pill Draft, Waiting for approval or In n8n) is still a row under All workflows, but the rail's Workflows count leaves it out (it counts only real workflows). With one, the list and the count disagree.
- **Decision (team lead, 9 Dec):** list it and count it. A drafted workflow in progress is real work, so it stays on Workflows and the rail counts it.
- **What to build:** the rail's Workflows count equals the rows each person sees on Workflows (principle 7). Today the server counts only real workflows (`workflows=len(use_cases)` in `platform-api/src/platform_api/builder/home.py`). An Approver who isn't an Operator sees no drafted rows, so their count leaves them out.
- **Done when:** with one live workflow and one drafted workflow, Carol sees 2 rows on Workflows and the rail says 2. Bob's count matches his own list.
- **Merged (#444, 11 Dec).** The count uses the list's own rule, so each person's number is the rows they see. Still to do: the browser walk as Carol and Bob.

### I11: `scripts/local-up.sh` stops at the isolation check on Windows

- **What the team lead saw:** seen by a teammate on Windows (Git Bash). `scripts/local-up.sh` builds and starts the stack, then fails at "Check the sandbox holds no real key and reaches only the mocks" with "could not render deploy\compose.simulation.yaml: ... The process cannot access the file because it is being used by another process." The steps after it (the smoke checks) don't run. The Portal and the API still answer.
- **Expected:** the check runs on Windows as it does elsewhere. The cause looks like `tempfile.NamedTemporaryFile` in `scripts/simulation_isolation.py` (around line 1187), which Windows won't let docker open while Python holds it.
- **Status:** Fixed in `fix/handoff-issues-13-dec` (13 Dec). See the known limits for `scripts/test_local_up.py`

### I10: The GitHub check says "didn't answer" for a repo that moved

- **What the team lead saw:** seen by a teammate. As Carol, a release check of `facebook/react` (the repo moved to `react/react` on GitHub) gets the check "GitHub didn't answer, so I can't check facebook/react." every time, so Deploy to live never shows. GitHub answers with a redirect, and the platform's check doesn't follow it. Without a key, a repo that didn't move, such as `langchain-ai/langgraph`, passes.
- **Decision (team lead, 9 Dec):** follow the move, and say so.
- **What to build:** when GitHub answers that a repo moved, the check follows it and passes if the new repo answers. The check says once that the repo moved and names the new one, for example "facebook/react moved to react/react." It never says GitHub didn't answer when GitHub did. Make sure the workflow's own runs read the new repo too, not only the check.
- **Done when:** as Carol, a facebook/react release check passes its checks, says it moved to react/react, and its first run reads react's releases.
- **Merged (#445, 11 Dec).** The check passes and says "facebook/react moved to react/react." A redirect is followed only on GitHub's own host. The workflow's own runs read the new repo.
  - Limit: if one of the platform's own servers can't be found on the network, a moved repo still can't deploy. The check says why. Getting around it would loosen a safety rule.
  - Limit: the Approver's page names facebook/react and doesn't say it moved.
  - Still to do: the browser walk as Carol.

### I9: Saving a schedule on a live workflow can turn it off

- **What the team lead saw:** seen by a teammate, after I8. As Carol, on the live workflow from I8 (no schedule), set Every day at 8:00 under When and pressed Save. The page said "Saved.", but no new version was published. About 40 seconds later the workflow was turned off: "changed in n8n outside the platform", with "Now runs every day at 8:00. Added Daily 8:00." The save wrote the trigger into n8n, then compared the new schedule with the stale one left from the draft (8:00), saw no change, and published no version. The sweep then took the platform's own write for an outside change.
- **Decision (team lead, 9 Dec):** fix it first. A save must never turn a workflow off.
- **What to build:** saving a schedule on a live workflow's page always publishes a new version and keeps the workflow on. Compare the new schedule with the live version's, never a stale one left from the draft. Don't loosen the sweep's outside-change check: the fix is that the platform's own write becomes a version, not that the sweep lets more through.
- **Steps:** test first. The outside-change check is a safety rule, so get a safety review before it merges.
- **Done when:** as Carol, on a live workflow with a stale draft schedule (the I8 set-up), set Every day at 8:00 and press Save. A new version appears, Versions lists the change, and the workflow is still on after a sweep.
- **Merged (#426, 10 Dec)** after a Fable safety review. A live workflow's save compares against the schedule of the version in use, and anything the platform writes to n8n is always a new version. The sweep's check is unchanged. Still to do: the browser walk as Carol.

### I8: A schedule set on a draft is lost at Deploy to live

- **What the team lead saw:** seen by a teammate. As Carol, made a release check draft with no time, set Every day at 8:00 under When on the draft's page, pressed Deploy to live, and Bob approved. The draft's page said "Every day at 8:00". The live workflow has no schedule ("Runs only when you press Run now."). Bob's approval page doesn't say when it runs, so he can't catch it. A schedule saved on a draft that isn't in n8n yet goes only to `orchestration.schedules`, and Deploy to live moves version 1's document, which has no Schedule Trigger (`_layout` in `platform-api/src/platform_api/builder/planner_deploys.py`). A time the Planner knows when it lays out the draft is in that document, so the Home path may not hit this.
- **Decision (team lead, 9 Dec):** fix it second, after I9. One source for the schedule (principle 7).
- **What to build:** the schedule the draft's page shows goes into the version before an Approver is asked, so Bob approves exactly what goes live. His When row (I2) then shows it, and the live workflow runs on it.
- **Steps:** test first. This changes the version that Deploy to live sends, so get a safety review before it merges.
- **Done when:** as Carol, set Every day at 8:00 on a draft with no time and press Deploy to live. Bob's page says When "Every day at 8:00". After his yes, the live workflow's page says the same, and it runs at 8:00.
- **Merged (#427, 10 Dec)** after a Fable safety review. The time goes into the draft's version, which Deploy to live sends, and the draft page reads it from there.
  - A time saved after the press ends the waiting request, so nothing goes live, and Carol presses again.
  - Whoever saved the time can't approve it.
  - Gap: a draft already in n8n doesn't yet record who saved its time.
  - Still to do: the browser walk as Carol and Bob.

### I7: Show Run now as its own button

- **What the team lead saw:** as Carol, on a live workflow's page, Run now is inside the More actions menu.
- **Where:** `portal/src/screens/workflows/WorkflowPage.tsx` (the menu items, around line 306).
- **Decision (team lead, 8 Dec):** Run now should not be hidden.
- **What to build:** on a live workflow that an Operator may run, show Run now as a visible button beside Pause, and take it out of More actions. Keep one primary action per state (principle 3): pick which button leads and say why in the PR.
- **Done when:** Carol sees Run now next to Pause without opening a menu, and Bob (Approver only) doesn't see it.
- **Review (team lead, 9 Dec, #415):** Run now leads on a scheduled workflow too. Before it merges, move Run now out of More actions in the chat-first sketch as well.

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
- **Review (team lead, 9 Dec, #416):** with the rows gone, a card saved by New chat can't be reached anywhere. Keep saving unfinished cards, and list them on Home near the chat, apart from the workflow count. Each one can be reopened and discarded there. Draw it in the sketch first. Change the three lines that still say the draft is on Workflows (in `ChatProvider.tsx`, `SetupCard.tsx` and `Building.tsx`).
- **Also done when:** after New chat, Carol finds the unfinished card on Home, reopens it, and can discard it.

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
- **Status:** Merged (#420, then #452). #452 passes `SIMULATION_MODEL` to platform-api in `deploy/compose.yaml`, so the button can be turned on there, and stops the panel saying "Fixed" when the fixed version fails a case as it is checked again.
- **Real-model walk (12 Dec):** on #450, a second build of I4 that was closed once #420 merged. Claude Sonnet 5.5 fixed two broken changes in one round each (6 of 6 cases), at $0.16 to $0.18 a fix. The person who asked for a fix couldn't approve its Deploy to live, and Bob could.
- **Walk (12 Dec):** #420 and #452 together, with the stand-in model. Under 4 of 6 failed cases Carol saw the offer and Bob didn't. The stand-in can't draft a fix (I16), so the fix gave up, and a second press said it was tried already. Carol couldn't approve the Deploy to live, and Bob could.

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
- **Review (team lead, 9 Dec, #417):** keep the platform's own line ("Now runs every day at 9:00."), not the sample words above, so every page says the same thing (principle 7).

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
- **Review (team lead, 9 Dec, #418):** keep the platform's own words, not the sample words above. Before it merges, show the practice tick only when every case passed.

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

## Known limits after 13 Dec

- n8n's own GitHub block still reads a repository by its name. Only our blocks read it by the id that was approved (ADR 0065).
- Each pinned read makes two GitHub calls.
- The free-form "can't" crossing a working draft needs a design choice.
- "Daily 8:00", "Now runs…" and "stopped at 10:57" stay as recorded.
- `scripts/test_local_up.py` fails 18 checks on Windows. It is not confirmed whether its bash reaches WSL.
- A draft's authors grow until it first goes live. The team lead kept this, and it fails closed.
- A schedule takeover's join takes a second database connection while the workflow lock is held, so many saves at once could wait for the pool (fails closed, like I20's cross-workflow case).
- langchain_anthropic still warns on every structured call to claude-sonnet-5-5, because it only offers the tool there. Claude's own structured output (`json_schema`) was refused by the AI Singapore gateway on 13 Dec, so every model stays on the tool call.
- A withdrawn deploy's Teams card says only "Nothing went live."

## Other open items

- This branch is merged into `main` as #458 (6fec7a70a, 12 Dec), one squashed commit. New work goes into `main`. Pull request checks skip the full browser suite, so start a full run on the branch (`gh workflow run ci.yml --ref <branch>`, about 50 minutes) before a merge into `main`.
- This branch has not been deployed to Azure. Deploying it needs the team lead's yes.
- The full CI run of #458 passed every job, the commit scan included (run 48981960256). Update your branch from `main`, and a red check on your pull request is then yours to fix.

## Template for a new issue

```md
### I<n>: <short title>

- **What the team lead saw:** <screen, who you acted as, what you pressed, what you saw>
- **Expected:** <what should happen>
- **Screenshot:** <file in docs/handover/screens/, if any>
- **Status:** Open
```
