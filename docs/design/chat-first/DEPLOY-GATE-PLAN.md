# Deploy gate build plan

This plan builds ADR 0061 on the code at `e5aa9c58`, the branch `design/connections` with `spike/drafter-anything` merged in.
After it, a version reaches the platform's n8n only through Deploy to live, and an Approver who is not a party approves it unless an Approver turned the approval switch off.
A run waits for an Approver only at an Ask an Approver step, Operators may use any block n8n loads, and the safety checker explains instead of refusing.
Every unit keeps the app working and keeps the five safety properties under "Hold the safety properties after every unit" true.
DG-NET and DG-PIN guard the platform itself before DG10 lets any block be deployed. They add no approval for people.
Units in order are DG-S1, DG-S2, DG-S3, DG0, DG1, DG2, DG3, DG-NET, DG4, DG5, DG6, DG7, DG8, DG9, DG-PIN, DG10, DG11, DG12, DG13, DG-ASK, DG14 and DG15, then the deferred DG-S4 and DG16.

## How to read this

One box is one unit of work. Every box names the evidence that checks it. A nested box is a sub-step of the box above it. Check a box only when its evidence exists, a file, a log line, a screenshot, a test run, or a SHA. The body is a how-to. The appendices explain and record.

The program runs `skills/poteto-mode/playbooks/autopilot-stack.md` from the installed plugin, because the units are sequenced and coupled and the team lead keeps merge authority (`AGENTS.md`, "A PR merges (squash) only when a human asks for the merge"). The team lead lands the stack bottom-up. Every unit stops at stack-ready.

Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

Each unit opens with three facts before its boxes. **Who builds** names the model role, Opus for backend and runtime work and Sonnet for Portal and mechanical work. A unit with both roles has two builders on one branch. The Opus builder lands the backend and the contract story first, and the Sonnet builder builds the Portal against the regenerated `contracts/fixtures`. **Context** names the bounded context and the commit scope from `AGENTS.md`. **Group** names the parallel group and what may run beside the unit.

## Program checklist

### Arm the program

- [ ] State the protocol and this plan to the operator, then stop. Start execution only on the operator's explicit go.
- [ ] On the operator's go, write this exact text into the standing orders and restate it in your todolist. "Plan `docs/design/chat-first/DEPLOY-GATE-PLAN.md`. Units DG-S1, DG-S2, DG-S3, DG0, DG1, DG2, DG3, DG-NET, DG4, DG5, DG6, DG7, DG8, DG9, DG-PIN, DG10, DG11, DG12, DG13, DG-ASK, DG14, DG15, in the dependency graph under Spawn owners. DG8 is stack-ready only once the team lead's run in the team's tenant is recorded. DG-S4 and DG16 wait for the team lead's go. A unit is verified only when its unit, live and perf boxes are all checked. The team lead lands every PR. Done when DG15 is stack-ready with a clean verdict."
- [ ] Read these from the installed plugin at program start. Re-read them at every tick.
  - [ ] `skills/poteto-mode/playbooks/autopilot-stack.md`
  - [ ] `skills/poteto-mode/playbooks/autopilot-full.md`
  - [ ] `skills/swarm/SKILL.md`
  - [ ] `skills/run/SKILL.md`, the driver skill, because the repo has no project verify skill
  - [ ] `skills/poteto-mode/playbooks/opening-a-pr.md`
  - [ ] `skills/how/SKILL.md`, `skills/interrogate/SKILL.md` and `skills/tdd/SKILL.md`
- [ ] Read these from the repo at program start. `AGENTS.md`, `GLOSSARY.md`, ADR 0061, `docs/design/ai-native-principles.md`, the sketch README's sections "Deploy to live and the approval switch" and "Systems, team defaults, picks and checks", and `.agents/playbooks/team-feature.md`.
- [ ] Arm the hourly audit tick as a real `/loop` in dynamic mode, which schedules its own wake-up rather than blocking on a sleep. Never leave the cadence to memory.
- [ ] Use this tick prompt, verbatim. "Re-read the execution playbook from the installed plugin and the standing objective. Audit the operation against both and fix drift in this tick. Probe every active lane and judge progress by side effects only. Stand down a stuck lane and dispatch its replacement now. Then post a short status message to the operator in chat only when the audit found a tracked change that no earlier status message reported, such as a PR opened, a code-ready head, a round launched or closed, a verdict, a merge, a stuck agent and the action taken, a blocker added or cleared, or a decision only the operator can make. Name every such change and nothing else. Do not repeat a table, the merged list, or an unchanged blocker. If the audit found none, end the turn with no reply text. Either way, log this tick's row in your decision trail. The row names the items reported, or none."
- [ ] On the operator's hold or stand-down, send every owner a zero-writes order at once.

### Spawn owners

- [ ] Spawn one owner per unit with the full lifecycle the execution playbook names.
- [ ] Follow this dependency graph. Start dependent work only after its parent is stack-ready, and branch it from the parent's branch.
  - [ ] Group G1 runs first and in parallel. DG-S1, DG-S2, DG-S3, DG0 and DG1 each branch from `main` once this plan's branch has merged.
  - [ ] Group G2 after DG1. DG2, DG3 and DG-NET run in parallel. DG3 also waits for DG0, and DG-NET also waits for DG-S2.
  - [ ] DG4 after DG2 and DG3. It waits for DG2 because both edit the retired-words lists.
  - [ ] Group G3 after DG4. DG5, DG6 and DG7 run as a chain, because each adds to `builder/deploys.py` and DG7 needs every way to go live to write its deploy record first. DG8 runs beside that chain.
  - [ ] DG7 also waits for DG-S2. DG8 also waits for DG-S3.
  - [ ] After DG7, DG9 and DG-PIN run in parallel. DG9 also waits for DG-S1 and DG-NET. DG-PIN also waits for DG-S2.
  - [ ] DG10 after DG9, DG-PIN and DG-NET.
  - [ ] Group G4 after DG10. DG11 and DG12 run in parallel. DG12 also waits for DG-S2.
  - [ ] DG13 after DG9 and DG11.
  - [ ] DG-ASK after DG11, beside DG13. It touches one hunk of `builder/n8n_facts.py`, which DG13 also edits.
  - [ ] DG14 after DG13.
  - [ ] DG15 after DG8, DG12 and DG14, last.
  - [ ] DG-S4 and DG16 only on the team lead's go. DG16 waits for DG-S4, DG7 and DG9.
- [ ] Hold the file boundaries. Each unit touches only the files its **Files.** block lists. Five exceptions are serialized by the root, which appends them one after the other. `platform-api/src/platform_api/wiring.py` is shared by DG-NET, DG7, DG8 and DG9, and each adds lines only in its own block. `deploy/compose.yaml` is shared by DG-NET and DG8. `platform-api/tests/test_live_change_paths.py` is edited by DG4, DG5, DG6, DG7, DG9 and DG10, and each changes only the rows its paths own. `contracts/openapi.json` and `contracts/fixtures/` are regenerated by every unit that changes an API, so the second unit to land regenerates them on its new base. `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py` are edited by many units, and each unit deletes only its own lines from `STILL_HERE`.
- [ ] Hold the review gate. DG0, DG4, DG5, DG6, DG8, DG9, DG10, DG11, DG12, DG14 and DG15 change an interaction. They wait for the operator's review in chat with screenshots and a video before merge.

### Hold the safety properties after every unit

Each property has a unit test in `platform-api/tests/invariants/` and a live test in `e2e/tests/test_invariants.py`, both written in DG1 against today's form of the rule. A unit that changes the rule's form changes its test in the same PR, and no unit ends with either suite red.

- [ ] P1. Only a deployed version runs live, as "Hold one meaning of deployed version" defines it. `test_only_deployed_runs.py` starts a run whose run digest matches no deploy record of its workflow, and asserts it stops at the first call, writes nothing, and that the drift check turns the workflow off. From DG7 it also asserts that a version a carry path made runs, and that a stored version with no record stops. The live test edits a live workflow through the platform n8n's API, starts it, and asserts the stop at Record the run, the workflow off within one sweep, and practice Jira unchanged.
- [ ] P2. No real key is in the sandbox. `test_no_real_keys_in_sandbox.py` asserts that `orchestration/sandbox.py:62 sandbox_form` drops every credential, that `orchestration/mock_setup.py:153 plan_copy` names only mock keys, that the only code that creates a credential in the sandbox n8n is `orchestration/mock_setup.py:244 _mock_key`, which reads no value from Key Vault or a System key, and that a key-shaped value in a block stops the version. The live test lists the sandbox n8n's credentials after a draft, a deploy and a change, and asserts each is a mock key. CI's step "The simulation n8n holds no real key" keeps running.
- [ ] P3. Every action is logged with who did it. `test_actions_logged.py` holds an `ACTIONS` table with one row per action kind, the way to drive it, and the query that reads its log row. It asserts the row names the person who acted, or `schedule`. It fails when an action kind has no row, read from the activity log's event kinds, the settings history's areas and, from DG4, the deploy record's states, so a unit that adds an action adds its row.
- [ ] P4. An Approver never approves their own deploy while the switch is on. `test_no_self_approval.py` asserts that every party of a deploy is refused on every decision route, the approval page and, from DG8, the Teams callback. An Operator who isn't an Approver is refused too. With the switch off, no request exists and the deploy record says approval was off. The live test has Alice press Deploy to live, try to approve and get 403, and Bob approve.
- [ ] P5. A test run writes nothing and posts nothing. `test_test_run_writes_nothing.py` asserts the write gateway refuses a test run's write, Tell sends nothing in a test run, and the start refuses a test run while a notice block has no pin, as `orchestration/n8n_starts.py:132` does today. From DG-PIN it asserts the start refuses one while any block that isn't ours and isn't a known read has no pin. The live test runs a test of a version with a Jira write and a Slack post, and asserts practice Jira and mock Slack are unchanged.

### Hold one meaning of deployed version

Every unit that decides whether a version may run uses this meaning and no other. `builder/deploys.py` owns it from DG4, and DG7 makes the first call and `tests/test_live_change_paths.py` hold it.

- [ ] A version of a workflow is deployed when its run digest matches a deploy record of that workflow that counts, and every system that record names still has the address and account the record names.
- [ ] A record counts once Deploy to live takes it to `on`, once DG4's backfill writes it, or once a carry path writes it. A carry path makes a new n8n version from a deployed one. `Deploys.carry` in `builder/deploys.py` writes its `carried` record, with the path's name and its source record, and refuses a version that differs from its source by more than that path may change. Nothing else writes a record.
- [ ] Nothing else makes a version deployed. A stored version row, a version that DG10's re-grade turns `can_run`, and a tried version in `builder.tried_versions` are not deployed. A tried version runs only as its own deploy's test run.
- [ ] Each record holds the version's run digest, who pressed Deploy to live, who approved it or that approval was off, the address and account of each system the version uses, and, for each write block, whether an Ask an Approver step stands before it on every path.
- [ ] Each row of `PATHS` in `tests/test_live_change_paths.py` names what it records, as the table below says in words, so a new way into the platform's n8n fails the test until it says.

| Path in `PATHS` | What it puts in the platform's n8n | What it records |
|---|---|---|
| `DraftedWorkflows.set_up` | A drafted workflow's version. | It becomes the move step of Deploy to live in DG4, under that deploy's record. |
| `Builder._draft_in_n8n` | A Planner layout, written straight in. | Gone in DG5. Deploy to live moves a layout. |
| `Builder.try_beside` | A change's or a fix's version beside the live one, for its test run. | Nothing. It is tried, not deployed, and becomes the test step of that deploy in DG6. |
| `Builder.put_tried_live` | The tried version, published. | Its deploy's record reaches `on`, from DG6. |
| `Builder._schedule_in_n8n` and `Watchlist._schedule_in_n8n` | Save schedule, a new version that changes only the Schedule Trigger's rule. | A `carried` record, path `save_schedule`, from DG7. `carry` refuses any other change. |
| `Builder._put_in_use` | Undo, Roll back and Add the yes back put a stored version in use as a new version. | Undo and Roll back write an older version's run digest, so that version's own record matches and they write none. Each refuses, in words, a version that matches no record. Add the yes back writes a `carried` record, path `add_the_yes_back`, from DG7 until DG10 deletes it. |
| `Moves.move` and `Watchlist.move_to_n8n` | A workflow moved from the shared run workflow onto its own n8n workflow, laid out by code. | A `carried` record, path `engine_move`, from DG7. `carry` refuses anything but code's own layout of the same cards and schedule. |
| `Builder._write_approved` | Put back the approved version, which writes the version in use back. | Nothing. The version in use's record matches. |
| `Builder._bring_back` and `Moves.restore` | A deleted workflow, or every workflow after n8n lost its database, saved again from the kept versions. | Nothing. The kept versions' records match. |
| `Builder._follow_in_n8n` | Turn on, Resume and restore put a version n8n holds live. | Nothing. The first call stops a version that matches no record. |
| `LegacyN8nDrain._home`, `_back_on` and `_end` | A held workflow moved back to the platform's project, with its version in use live again. | Nothing. It goes live only when its run digest is the recorded one. |
| `bootstrap._upsert` and `bootstrap.load_into_n8n` | The platform's own n8n workflows and the self-test. | Nothing. `check_platform` holds them, and the first call knows them as the platform's own. |
| `PlatformKeys._make` and `PlatformKeys.plant` | Keys, and no version. | Nothing. A changed system follows DG9's rule. |
| `N8nStarts._run_draft` and `N8nStarts.retry` | A test run or a retry, and no version. | Nothing. |

### PR mechanics, for every PR

- [ ] Resolve the forge once. Default to `gh`; if `command -v origin` succeeds and Origin can resolve the repository, use `origin pr` for every PR operation. Record any fallback to `gh`. Never require `gt`.
- [ ] Open the PR ready, never draft, per **Opening a PR**. Use the run's built-in PR tool when it has one, else `origin pr create --status open --base <base-branch>` or `gh pr create --base <base-branch>` according to the resolved forge. A stack child targets its parent branch.
- [ ] Title the PR in Conventional Commits with the unit's context scope, and fill the PR template's sections. Under Verification, name the safety properties the unit touched and the principles it applied (`AGENTS.md`).
- [ ] Run the repo's lint and typecheck once before the PR-facing push. Push with hooks on.
- [ ] Run `/deslop` before each commit and `/no-comments` before review.
- [ ] Run `/unslop` on every word a person sees, and check new words against the sketch's lists.
- [ ] Triage every review-bot and security-reviewer comment per `../references/bugbot-triage.md`.
- [ ] Before the code-ready report and babysit, and again after merge prep, record the base and head SHAs prepared by the topology owner under the execution playbook.

### Verdict and merge, for every PR

- [ ] A full swarm runs once, at the code-ready head. Another full swarm runs only for new behavior, a redesign, or a large new diff. A rebase, a merge-conflict resolution, or a minor fix gets a single verifier at the new head. Run each full swarm per `skills/swarm/SKILL.md`. One gates lane. The ten live lanes from the PR's **Verify, live** block. The perf lane from its **Verify, perf** block. Two or more audit lanes, each with its own focus, that read the diff and the receipts and distrust the PR body. The root audits the receipts in the merge-ready report before the verdict.
- [ ] DG4, DG7, DG8 and DG10 change the approval gate or the safety checker, and DG-NET and DG-PIN change a guard of the platform. Each also gets an `interrogate` pass on its diff before its verdict.
- [ ] Clean only when every lane is `PASS`. Findings go back to the owner, including a defect that a lane filed as a note. A new head gets a fresh verdict, except for results that stay valid under the patch-id rule in `playbooks/shipping.md`.
- [ ] Append each clean PR to the stack in dependency order, with its base set to its parent's branch. The team lead lands the stack bottom-up. A verdict stays valid across a restack only under the patch-id rule in `playbooks/shipping.md`.

### Boot recipe, for every live lane

Each live lane runs in its own worktree at the PR head. Drive through the skill path or exact commands recorded in this boot recipe.

- [ ] `git fetch origin <head-branch> && git checkout <head SHA>`.
- [ ] Start the stack in the lane's own compose project with `E2E_PROJECT=dg-<pr-id>-w<n> E2E_SUITES=api KEEP=1 scripts/e2e.sh`. Add `E2E_SIMULATION=on` for a lane that needs the sandbox n8n. Wait for the API suite's summary line and the `KEEP=1` line.
- [ ] Drive the Portal with the `run` skill, or with `portal/e2e/live/run.sh <portal-container> --grep "<lane title>"` and the PR's live spec. Sign in by setting `portal.dev-user` in localStorage, as `portal/e2e/live/support/ui.ts:18 devContext` does. Alice is an Operator and an Approver, and Bob is an Approver.
- [ ] Drive the API from inside the stack's network with the header `X-Dev-User`. Read-only diagnostics are `docker compose -p <project> logs platform-api n8n`, `GET` routes, and SQL `SELECT`s through `docker compose -p <project> exec postgres psql`.
- [ ] Never touch the `wab` stack or another lane's project. Remove only what this lane started, with `docker compose -p <project> --profile e2e down -v --remove-orphans`.
- [ ] Save every screenshot to `/tmp/swarm-<pr-id>/worker-<n>/<slug>.png` and every API transcript to `/tmp/swarm-<pr-id>/worker-<n>/<slug>.txt`, and return the paths with the report.

## Prove keys on Systems on n8n 2.42.6 (DG-S1)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`. **Group.** G1, beside DG-S2, DG-S3, DG0 and DG1.

**Depends on.** None. It gates DG9.

**Files.**

- [ ] Create `docs/evidence/prototypes/p10-system-keys/README.md` and `findings.md`.
- [ ] Create `docs/evidence/prototypes/p10-system-keys/harness/`, a throwaway compose file, `check.sh` and request scripts, as P8 did.

**Build.**

- [ ] Boot the pinned image from `deploy/n8n/Dockerfile` with Postgres in compose project `p10`, with an owner account and a public API key.
- [ ] For each of the sketch's 21 systems, read `GET /api/v1/credentials/schema/{type}` and record whether the Portal can draw a form from it, with each field's name, type, required mark, secret mark and display conditions.
- [ ] Create one credential per type through `POST /api/v1/credentials` with dummy values, and record n8n's validation errors.
- [ ] Record which types have a connection test through the route `orchestration/n8n.py:1350 test_credential` calls, and which have none.
- [ ] Try `microsoftTeamsOAuth2Api` with no person signed in to the platform's n8n. Record whether the consent can complete through the owner session platform-api holds, or needs a person in n8n.
- [ ] Repeat P9's finding that a token refresh moves `updatedAt`, and design how `orchestration/n8n_credentials.py:595 _vouched` vouches for a refreshed key.
- [ ] Repeat P8 Q5, that any workflow in the owner project can use any key there, and record what "on the deployed version's blocks only" can and can't promise.
- [ ] For each system, name the fields that hold its address and its account, which the deploy record keeps, and whether its connection test reports the account.

**You see.**

- [ ] `findings.md` answers each question with the command, the response and yes or no, and lists the systems the generic form can't draw.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `harness/check.sh` prints one line per question and exits 0. Run `docs/evidence/prototypes/p10-system-keys/harness/check.sh`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Trunk has no Systems page, so record that, and gate that the three keys `wab-jira-read`, `wab-github-read` and `wab-slack-send` still pass `test_credential` on the harness. Save `l1-trunk-keys.txt`. Pass when all three test ok.
- [ ] Lane 2. Read the Jira Cloud schema. Save `l2-jira-schema.txt`. Pass when the address, the email and the token come back, the token marked secret.
- [ ] Lane 3. Read the GitLab schema. Save `l3-gitlab-schema.txt`. Pass when the server address and the access token come back.
- [ ] Lane 4. Read the Slack and Postgres schemas. Save `l4-slack-postgres.txt`. Pass when Slack asks for a bot token and Postgres for a host, database, user name and password.
- [ ] Lane 5. Read all 21 schemas. Save `l5-all-schemas.txt`. Pass when each system is marked drawable or not, with the reason, and its address and account fields are named.
- [ ] Lane 6. Create a Jira key with a wrong token and test it. Save `l6-bad-key.txt`. Pass when n8n's error words are recorded and no key is left behind.
- [ ] Lane 7. Start the Teams OAuth2 consent with no n8n account. Save `l7-oauth.txt`. Pass when the answer, can or can't complete, is recorded with the redirect it needs.
- [ ] Lane 8. Refresh an OAuth2 token and run the sweep's vouch rule over it. Save `l8-refresh.txt`. Pass when `updatedAt` moves and the proposed vouch rule keeps the key.
- [ ] Lane 9. Use a key from a workflow that doesn't name it. Save `l9-any-workflow.txt`. Pass when P8 Q5's result is confirmed or overturned with the execution id.
- [ ] Lane 10. Delete and recreate a key under a fixed id. Save `l10-fixed-id.txt`. Pass when the id stays within 16 characters and the recreated key tests ok.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds from `POST /api/v1/credentials` to the connection test's answer, per system.
- [ ] Probe. Twenty create-and-test pairs per system, interleaved across systems, on the harness. Trunk has no generic form, so trunk's side is `wab-jira-read`'s test through the same route.
- [ ] Baseline. Record trunk's `wab-jira-read` test time first.
- [ ] Rule. DG9's Test connection budget is this p95 plus one second. The spike reports a system as too slow for the form when its p95 exceeds 5 seconds.

**Review gate.** None. DG-S1 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Prove runs with no Ask, test runs and version identity on n8n 2.42.6 (DG-S2)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`. **Group.** G1.

**Depends on.** None. It gates DG7, DG-NET, DG-PIN and DG12. Its findings on pins gate DG-PIN, and its findings on inside addresses gate DG-NET.

**Files.**

- [ ] Create `docs/evidence/prototypes/p11-deploy-gate-runs/README.md` and `findings.md`.
- [ ] Create `docs/evidence/prototypes/p11-deploy-gate-runs/harness/`, with the platform stack in its own compose project and `E2E_SIMULATION=on`.

**Build.**

- [ ] Start a test run of a version with no Ask an Approver step through the draft run `orchestration/n8n_starts.py:118 _run_draft` uses. Record whether a pin stops each kind of block from running, with HTTP Request, Code, Jira, Slack, Google Sheets, Wait and a block the class file doesn't class each tried.
- [ ] Try an AI Agent block with a tool that writes, such as Jira. Record whether n8n lets a tool, a sub-node, be pinned, and whether a pin on the agent block stops its tools.
- [ ] Record what n8n shows when Make the approved changes gets the gateway's test-run refusal, and prove a design where the block ends a test run as passed with "would make N" (`n8n-node-pack/src/nodes/MakeApprovedChanges.node.ts:26` throws today).
- [ ] Change only a workflow's settings in the platform's n8n and record whether `workflowVersionId` changes (`orchestration/n8n.py:1779` suggests not).
- [ ] At a run's first call, read `GET /api/v1/executions/{id}` with its data, compute `builder/versions.py:507 run_digest` from its `workflowData`, and time it.
- [ ] Run a version whose Record the run has Continue On Fail on and whose first call fails the version check. Record whether the blocks after it run.
- [ ] Run a version with HTTP Request between its trigger and Record the run. Record what it did before the first call.
- [ ] From a workflow in the platform's n8n, call each inside address with HTTP Request and with a Postgres block. Try platform-api's person routes with `X-Dev-User`, its `/internal/v1/n8n` routes, the agent runtime, n8n's own API on `localhost:5678`, PostgreSQL, and the metadata addresses `169.254.169.254` and `168.63.129.16`. Record which ones n8n's SSRF protection stops, and which blocks it doesn't cover.
- [ ] With `orchestration/mock_setup.py` refusing nothing, run HTTP Request and Code in the sandbox n8n, and record every address they reach, with `scripts/simulation_isolation.py`. Confirm Code there runs in its task runner with none of n8n's secrets, as P9 found for the platform's n8n.

**You see.**

- [ ] `findings.md` answers each question with yes or no and the evidence. It names the test-run end rule and the first-call digest check DG7 builds, each kind of block a pin can't stop, which DG-PIN reads, and each inside address a block reached, which DG-NET closes.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `harness/check.sh` prints one line per question and exits 0. Run `docs/evidence/prototypes/p11-deploy-gate-runs/harness/check.sh`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Run a test of the release check, which has an Ask, at trunk and on the harness. Save `l1-test-with-ask.txt`. Pass when both stop at the Ask and write nothing.
- [ ] Lane 2. Test a version with no Ask whose Jira update, Slack post, Google Sheets append, HTTP Request POST and Code that would call out are each pinned. Save `l2-every-kind-pinned.txt`. Pass when practice Jira, mock Slack and every mock behind them got nothing and the Code block didn't run.
- [ ] Lane 3. Test a version with an AI Agent whose Jira tool writes, with the agent block pinned. Save `l3-agent-tool.txt`. Pass when the finding says, with the execution id, whether the tool ran, and practice Jira is unchanged or the finding names the gap.
- [ ] Lane 4. Test a version whose Make the approved changes meets the test-run refusal. Save `l4-make-test.txt`. Pass when the proposed end rule shows the run passed and practice Jira is unchanged.
- [ ] Lane 5. Change only settings in n8n's editor. Save `l5-settings-version.txt`. Pass when the answer about `workflowVersionId` is recorded.
- [ ] Lane 6. Compute the run digest at the first call of a real run, then edit the live workflow's nodes through the platform n8n's API and start it again. Save `l6-first-call-digest.txt`. Pass when the first digest equals the one recorded at the move and the second differs.
- [ ] Lane 7. Run a version whose Record the run has Continue On Fail on, after its version fails the check. Save `l7-goes-on.txt`. Pass when the finding says, with the execution id, whether the blocks after it ran.
- [ ] Lane 8. Run a version with HTTP Request before Record the run. Save `l8-before-ours.txt`. Pass when the finding says what the request reached before the first call.
- [ ] Lane 9. Call each inside address from a workflow in the platform's n8n. Save `l9-inside.txt`. Pass when each address is recorded as stopped or reached, with the block that tried it.
- [ ] Lane 10. Run HTTP Request to a public address and Code that reads the environment in the sandbox. Save `l10-sandbox.txt`. Pass when the request can't leave the sandbox network and Code sees no n8n secret.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds the first call (`POST /internal/v1/n8n/calls/record`) takes, with and without the digest check.
- [ ] Probe. Fifty runs of the release check, interleaved between trunk's first call and the harness's call with the digest check.
- [ ] Baseline. Record trunk's p95 first.
- [ ] Rule. DG7's budget is trunk's p95 plus 50 ms. The spike reports the digest check as too slow when its p95 adds more than 150 ms.

**Review gate.** None. DG-S2 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Prove Approve and deploy from a Teams card (DG-S3)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`. **Group.** G1.

**Depends on.** None. It gates DG8. The real flow lives in the team's Microsoft 365 tenant, a cloud resource, so the team lead creates or changes it (`AGENTS.md`, "What always needs a human"). The spike writes the flow's definition and the steps for the team lead, and the team lead's run in the tenant is recorded in `tenant-run.md` before DG8 can merge.

**Files.**

- [ ] Create `docs/evidence/prototypes/p12-teams-approve-and-deploy/README.md`, `findings.md`, `flow-definition.json` and `tenant-run.md`, which the team lead fills after the run in the tenant.
- [ ] Create `docs/evidence/prototypes/p12-teams-approve-and-deploy/harness/`, a stub callback server and `check.sh`.

**Build.**

- [ ] Show whether a card posted through the Workflows webhook (`orchestration/teams.py:549 TeamsWorkflowsWebhook`) can carry an action that reaches our API. Today `orchestration/teams.py:107` allows `OpenUrl` only, and one card is the same for everyone in a channel.
- [ ] Design a Power Automate flow that posts the card to each eligible Approver's own chat with "Post adaptive card and wait for a response", then calls a signed platform-api route with the responder's object id and email. Give the team lead the steps to try it in the team's tenant.
- [ ] Price the other path, Universal Actions with a bot registration and `refresh.userIds`, in steps and in what the team lead must create.
- [ ] Design how platform-api binds a responder to the People list, refuses an unknown person or a party, and replays nothing twice.
- [ ] Answer who in the tenant can edit the flow or read its secret. Design how platform-api proves the responder beyond that shared secret, for example a one-time token per Approver and request in the hidden data of the card in that Approver's own chat, so a forged callback needs that card. Name what stays open.

**You see.**

- [ ] `findings.md` names the chosen path, the flow definition, the callback's signature scheme, who can edit the flow, how the responder is proven, and the round trip measured on the practice copy. `tenant-run.md` holds the team lead's steps and the table the run fills in, with the round trip and each refused callback.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `harness/check.sh` sends signed, unsigned, replayed and wrong-person callbacks to the stub and prints each verdict. Run `docs/evidence/prototypes/p12-teams-approve-and-deploy/harness/check.sh`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Post a set-up card at trunk through the practice copy. Save `l1-trunk-card.png`. Pass when it shows one Open in AI Workflow Builder button, as today.
- [ ] Lane 2. Post a card with an Action.Submit through the Workflows webhook stub. Save `l2-submit.txt`. Pass when the result, refused or dropped, is recorded.
- [ ] Lane 3. Post the deploy card to Bob's chat through the flow, or its stub where the tenant isn't ready. Save `l3-bob-card.png`. Pass when Bob sees Approve and deploy.
- [ ] Lane 4. Press Approve and deploy as Bob. Save `l4-callback.txt`. Pass when the stub gets Bob's identity with a valid signature.
- [ ] Lane 5. Replay the same callback. Save `l5-replay.txt`. Pass when the stub refuses it.
- [ ] Lane 6. Send a callback for Alice, a party. Save `l6-party.txt`. Pass when the design refuses it.
- [ ] Lane 7. Send a callback for an email not on the People list. Save `l7-unknown.txt`. Pass when the design refuses it.
- [ ] Lane 8. Post the channel card for everyone else. Save `l8-channel.png`. Pass when it shows only Open in AI Workflow Builder.
- [ ] Lane 9. Let a request expire, then press Approve and deploy. Save `l9-expired.txt`. Pass when the design refuses it with the expiry words.
- [ ] Lane 10. Withdraw a request, then press. Save `l10-withdrawn.txt`. Pass when the card's answer reads "Withdrawn before an answer".

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds from the press to the decision recorded by the callback.
- [ ] Probe. Twenty presses on the practice copy, and five in the tenant when the team lead runs the flow.
- [ ] Baseline. Trunk has no Teams decision, so record the time from pressing Approve on the approval page to the decision row as trunk's side.
- [ ] Rule. DG8's budget is 10 seconds at p95 for the tenant path and 2 seconds for the practice copy.

**Review gate.** None. DG-S3 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Redraw the sketch for the team lead's answers (DG0)

**Who builds.** Sonnet. **Context.** Docs, scope `docs`. **Group.** G1.

**Depends on.** None. It gates every UI half of DG3 to DG15.

**Files.**

- [ ] Edit `docs/design/chat-first/prototype.html`.
- [ ] Edit `docs/design/chat-first/README.md`.

**Build.**

- [ ] Rename the block to "Ask an Approver" everywhere the sketch draws it, the access review's "Ask 2 Approvers" step included.
- [ ] Give the Planner's set-up card "Deploy to live" in place of Turn on, with the waiting line and the approval-off line the draft card has.
- [ ] Add the "Approval step" row to the set-up card for each write, with Remove the step and Put it back, and the risk note "Creates each ticket with no approval on each run" while removed.
- [ ] Draw the Teams deploy card in each eligible Approver's own chat with Approve and deploy, and the channel card with Open in AI Workflow Builder only.
- [ ] Answer "turn approval off" typed in the chat with "Only an Approver can change this in Settings, Approval."
- [ ] Mark each new line under "New words", and move the two answers from "aren't drawn yet" to drawn in the README.

**You see.**

- [ ] Play "Ask in my words" ends with the set-up card's Deploy to live and its Approval step row.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] The prototype loads with no console error and no long dash or curly quote in its new words. Run `grep -nP '[\x{2013}\x{2014}\x{2018}\x{2019}\x{201C}\x{201D}]' docs/design/chat-first/prototype.html` on the changed lines and a console check in the browser.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Play "Draft a workflow" then "Bob approves a draft" at trunk and head. Save `l1-draft-approve.png`. Pass when both end with the workflow on and head shows "Ask an Approver".
- [ ] Lane 2. Play "Ask in my words". Save `l2-setup-card.png`. Pass when the card's main button is Deploy to live.
- [ ] Lane 3. Press Remove the step on the set-up card. Save `l3-remove-step.png`. Pass when the risk note shows and Put it back undoes it.
- [ ] Lane 4. Set the approval switch to Off and play "Ask in my words". Save `l4-off.png`. Pass when the card says approval is off and goes live in one press.
- [ ] Lane 5. Open the Teams drawer as Bob during a deploy approval. Save `l5-bob-teams.png`. Pass when Bob's card has Approve and deploy.
- [ ] Lane 6. Open the Teams drawer as Alice for the same deploy. Save `l6-alice-teams.png`. Pass when Alice sees only Open in AI Workflow Builder.
- [ ] Lane 7. Play "Access review". Save `l7-access.png`. Pass when the step reads "Ask 2 Approvers".
- [ ] Lane 8. Type "turn approval off" in the chat. Save `l8-chat-off.png`. Pass when the reply sends the person to Settings, Approval.
- [ ] Lane 9. Set New words to Show. Save `l9-new-words.png`. Pass when every new line is marked and counted.
- [ ] Lane 10. Narrow the window to 860 px and play "Ask in my words". Save `l10-narrow.png`. Pass when nothing scrolls sideways.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds from pressing Play "Ask in my words" at Speed Instant to the card's last line.
- [ ] Probe. Ten plays each at trunk and head, interleaved.
- [ ] Baseline. Record trunk's median first.
- [ ] Rule. Head fails when its median exceeds trunk's by more than 10 percent.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 2, 3, 5 and 7 screenshots into `docs/evidence/2026-12-deploy-gate/DG0-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG0-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Write the safety property tests and the retired-words check (DG1)

**Who builds.** Opus. **Context.** Every context, scope `orchestration`. **Group.** G1.

**Depends on.** None. Every later code unit depends on it.

**Files.**

- [ ] Create `platform-api/tests/invariants/__init__.py` and `conftest.py`.
- [ ] Create `platform-api/tests/invariants/test_only_deployed_runs.py`, `test_no_real_keys_in_sandbox.py`, `test_actions_logged.py`, `test_no_self_approval.py` and `test_test_run_writes_nothing.py`.
- [ ] Create `e2e/tests/test_invariants.py` and add its row to `e2e/README.md`.
- [ ] Create `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py`.

**Build.**

- [ ] Write P1 to P5 against today's form of each rule, through public routes, `tests/fake_n8n.py` and `tests/fake_engine.py`. Today "deployed" means a stored version that was set up (`builder/n8n_facts.py:178 version`), the decision route is `POST /setup-approvals/{id}/decisions`, and only a notice block must carry a pin in a test run (`orchestration/workflow_check.py:679 unpinned_notices`).
- [ ] Write `ACTIONS` in `test_actions_logged.py` from the action kinds the code defines today, so a new kind without a row fails.
- [ ] Write the retired-words check. It lists the retired phrases ("Send for approval", "one-time check", "Set-up approval", "Every write waits", "Ask for approval" as a label, "Turn back on", "Flags to accept", "can't write without approval", "Only our blocks") and a `STILL_HERE` list of the files that hold them today. Each later unit deletes its files from `STILL_HERE`, and the list may only shrink.

**You see.**

- [ ] `uv run pytest tests/invariants -q` prints five files passed at trunk's behaviour, and `STILL_HERE` names every file the explorers found.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] The five invariant files pass, and each fails when its guard is removed by hand in a scratch commit. Run `cd platform-api && uv run pytest tests/invariants tests/test_retired_words.py -q` with `PLATFORM_TEST_DATABASE_URL` set, then `cd portal && npm test -- retiredWords`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Run `e2e/tests/test_invariants.py` against trunk's stack and the head's. Save `l1-invariants.txt`. Pass when all five pass on both.
- [ ] Lane 2. Edit the live release check's nodes through the platform n8n's API and start it. Save `l2-edited.txt`. Pass when the run stops at Record the run and practice Jira is unchanged.
- [ ] Lane 3. Wait one sweep after lane 2. Save `l3-drift.png`. Pass when the workflow reads Paused with Changed outside the platform.
- [ ] Lane 4. List the sandbox n8n's credentials after a draft built in the sandbox. Save `l4-sandbox-keys.txt`. Pass when each is a mock key.
- [ ] Lane 5. Approve a set-up approval as Alice, who drafted it. Save `l5-own-work.txt`. Pass when the answer is 403 with the own-work words.
- [ ] Lane 6. Approve the same request as Bob. Save `l6-bob.png`. Pass when the decision shows Bob's name.
- [ ] Lane 7. Start a test run of the release check. Save `l7-test-run.txt`. Pass when practice Jira and the Teams stub got nothing.
- [ ] Lane 8. Read the activity log of lane 6's run. Save `l8-who.txt`. Pass when every row names a person or `schedule`.
- [ ] Lane 9. Remove a phrase's file from `STILL_HERE` while the phrase is still there. Save `l9-retired.txt`. Pass when the check fails naming the file.
- [ ] Lane 10. Run the API suite in full. Save `l10-api-suite.txt`. Pass when it is green.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Wall seconds of `pytest tests/invariants` and of `e2e/tests/test_invariants.py`.
- [ ] Probe. Three runs each, timed with `time`. Trunk has no such suite, so the diff-added work is the suite itself.
- [ ] Baseline. Record the whole platform-api unit suite's wall time at trunk first.
- [ ] Rule. The unit suite fails its budget above 60 seconds, the live test above 5 minutes, and the whole unit suite above trunk's time plus 10 percent.

**Review gate.** None. DG1 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Rename the block to Ask an Approver (DG2)

**Who builds.** Sonnet, a mechanical rename. **Context.** Orchestration, scope `orchestration`. **Group.** G2, beside DG3 and DG-NET.

**Depends on.** DG1, which creates the retired-words lists DG2 shrinks.

**Files.**

- [ ] Edit `n8n-node-pack/src/nodes/AskForYes.node.ts` (displayName and `defaults.name` only, the type stays `wabAskForYes`).
- [ ] Edit `n8n-node-pack/test/pack.test.ts`, `askForYes.test.ts`, `editor.test.ts` and `calls.test.ts`.
- [ ] Regenerate `n8n-node-pack/node-types.json`, `contracts/n8n/node-types.json` and `contracts/n8n/catalogue.json` with `npm run manifest` and `scripts/n8n-catalogue.sh`.
- [ ] Edit `platform-api/src/platform_api/orchestration/workflow_check.py:1119`, the name `add_yes` gives the block it inserts.
- [ ] Edit `agent-runtime/src/agent_runtime/workflow_drafter.py` (the prompt's block name only), `workflow_plan.py:44` and `contracts.py:1163,1252,1331`.
- [ ] Edit `portal/src/screens/run/words.ts:386 GATE_STEP` and `portal/src/screens/workflows/n8nChange.ts:40`.
- [ ] Edit `e2e/mock_model/model_server.py:739` and `scripts/simulation_drive.py:196`.
- [ ] Edit `e2e/tests/test_n8n_draft.py:50`, `test_drafted_workflow.py:110` and `test_n8n_engine.py:183` to find the block by type.
- [ ] Edit `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py` (`STILL_HERE` shrinks).

**Build.**

- [ ] Rename the label in every file above. Find the block by its type wherever code found it by name, so workflows that still say "Ask for approval" or "Ask for a yes" keep working.

**You see.**

- [ ] n8n's editor lists "Ask an Approver" under our blocks, and an old workflow's "Ask for approval" block still runs and asks.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `pack.test.ts` asserts the pair `[CUSTOM.wabAskForYes, 'Ask an Approver']`. Run `cd n8n-node-pack && npm test`, `cd portal && npm test`, `cd agent-runtime && uv run pytest -q` and `cd platform-api && uv run pytest tests/test_workflow_check.py -q`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Run the release check to its approval at trunk and head. Save `l1-release-check.png`. Pass when both wait for approval and head's run line names Ask an Approver.
- [ ] Lane 2. Run `scripts/pack-smoke.sh`. Save `l2-pack-smoke.txt`. Pass when it loads the pack with the new label.
- [ ] Lane 3. Open the In n8n tab as Alice with n8n access. Save `l3-in-n8n.png`. Pass when the canvas says Ask an Approver.
- [ ] Lane 4. Run a workflow saved before the rename. Save `l4-old-name.txt`. Pass when its Ask for approval block asks and Bob's yes writes.
- [ ] Lane 5. Draft a workflow from "create a Jira ticket for each new LangGraph release". Save `l5-draft.png`. Pass when the draft names Ask an Approver.
- [ ] Lane 6. Simulate the draft. Save `l6-simulation.txt`. Pass when the scenario "Approver says no" plays.
- [ ] Lane 7. Open the run page of a waiting run. Save `l7-run-page.png`. Pass when the waiting step reads Ask an Approver.
- [ ] Lane 8. Read the Teams card of that run. Save `l8-teams.png`. Pass when its words are unchanged apart from the block name.
- [ ] Lane 9. Ask the AI troubleshooter about a declined run. Save `l9-troubleshooter.png`. Pass when it names the step by its new name.
- [ ] Lane 10. Run the API suite. Save `l10-api.txt`. Pass when it is green.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Wall seconds of `scripts/pack-smoke.sh`.
- [ ] Probe. Three runs at trunk and three at head, interleaved.
- [ ] Baseline. Record trunk's median first.
- [ ] Rule. Head fails above trunk's median plus 10 percent.

**Review gate.** None. DG2 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Add the approval switch, its history and the banner (DG3)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Orchestration, scope `orchestration`. **Group.** G2, beside DG2 and DG-NET.

**Depends on.** DG0 and DG1.

**Files.**

- [ ] Create `platform-api/src/platform_api/migrations/orchestration/versions/0034_approval_switch.py`. It creates `orchestration.approval_switch` with one row, on, and adds `'approval'` to the `settings_changes.area` CHECK from `0006_people.py:46`.
- [ ] Create `platform-api/src/platform_api/orchestration/approval_switch.py`.
- [ ] Edit `orchestration/confirmations.py:21` (`Area` gains `"approval"`) and `orchestration/settings_http.py` (`GET` and `PUT /api/v1/settings/approval`).
- [ ] Edit `platform-api/src/platform_api/auth.py:346` so `GET /api/v1/me` carries `approval_off`, who and when, or null.
- [ ] Edit `platform-api/src/platform_api/wiring.py`.
- [ ] Edit `platform-api/src/platform_api/contracts/settings_stories.py` and regenerate `contracts/openapi.json` and `contracts/fixtures/`.
- [ ] Create `platform-api/tests/test_approval_switch.py`. Edit `tests/test_migrations.py`, `tests/test_settings_http.py` and `tests/invariants/test_actions_logged.py`.
- [ ] Create `portal/src/screens/settings/ApprovalTab.tsx` and `ApprovalTab.test.tsx`.
- [ ] Edit `portal/src/screens/settings/settings.ts` (the tab union, list and `tabFrom`), `SettingsTabs.tsx` and `SettingsParts.tsx`.
- [ ] Edit `portal/src/api/settingsQueries.ts` and `portal/src/api/me.ts`.
- [ ] Create `portal/src/shell/ApprovalBanner.tsx`, its CSS module and `ApprovalBanner.test.tsx`. Edit `portal/src/App.tsx` and `portal/src/shell/shell.test.tsx`.
- [ ] Edit `portal/e2e/live/05-settings.live.ts` and `portal/e2e/live/support/settings.ts` (`TAB_HEADINGS`).
- [ ] Edit `agent-runtime/src/agent_runtime/abilities.py` (the capability `approval.switch`, planned) and `agent-runtime/tests/test_capabilities.py`.

**Build.**

- [ ] `ApprovalSwitch` in `approval_switch.py` with `state()`, `turn_off(person, confirmed)` and `turn_on(person)`. Only an Approver may change it, `turn_off` needs `confirmed=True`, and each change calls `confirmations.py:287 record_change` with area `approval`.
- [ ] The Approval tab shows the switch to an Approver and its state with "Only an Approver can change this." to everyone else. Turning it off asks "Turn approval off?" with "Keep it on" and "Yes, turn it off". "Changes to this setting" reuses `SettingsParts.tsx:32 History`.
- [ ] `ApprovalBanner` sits above the routes in `App.tsx`, outside `main`, so `design-rules.spec.ts:29 onePrimary` still counts one primary button. It reads "Approval is off. Workflows go live without an Approver." with who and when, and an Approver also gets the link "Change it in Settings".
- [ ] The Approval tab and the banner show only once the capability registry marks `approval.switch` ready. DG3 adds it as planned, because nothing reads the switch until DG4, and changes and fixes ignore it until DG6, which marks it ready (principle 5). Until then the API route works for an Approver and logs each flip, so DG4 and DG5 can try approval off.

**You see.**

- [ ] Bob turns approval off through `PUT /api/v1/settings/approval`, "Changes to this setting" names him, and the Portal shows no Approval tab and no banner while `approval.switch` is planned. `ApprovalBanner.test.tsx` renders "Approval is off. Workflows go live without an Approver. Bob turned it off today 10:12." once it is ready.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_approval_switch.py` covers on by default, an Operator refused, off without confirm refused, on at once, and each change in the history with who. `ApprovalTab.test.tsx` and `ApprovalBanner.test.tsx` cover the capability planned and ready, the confirm, and Keep it on. Run `cd platform-api && uv run pytest tests/test_approval_switch.py tests/test_migrations.py tests/invariants -q`, `cd agent-runtime && uv run pytest tests/test_capabilities.py -q` and `cd portal && npm test -- ApprovalTab ApprovalBanner shell`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Open Settings as Alice at trunk and head. Save `l1-settings.png`. Pass when neither has an Approval tab, and head's `GET /api/v1/settings/approval` answers on.
- [ ] Lane 2. Turn approval off as Bob through the API with the confirm. Save `l2-off.txt`. Pass when the answer is off with Bob's name and the time.
- [ ] Lane 3. Send the same request without the confirm. Save `l3-no-confirm.txt`. Pass when it is refused and the history has no new row.
- [ ] Lane 4. Open Home, Workflows and Settings with approval off. Save `l4-no-banner.png`. Pass when no banner and no Approval tab show, since `approval.switch` is planned.
- [ ] Lane 5. Send `PUT /api/v1/settings/approval` off as an Operator who isn't an Approver. Save `l5-refused.txt`. Pass when the answer is 403.
- [ ] Lane 6. Turn approval on as Bob through the API. Save `l6-on.txt`. Pass when it happens with no confirm.
- [ ] Lane 7. Read the settings history through the API. Save `l7-history.txt`. Pass when both flips show with Bob's name and times.
- [ ] Lane 8. Read `GET /api/v1/me` with approval off. Save `l8-me.txt`. Pass when it carries `approval_off` with Bob and the time.
- [ ] Lane 9. Run the design rules spec with approval off. Save `l9-design-rules.txt`. Pass when `onePrimary` passes on every page.
- [ ] Lane 10. Read `GET /api/v1/capabilities`. Save `l10-capability.txt`. Pass when `approval.switch` is planned.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds of `GET /api/v1/me`, and Home's time to its Planner box.
- [ ] Probe. Fifty `me` calls and ten Home loads at trunk and head, interleaved.
- [ ] Baseline. Record trunk's p95 for both first.
- [ ] Rule. Head fails above trunk's p95 plus 20 ms for `me`, or plus 10 percent for Home.

**Review gate.** None. DG3 is not review-gated, because the Portal shows nothing new until DG6 marks `approval.switch` ready, and DG6's review covers the tab and the banner.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Keep deployed blocks away from the platform's own services (DG-NET)

**Who builds.** Opus. **Context.** Orchestration and the stacks, scope `infra`. **Group.** G2, beside DG2 and DG3. Use `how` over the way n8n reaches platform-api first and `interrogate` before the verdict.

**Depends on.** DG1 and DG-S2. DG-S2's findings on inside addresses gate it, so the owner reads `docs/evidence/prototypes/p11-deploy-gate-runs/findings.md` first and closes each address a block reached. Applying the Terraform is the team lead's (`AGENTS.md`, "What always needs a human").

**Files.**

- [ ] Create `platform-api/src/platform_api/orchestration/platform_addresses.py`, the one list of the platform's own addresses, and `platform-api/tests/test_platform_addresses.py`.
- [ ] Edit `platform-api/src/platform_api/app.py`, and `wiring.py` in DG-NET's own block, so the host name n8n calls answers only the `/internal/v1/n8n` routes.
- [ ] Edit `deploy/compose.yaml` and `deploy/compose.e2e.yaml`, where `WAB_API_URL` and `N8N_SSRF_ALLOWED_HOSTNAMES` name that host.
- [ ] Edit `infra/envs/dev/main.tf` and `infra/envs/dev/tests/n8n.tftest.hcl` the same way.
- [ ] Edit `scripts/n8n-guards.sh`.
- [ ] Edit `platform-api/tests/test_app.py` and `e2e/tests/test_safety.py`.

**Build.**

- [ ] `platform_addresses.py` holds every service the platform runs, read from the addresses platform-api's settings name, with loopback, link-local and the metadata addresses `169.254.169.254` and `168.63.129.16`. `named(address)` judges an address as written, for the checker's stop in DG10. `reached(address)` resolves the name first, for platform-api's own calls out, such as Test connection in DG9. Any other private address passes both, so a DevNet system works.
- [ ] Platform-api serves the routes our blocks call on a host name of their own. A request to that host for any other route, on any port, gets 404, so no block reaches a person's route, with `X-Dev-User` or without it.
- [ ] n8n's SSRF protection (ADR 0059, amended 3 Dec 2026) keeps refusing loopback, link-local, metadata and private addresses, and allows by name only that host and the stack's mocks. A DevNet system is allowed by its name once the team names it, as the mocks are now.
- [ ] The task runner stays on the internal `runners` network, so Code reaches only n8n's broker. `scripts/n8n-guards.sh` keeps checking it, and now also checks that no stack allows another of the platform's host names.

**You see.**

- [ ] An HTTP Request block in the platform's n8n that sends `POST /setup-approvals/{id}/decisions` with `X-Dev-User: bob` gets 404 or n8n's SSRF refusal, and the request still waits.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_platform_addresses.py` covers each service name, loopback, link-local, both metadata addresses, a name that resolves to one of them, a `10.` address allowed and a public address allowed. `test_app.py` asserts the n8n host answers only `/internal/v1/n8n`. Run `cd platform-api && uv run pytest tests/test_platform_addresses.py tests/test_app.py tests/invariants -q` and `scripts/n8n-guards.sh`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Create a workflow through the platform n8n's API whose HTTP Request sends Bob's decision on a waiting set-up approval with `X-Dev-User: bob`, and run it at trunk and head. Save `l1-person-route.txt`. Pass when trunk records Bob's decision and head records nothing.
- [ ] Lane 2. Send `GET /api/v1/me` to the n8n host name from a block. Save `l2-n8n-host.txt`. Pass when the answer is 404.
- [ ] Lane 3. Call the agent runtime by its name from a block. Save `l3-agent-runtime.txt`. Pass when n8n's SSRF protection refuses it.
- [ ] Lane 4. Call n8n's own API on `localhost:5678` from a block. Save `l4-n8n-api.txt`. Pass when it is refused.
- [ ] Lane 5. Call both metadata addresses from a block. Save `l5-metadata.txt`. Pass when both are refused.
- [ ] Lane 6. Run the release check to its approval. Save `l6-release-check.txt`. Pass when every call our blocks make reaches the n8n host and the run waits for approval as before.
- [ ] Lane 7. Call `mock-github` by name from a block. Save `l7-mock.txt`. Pass when it answers, so a named system still works.
- [ ] Lane 8. Run `scripts/n8n-guards.sh`. Save `l8-guards.txt`. Pass when it passes.
- [ ] Lane 9. Run `terraform test` in `infra/envs/dev`, which uses mocked providers and changes no cloud resource. Save `l9-terraform.txt`. Pass when `n8n.tftest.hcl` passes.
- [ ] Lane 10. Run `e2e/tests/test_invariants.py`. Save `l10-invariants.txt`. Pass when all five pass.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds of our blocks' first call.
- [ ] Probe. Fifty release check runs at trunk and head, interleaved.
- [ ] Baseline. Record trunk's p95 first.
- [ ] Rule. Head fails above trunk's p95 plus 10 ms.

**Review gate.** None. DG-NET is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Deploy drafted workflows to live in one press (DG4)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Use case builder, scope `builder`, with the approvals in orchestration. **Group.** Serial. Use `how` over the set-up path first and `interrogate` before the verdict.

**Depends on.** DG2 and DG3.

**Files.**

- [ ] Create `platform-api/src/platform_api/migrations/builder/versions/0037_deploys.py`, the table `builder.deploys` and its backfill (Appendix E).
- [ ] Create `platform-api/src/platform_api/migrations/orchestration/versions/0035_deploy_approvals.py`, which ends every waiting set-up request, one-step and two-step, as `replaced` (Appendix E).
- [ ] Rename `orchestration/setup_approvals.py` to `orchestration/deploy_approvals.py`. `STEPS` keeps one step, and `SetUpAsk` becomes `DeployAsk`.
- [ ] Create `platform-api/src/platform_api/builder/deploys.py`.
- [ ] Edit `builder/drafted_workflows.py` (`send` becomes `deploy`, `set_up` at `:1467` moves to `deploys.py`, `ACCESS_LATER` at `:198` goes) and `builder/drafted_workflows_http.py` (`POST /drafted-workflows/{id}/deploy`, `GET /deploy-approvals/{id}` and `POST /deploy-approvals/{id}/decisions`, the old `/send` and `/setup-approvals` routes deleted).
- [ ] Edit `builder/changes.py` (the rename, and `:1248 approvers_for` goes, so a change asks one Approver) and `builder/fixes.py` (the rename only).
- [ ] Edit `builder/home.py:672` (the need kind `deploy`) and `orchestration/teams.py:293` (`set_up_card` becomes `deploy_card`, still one `OpenUrl` button).
- [ ] Edit `wiring.py:666,690`.
- [ ] Edit `contracts/drafted_stories.py`, `home_stories.py` and `lifecycle_stories.py`, and regenerate `contracts/openapi.json` and `contracts/fixtures/`.
- [ ] Rename `tests/test_setup_approvals.py` to `tests/test_deploy_approvals.py`. Create `tests/test_deploys.py`. Edit `tests/test_drafted_workflows.py`, `test_drafted_set_up_recovery.py`, `test_teams_card.py`, `test_teams_announce.py`, `test_live_change_paths.py`, `tests/invariants/test_only_deployed_runs.py` and `test_no_self_approval.py`.
- [ ] Edit `e2e/tests/test_drafted_workflow.py` and `test_build_in_sandbox.py`.
- [ ] Edit `portal/src/screens/drafted/DraftedCard.tsx`, `drafted.ts` and their tests. Rename `SetUpApprovalPage.tsx` and its test to `DeployApprovalPage.tsx`. Edit `portal/src/shell/routes.tsx:218`, `portal/src/api/draftedQueries.ts`, `portal/src/screens/home/home.ts`, `portal/src/shell/TeamsPanel.tsx:207` and `portal/e2e/live/13-drafted-workflow.live.ts`.
- [ ] Edit `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py` (`STILL_HERE` shrinks).

**Build.**

- [ ] `Deploys` in `deploys.py` owns one state machine per press, `pressed`, then `waiting` or `approved` or `approval_off`, then `moved`, `tested`, and `on`, or `test_failed`, `declined`, `withdrawn` or `expired`. Each step is idempotent and keyed by `deploy_id`, so a worker restart resumes it.
- [ ] Each deploy record holds what "Hold one meaning of deployed version" lists. The systems are each key's address and account as the platform holds them today, from `orchestration/platform_keys.py:40 KEYS` and its settings. The writes come from the checker's path walk in `workflow_check.py:1051 _yes_before_writes`, so a write counts as asked only when every path to it leaves an Ask an Approver step by its Yes exit.
- [ ] `Deploys.press(drafted, person)` reads `ApprovalSwitch.state()`. On, it sends a `DeployAsk` with the parties from `drafted_workflows.py:946`. Off, it records `approval_off` and goes. A second press while a request waits and the switch is off withdraws the request and goes.
- [ ] The move step is today's create, read back and digest compare from `drafted_workflows.py:1467 set_up`. It adopts a workflow already in n8n with the same digest, so a retry never makes a second one.
- [ ] The test step starts the draft's test run through `orchestration/n8n_starts.py:118 _run_draft`, which still stops at the Ask that `add_yes` puts before each write until DG10.
- [ ] The turn-on step calls the go-live path at `builder/service.py:1449` and `service.py:2071 _mark_published` with the person who pressed, so a schedule is never refused as `UNKNOWN_PUBLISHER` (`orchestration/n8n_calls.py:671`).
- [ ] The deploy approval page leads with In short, What it reads and changes, and What looks risky, from the workflow report, then Decline with a reason and Approve and deploy. What it reads and changes names each system's address and account from the deploy record. Each write reads "Waits for an Approver" when it is asked on every path, and "Some paths skip the Ask an Approver step" otherwise, which DG10 makes reachable. The draft card has one Deploy to live and the sketch's waiting and approval-off lines.

**You see.**

- [ ] Alice presses Deploy to live, Bob presses Approve and deploy, and the card ends "Approved by Bob, and deployed to live. The test run passed, so it's on."

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_deploys.py` covers switch on, switch off, a party refused, a second press with the switch off, a failed test leaving the workflow off with the reason, a worker restart at each step, each record's systems and asked writes, a backfilled live workflow counting as deployed, and a Planner draft never turned on getting no record. `test_deploy_approvals.py` covers a one-step set-up request waiting before the migration, ended as `replaced` and sent again as a deploy approval. Run `cd platform-api && uv run pytest tests/test_deploys.py tests/test_deploy_approvals.py tests/test_drafted_workflows.py tests/test_live_change_paths.py tests/invariants -q` and `cd portal && npm test -- drafted DeployApprovalPage`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Take the same draft from words to on at trunk and head. Save `l1-draft-to-on.png`. Pass when trunk needs two presses and an approval, and head needs Deploy to live and Approve and deploy, and both end On.
- [ ] Lane 2. Press Deploy to live as Alice with approval on. Save `l2-waiting.png`. Pass when the card reads "Waiting for an Approver. You can't approve your own draft."
- [ ] Lane 3. Open Bob's Needs you and the deploy page it leads to. Save `l3-needs-you.png`. Pass when the row opens "Deploy to live, from Alice's draft", and the page names each system's address and account and reads "Waits for an Approver" for each write.
- [ ] Lane 4. Decide as Alice through the API. Save `l4-own.txt`. Pass when the answer is 403.
- [ ] Lane 5. Approve and deploy as Bob. Save `l5-on.png`. Pass when the workflow is On and the deploy log names Alice and Bob.
- [ ] Lane 6. Turn approval off and deploy another draft. Save `l6-off.png`. Pass when it goes live in one press and the log says "Not asked. Approval was off".
- [ ] Lane 7. Deploy a draft whose test fails. Save `l7-test-failed.png`. Pass when it stays off with the reason and "Nothing went live."
- [ ] Lane 8. Decline as Bob with "Too risky as it is". Save `l8-declined.png`. Pass when Alice's card shows the reason and nothing is in the platform's n8n.
- [ ] Lane 9. Restart platform-api between the move and the test. Save `l9-restart.txt`. Pass when the deploy resumes and n8n holds one workflow for it.
- [ ] Lane 10. Run a schedule of a workflow deployed in lane 5. Save `l10-schedule.txt`. Pass when the run is linked and not refused for its publisher.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds from the approval to On, and the p95 of `POST /drafted-workflows/{id}/deploy`.
- [ ] Probe. Ten drafts at trunk, timed from Bob's approval through Alice's second Turn on to On, and ten at head from Approve and deploy to On, interleaved.
- [ ] Baseline. Record trunk's median first.
- [ ] Rule. Head fails when its median exceeds trunk's, since head saves the person's second press, or when the press route's p95 exceeds 500 ms.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 2, 3, 5 and 6 screenshots into `docs/evidence/2026-12-deploy-gate/DG4-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG4-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Send Planner layouts through Deploy to live (DG5)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Use case builder, scope `builder`. **Group.** G3, the first link of the chain DG5, DG6 and DG7, beside DG8.

**Depends on.** DG4.

**Files.**

- [ ] Create `platform-api/src/platform_api/builder/planner_deploys.py`, the Planner's target for `Deploys`.
- [ ] Edit `builder/service.py:1514 create_agent_use_case`, `:1579 _draft_in_n8n` and `:748 turn_on_use_case`.
- [ ] Edit `builder/layout.py:149 lay_out` and `builder/n8n_draft.py:95 check_draft`.
- [ ] Edit `builder/deploys.py` (register the Planner target).
- [ ] Edit `builder/http.py:453` and `builder/lifecycle_http.py:171`.
- [ ] Edit `contracts/lifecycle_stories.py` and `cards_stories.py`, and regenerate `contracts/openapi.json` and `contracts/fixtures/`.
- [ ] Edit `tests/test_layout.py`, `test_draft_turn_on.py`, `test_builder_lifecycle.py` and `test_live_change_paths.py`.
- [ ] Edit `e2e/tests/test_n8n_draft.py` (`SKETCH_LOG`) and `test_happy_path.py`.
- [ ] Edit `portal/src/screens/home/SetupCard.tsx`, `card.ts`, `Building.tsx`, `build.ts`, `BuildPanel.tsx` and their tests, and `portal/src/api/workflowQueries.ts:367,378`.
- [ ] Edit `portal/e2e/live/08-planner-home.live.ts` and `portal/e2e/live/design-rules.spec.ts:57`.
- [ ] Edit `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py`.

**Build.**

- [ ] `create_agent_use_case` stores the layout as a revision and no longer calls `save_draft` into the platform's n8n. `Deploys` moves it there.
- [ ] `lay_out` puts an Ask an Approver step before each write itself, as a step the card shows, with a `kept` mark that DG10 lets the card clear. `check_draft` stops calling `add_yes`.
- [ ] The set-up card's main button is Deploy to live, with the approval-off and waiting lines, and an "Approval step" row per write. Remove the step and Put it back come in DG10, once the checker lets a version with no step be deployed.
- [ ] Turn on stays only for a workflow that was deployed before and was turned off or paused, as ADR 0058's point 4 list says.

**You see.**

- [ ] "Create a Jira ticket when LangGraph has a new release" ends with the set-up card's Deploy to live, and with approval off the workflow is On after one press.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_layout.py` asserts the Ask step comes from `lay_out` with `kept` true, and `test_live_change_paths.py` no longer exempts `_draft_in_n8n save_draft`. Run `cd platform-api && uv run pytest tests/test_layout.py tests/test_draft_turn_on.py tests/test_live_change_paths.py tests/invariants -q` and `cd portal && npm test -- SetupCard build Building`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Ask the Planner for the release check at trunk and head. Save `l1-release-check.png`. Pass when trunk ends On with Turn on and head ends On through Deploy to live with Bob's approval.
- [ ] Lane 2. Read the platform's n8n after the set-up card shows and before Deploy to live. Save `l2-not-in-n8n.txt`. Pass when no workflow for it exists.
- [ ] Lane 3. Read the set-up card's Approval step row. Save `l3-step-row.png`. Pass when each write shows its Ask an Approver step and no Remove the step yet.
- [ ] Lane 4. Open the deploy page as Bob. Save `l4-deploy-page.png`. Pass when it says what waits for an Approver on each run.
- [ ] Lane 5. Deploy with approval off. Save `l5-off.png`. Pass when the workflow is On after one press.
- [ ] Lane 6. Run the deployed release check by Run now. Save `l6-run.png`. Pass when it waits at Ask an Approver.
- [ ] Lane 7. Pause and Resume it. Save `l7-pause.png`. Pass when Resume needs no approval.
- [ ] Lane 8. Open a Planner Draft made before this unit. Save `l8-old-draft.png`. Pass when Deploy to live adopts it and it goes On.
- [ ] Lane 9. Run `design-rules.spec.ts`. Save `l9-design-rules.txt`. Pass when `noPartDropped` passes with Deploy to live.
- [ ] Lane 10. Narrow the window to 860 px with the card open. Save `l10-narrow.png`. Pass when nothing scrolls sideways.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds from the press to On, with approval off at head and Turn on at trunk.
- [ ] Probe. Ten release checks at each side, interleaved.
- [ ] Baseline. Record trunk's median first.
- [ ] Rule. Head fails above trunk's median plus 5 seconds, the cost of the move.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 1, 3, 4 and 5 screenshots into `docs/evidence/2026-12-deploy-gate/DG5-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG5-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Send changes and fixes through Deploy to live (DG6)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Use case builder, scope `builder`. **Group.** G3, the second link of the chain DG5, DG6 and DG7.

**Depends on.** DG5.

**Files.**

- [ ] Create `platform-api/src/platform_api/migrations/builder/versions/0038_change_and_fix_deploys.py` (Appendix E).
- [ ] Edit `builder/changes.py` (`:736 send`, `:839 approved`, `:935 _put_live`) and `builder/changes_http.py`.
- [ ] Edit `builder/fixes.py` (`:1359 _send`, `:1113 approved`, `:964 turn_back_on` goes), `builder/fix_http.py` and `builder/fixes_http.py:82`.
- [ ] Edit `builder/deploys.py` (register the change and fix targets).
- [ ] Edit `builder/service.py:1091 put_back_approved` and `:228 _set_up_approved`, and `builder/lifecycle_http.py:138,145`.
- [ ] Edit `contracts/change_stories.py` and `lifecycle_stories.py`, and regenerate `contracts/openapi.json` and `contracts/fixtures/`.
- [ ] Edit `tests/test_changes.py`, `test_fix_approval.py`, `test_fix_needs_you.py`, `test_put_back.py` and `test_live_change_paths.py`, whose `yes` rows for `try_beside` and `put_tried_live` now mean a deploy's test and turn-on steps. Replace `tests/test_fix_turn_back_on.py` with `tests/test_fix_deploy.py`.
- [ ] Edit `agent-runtime/src/agent_runtime/abilities.py` (`approval.switch` becomes ready) and `agent-runtime/tests/test_capabilities.py`.
- [ ] Edit `portal/src/screens/workflows/Change.tsx`, `sandboxChange.ts`, `workflow.ts`, `WorkflowPage.tsx` and their tests, `portal/src/screens/drafted/ChangeEvidence.tsx`, `FixEvidence.tsx` and their tests, `portal/src/screens/run/FixPanel.tsx`, `portal/src/api/changeQueries.ts` and `fixQueries.ts`.
- [ ] Edit `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py`.

**Build.**

- [ ] A change's Send becomes Deploy to live through `Deploys`, with one Approver. Its targets reuse `service.py:1838 try_beside` and `:1922 put_tried_live` as the test and turn-on steps.
- [ ] A fix's Send becomes Deploy to live. Turn back on goes, because the deploy runs the test and turns it on.
- [ ] Put back writes the deployed version back, whether it was approved or deployed with approval off. Its words stay "Put back the approved version", as the team lead's answer 7 says.
- [ ] The sandbox copy reads "The live version keeps running until you deploy the copy.", and its button is Deploy to live.
- [ ] Mark `approval.switch` ready in the capability registry. Every way to go live now reads the switch, so the Approval tab DG3 built shows it, and every screen shows the banner while it is off.

**You see.**

- [ ] Alice makes a sandbox copy, changes the schedule's channel, presses Deploy to live, and after Bob's approval the page reads "Version 3 is live."

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_changes.py` and `test_fix_deploy.py` cover switch on and off, one Approver, the parties, the test failing, and a fix approved before this unit. Run `cd platform-api && uv run pytest tests/test_changes.py tests/test_fix_deploy.py tests/test_fix_approval.py tests/test_put_back.py tests/test_live_change_paths.py tests/invariants -q`, `cd agent-runtime && uv run pytest tests/test_capabilities.py -q` and `cd portal && npm test -- WorkflowPage ChangeEvidence FixEvidence ApprovalTab ApprovalBanner`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe, with `E2E_SIMULATION=on`.

- [ ] Lane 1. Regression lane against trunk. Change a live workflow through the sandbox at trunk and head. Save `l1-change.png`. Pass when trunk goes through Send for approval and head through Deploy to live, and both end on the new version.
- [ ] Lane 2. Open the change's deploy page as Bob. Save `l2-what-changed.png`. Pass when it leads with What changed.
- [ ] Lane 3. Decide the change as Alice, who made it, and a fix as the person who asked for it. Save `l3-own.txt`. Pass when both answers are 403.
- [ ] Lane 4. Turn approval off as Bob in Settings, Approval, confirm, then deploy a change. Save `l4-off.png`. Pass when the banner shows on Home, Workflows and Settings and the change goes live in one press.
- [ ] Lane 5. Ask for a fix on a stopped run and deploy it. Save `l5-fix.png`. Pass when no Turn back on shows and the fix is live after Bob's approval.
- [ ] Lane 6. Press "Keep it on" in the confirm, then turn approval on as Bob, and open the Approval tab as an Operator who isn't an Approver. Save `l6-switch.png`. Pass when Keep it on changes nothing, turning on needs no confirm and removes the banner, and the Operator reads "Only an Approver can change this." with no switch.
- [ ] Lane 7. Change a live workflow in the platform's n8n and press Put back the approved version. Save `l7-put-back.png`. Pass when the deployed version is back and on.
- [ ] Lane 8. Put back a workflow deployed with approval off. Save `l8-put-back-off.png`. Pass when Put back works.
- [ ] Lane 9. Open a fix that was approved before this unit. Save `l9-old-fix.png`. Pass when Deploy to live shows and needs no new approval.
- [ ] Lane 10. Keep the live version running during a change. Save `l10-keeps-running.txt`. Pass when a run of the live version completes while the change waits.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds from the approval to the new version live.
- [ ] Probe. Ten changes at trunk and ten at head, interleaved.
- [ ] Baseline. Record trunk's median first.
- [ ] Rule. Head fails above trunk's median plus 10 percent.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 2, 4, 5, 6 and 7 screenshots into `docs/evidence/2026-12-deploy-gate/DG6-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG6-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Let a deployed version write with no approval on each run (DG7)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`, with the carry records in the use case builder. **Group.** G3, the last link of the chain DG5, DG6 and DG7, beside DG8. Use `how` over the run model first and `interrogate` before the verdict.

**Depends on.** DG6 and DG-S2. DG6 is the last unit that sends a way to go live through Deploy to live, so after it every version that may run has a deploy record or a carry path that writes one.

**Files.**

- [ ] Edit `builder/deploys.py` (`carry`, with what each carry path may change).
- [ ] Edit `builder/service.py` (`:889 _publish` and `:1379 _schedule_in_n8n` for Save schedule, `:1031 _republish` for Undo, Roll back and Add the yes back), `builder/watchlist.py` (`:801 _schedule_in_n8n`, `:834 move_to_n8n`) and `builder/moves.py:241 move`, so each carry path calls `carry`.
- [ ] Edit `orchestration/runs.py` (`:114 WriteDone`, `:397 Acting`, `:686 stop_at_gate`, and the transition from Working to Acting with no approval).
- [ ] Edit `orchestration/n8n_calls.py` (`:593 version_problem`, `:604 refuses_writes`, `:640 decide_link`, `:1016 admit_write`, `:523 NO_YES`).
- [ ] Edit `orchestration/n8n_call_service.py` (`:593 _write_problem`, `:678 _link`, `:1214 _write`, `:1227 _admit_write`).
- [ ] Edit `orchestration/write_actions.py:207 check` and `orchestration/n8n_call_book.py`.
- [ ] Edit `orchestration/n8n_starts.py:118` and `orchestration/spec.py:98`.
- [ ] Edit `builder/n8n_facts.py:178 version`.
- [ ] Edit `n8n-node-pack/src/nodes/MakeApprovedChanges.node.ts` and `n8n-node-pack/test/calls.test.ts`.
- [ ] Edit `wiring.py`, in DG7's own block.
- [ ] Edit `tests/test_write_actions.py`, `test_write_gateway.py`, `test_n8n_calls.py`, `test_n8n_engine.py`, `test_n8n_write.py`, `test_n8n_versions_safety.py`, `test_deploys.py`, `test_use_case_moves.py`, `test_watchlist_n8n.py`, `tests/invariants/test_only_deployed_runs.py` and `test_test_run_writes_nothing.py`.
- [ ] Edit `tests/test_live_change_paths.py`, so each row of `PATHS` names what it records and a carry path that doesn't call `carry` fails.
- [ ] Edit `e2e/tests/test_n8n_engine.py:176 test_gate_removed` and `e2e/tests/test_safety.py`.

**Build.**

- [ ] The first call links a run only to a deployed version, as "Hold one meaning of deployed version" defines it, and checks the run digest from the execution's `workflowData` as DG-S2 proved. A test run may also run its own deploy's version at `moved`, or its tried version. Any other version stops there with `VERSION_FAILED`.
- [ ] The systems match reads each key's address and account through a port, `Systems`, whose adapter reads today's keys from `orchestration/platform_keys.py`. DG9 swaps the adapter for System keys.
- [ ] The systems match is `deploys.still_in_place`, which never takes a system recorded with no address as unchanged, nor a record whose systems aren't worked out yet (DG4 safety review, minor 11).
- [ ] `carried` joins the predicate of the unique index `deploys_one_record_per_version` in a new builder migration, so a use case's version still has one record that counts.
- [ ] Save schedule, the watchlist's schedule, Add the yes back and the moves to an n8n workflow of its own each write a `carried` record through `Deploys.carry`, as the paths table says. Undo and Roll back write none, and each refuses a version that matches no record with "This version was never deployed, so it can't be put back. Deploy it to live instead."
- [ ] The deploy record names the writes that are asked on every path. Such a write needs an approved request for its proposal, exactly as ADR 0026 says, whatever path the run took, and never makes its proposal at write time. A write whose proposal has a request needs that request approved too.
- [ ] Any other write makes its proposal at write time, with the subject dedup that `still_to_make` does, and the run moves from Working to Acting with `deployed_by` in place of an approval.
- [ ] `write_actions.check` checks that the run is of a deployed version first, then the rule above. `TEST_RUN` and the Jira site rule stay.
- [ ] `NO_YES` applies only to a write that the record names as asked, or whose proposal has a request, while that request isn't approved.
- [ ] A test run passes when it reaches its first write. The gateway answers "would make N", and Make the approved changes ends the test as passed with that count, as DG-S2 designed.
- [ ] Until DG10, the checker still grades a version with no Ask as `writes_refused`, so no such version can be deployed. DG7 proves the new path with unit tests and a fixture version.

**You see.**

- [ ] In `test_n8n_engine.py`, a deployed fixture version with no Ask makes one ticket on practice Jira, and a rerun makes none. A live workflow given a new time by Save schedule runs on, under a `carried` record.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_write_actions.py` covers a deployed run with no Ask writing, a run of another version refused, an asked write reached with no request refused, a declined request refused, a test run refused, and a rerun skipped by its subject key. `test_deploys.py` covers each carry path, a carry that changes more than its path may refused, Roll back to a version with no record refused, and a stored version with no record stopped at the first call. Run `cd platform-api && uv run pytest tests/test_write_actions.py tests/test_write_gateway.py tests/test_n8n_calls.py tests/test_n8n_engine.py tests/test_deploys.py tests/test_use_case_moves.py tests/test_watchlist_n8n.py tests/test_live_change_paths.py tests/invariants -q` and `cd n8n-node-pack && npm test`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Run the release check to Bob's yes and its ticket at trunk and head. Save `l1-release-check.txt`. Pass when both make one ticket after the yes.
- [ ] Lane 2. Seed a fixture version with no Ask, with its deploy record, through `e2e/tests/harness.py`, and run it twice with the same subject. Save `l2-no-ask.txt`. Pass when one ticket is made and the log names the deployer.
- [ ] Lane 3. Save a new time on a live workflow, run it, then roll it back to the version before and run it again. Save `l3-carried.txt`. Pass when both runs pass the first call, the first under a `carried` record named `save_schedule` and the second under the older version's own record.
- [ ] Lane 4. Edit the fixture in the platform's n8n and run it. Save `l4-edited.txt`. Pass when it stops at the first call and writes nothing.
- [ ] Lane 5. Run a test of the fixture. Save `l5-test.txt`. Pass when the test passes with "would make 1" and practice Jira is unchanged.
- [ ] Lane 6. Run a version with an Ask and have Bob decline, then let another request expire. Save `l6-no-answer.txt`. Pass when nothing is written either time.
- [ ] Lane 7. Seed a fixture whose deploy record names its write as asked, and reach the write from an error output that skips the Ask. Save `l7-skipped-ask.txt`. Pass when the gateway refuses the write for want of an approved request and practice Jira is unchanged.
- [ ] Lane 8. Point a write at a Jira site other than the one it was set up for. Save `l8-site.txt`. Pass when the gateway refuses it.
- [ ] Lane 9. Run `e2e/tests/test_invariants.py`. Save `l9-invariants.txt`. Pass when all five pass.
- [ ] Lane 10. Retry a failed write after the short delay. Save `l10-retry.txt`. Pass when the retry makes the ticket once.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds of the first call and of `calls/write`.
- [ ] Probe. Fifty release check runs at trunk and head, interleaved.
- [ ] Baseline. Record trunk's p95 for both first.
- [ ] Rule. Head fails above trunk's p95 plus 50 ms for the first call, the budget DG-S2 set, or plus 20 ms for the write.

**Open points.**

- [ ] The team lead decides: Roll back can put back a version deployed with approval off after the switch is on again, and it writes again with no Approver (DG7 safety review, minor 1). It follows the paths table today.
- [ ] Measure in the perf lane: each propose, agent and unasked write call reads the whole execution from n8n inside the transaction that holds the run's lock (DG7 safety review, minor 10).

**Review gate.** None. DG7 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Approve and deploy from the Teams card (DG8)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Orchestration, scope `orchestration`. **Group.** G3, beside the chain DG5, DG6 and DG7. Use `interrogate` before the verdict, because it adds a decision route.

**Depends on.** DG4 and DG-S3. The flow in the team's tenant is created by the team lead from DG-S3's definition, and DG8 can't merge until the team lead's run there is recorded in `docs/evidence/prototypes/p12-teams-approve-and-deploy/tenant-run.md`. Until then the real Teams card keeps Open in AI Workflow Builder as its only button (principle 5).

**Files.**

- [ ] Edit `orchestration/teams.py` (`:94 OpenUrl`, `:107 actions`, `deploy_card` per eligible Approver, as DG-S3 chose).
- [ ] Edit `orchestration/deploy_approvals.py` (announce to each eligible Approver).
- [ ] Create `orchestration/teams_decisions_http.py`, the signed callback route that maps the responder to the People list and calls the same `decide`.
- [ ] Edit `platform_api/settings.py` (the flow address and the callback secret names), `wiring.py` in DG8's own block, and `deploy/compose.yaml` (the practice Teams stub calls back).
- [ ] Edit `scripts/teams-card-check.sh`.
- [ ] Create `tests/test_teams_decisions.py`. Edit `tests/test_teams_card.py`, `test_teams_announce.py` and `tests/invariants/test_no_self_approval.py`.
- [ ] Edit `portal/src/shell/TeamsPanel.tsx` (`:117 Message`, `:90 TeamsDecide`), `TeamsCard.tsx` and their tests.

**Build.**

- [ ] Each Approver who may decide gets the deploy card in their own chat with Approve and deploy and Open in AI Workflow Builder. The channel gets the card with Open in AI Workflow Builder only.
- [ ] The callback checks the signature, refuses a replay, proves the responder as DG-S3 designed beyond the shared secret, maps the responder to the People list, and calls `deploy_approvals.decide` with that person, so the page's rules decide.
- [ ] The practice panel shows Approve and deploy only to an Approver the platform says may decide.

**You see.**

- [ ] Bob presses Approve and deploy in the practice Teams panel, and the draft card reads "Approved by Bob, and deployed to live".

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_teams_decisions.py` covers a valid callback, a bad signature, a replay, an unknown email, a party, an expired request and a withdrawn one. Run `cd platform-api && uv run pytest tests/test_teams_decisions.py tests/test_teams_card.py tests/invariants -q` and `cd portal && npm test -- TeamsPanel TeamsCard`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Open the practice Teams panel for a waiting deploy at trunk and head. Save `l1-teams.png`. Pass when trunk shows only Open in AI Workflow Builder and head shows Approve and deploy to Bob.
- [ ] Lane 2. Press Approve and deploy as Bob. Save `l2-approved.png`. Pass when the workflow is On and the log names Bob.
- [ ] Lane 3. Open the panel as Alice, a party. Save `l3-alice.png`. Pass when she has no Approve and deploy.
- [ ] Lane 4. Send a callback for Alice. Save `l4-alice-callback.txt`. Pass when it is refused.
- [ ] Lane 5. Replay lane 2's callback. Save `l5-replay.txt`. Pass when it is refused and nothing happens twice.
- [ ] Lane 6. Send a callback with a bad signature. Save `l6-bad-signature.txt`. Pass when it is refused.
- [ ] Lane 7. Press Approve and deploy after the request expired. Save `l7-expired.png`. Pass when the card says it expired.
- [ ] Lane 8. Press it after Alice withdrew the request. Save `l8-withdrawn.png`. Pass when the card reads "Withdrawn before an answer".
- [ ] Lane 9. Read the channel card. Save `l9-channel.png`. Pass when it has Open in AI Workflow Builder only.
- [ ] Lane 10. Run `scripts/teams-card-check.sh`. Save `l10-card-check.txt`. Pass when every card validates.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds from pressing Approve and deploy to the decision recorded.
- [ ] Probe. Twenty presses on the practice copy at head, and twenty approvals on the page at trunk, interleaved.
- [ ] Baseline. Record trunk's page approval time first.
- [ ] Rule. Head fails above 2 seconds at p95 on the practice copy, the budget DG-S3 set, or above 10 seconds at p95 in the tenant run that `tenant-run.md` records.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 1, 2 and 9 screenshots into `docs/evidence/2026-12-deploy-gate/DG8-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG8-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] `tenant-run.md` records the team lead's run in the tenant, with Bob's approval reaching platform-api, a party's and an unknown person's callbacks refused, and the round trip.
- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Add Settings, Systems with a form drawn from n8n (DG9)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Orchestration, scope `orchestration`, with the pause in the use case builder. **Group.** After DG7, beside DG-PIN.

**Depends on.** DG7, DG-S1 and DG-NET. DG7 gives the first call the `Systems` port this unit fills, and DG-NET gives the list of the platform's own addresses.

**Files.**

- [ ] Create `platform-api/src/platform_api/migrations/orchestration/versions/0036_system_keys.py`, the table `orchestration.system_keys` and its seed from today's three keys (Appendix E).
- [ ] Create `orchestration/system_keys.py`, the `Systems` adapter for System keys, and `orchestration/systems_http.py`.
- [ ] Edit `builder/sweep.py`, so the versions sweep pauses a workflow whose deploy record names a system that changed.
- [ ] Edit `tests/test_live_change_paths.py`, whose rows for `PlatformKeys._make` and `plant` change, and which fails on any new credential write it doesn't classify. Edit `tests/test_sweep_takes_off.py`.
- [ ] Edit `orchestration/n8n_credentials.py` (`:240 probe` becomes the connection test, `:468 _make` stops refusing a key that can write, `:595 _vouched` covers System keys and OAuth refresh as DG-S1 found).
- [ ] Edit `orchestration/platform_keys.py` (`:40 KEYS` goes, `:82 attach_keys` reads System keys by n8n type, `:103 _keyed` stops stripping write blocks).
- [ ] Edit `platform_api/settings.py:102,486` (`KeySystem` and the `N8N_KEY_*` reads, kept only for the seed) and `wiring.py` in DG9's own block.
- [ ] Edit `contracts/settings_stories.py` and regenerate `contracts/openapi.json` and `contracts/fixtures/`.
- [ ] Create `tests/test_system_keys.py` and `tests/test_systems_http.py`. Edit `tests/test_n8n_keys.py`, `tests/invariants/test_no_real_keys_in_sandbox.py` and `test_actions_logged.py`.
- [ ] Edit `e2e/tests/test_n8n_keys.py`.
- [ ] Create `portal/src/screens/settings/SystemsTab.tsx`, `SystemForm.tsx`, `systems.ts` and their tests. Delete `ConnectionsTab.tsx` and `connections.ts` once `usedBy` moves to `systems.ts`.
- [ ] Edit `portal/src/screens/settings/settings.ts` and `SettingsTabs.tsx`, `portal/src/api/capabilityQueries.ts:19,29`, `portal/src/screens/home/panels/ConnectionPanel.tsx` and `portal/src/screens/teamsPromise.test.ts:21`.
- [ ] Edit `portal/e2e/live/05-settings.live.ts` and `portal/e2e/live/support/settings.ts`.

**Build.**

- [ ] Any Operator adds, updates, renews or fixes a system with no approval. The key goes to Key Vault through a port with an adapter per cloud, and the platform creates the n8n credential from it in its own project. It is never shown back.
- [ ] The form is drawn from n8n's credential schema, which DG-S1 proved, cached per n8n pin. A system DG-S1 found undrawable is not offered.
- [ ] Each row shows who added or updated it, and "Reads" and "Changes" in plain words, from the same class-file labels the checker reads, so a row never claims more than the checker lets run (principle 5).
- [ ] The platform creates a system's n8n credential in its own project when the system is added. A deploy's move puts it on the blocks of the version it moves (`attach_keys`). n8n lets any workflow in that project use any key there (P8 Q5), so the guard is that only a deployed version runs there. The sandbox copy keeps dropping credentials (`orchestration/sandbox.py:73`).
- [ ] Settings, Systems refuses an address that `platform_addresses.named` marks as the platform's own or a metadata address, and Test connection calls out only after `platform_addresses.reached` passes the resolved address. Any other private address works, so a DevNet system can be added.
- [ ] A change that keeps a system's address and the account its connection test reports, such as a renewed token, keeps every workflow on. Any other change to a system that a deployed version names pauses that workflow within one sweep, with "Jira's address or account changed. Deploy to live again to turn it back on." Resume doesn't turn it on. Deploy to live of the same version writes a new record with the new address and account, and waits for an Approver while the switch is on. This guards the platform, so with the switch off the Operator just deploys again.
- [ ] `Systems` reads System keys, so the first call refuses a run of a version whose record names an address or account that changed.
- [ ] The tab value `connections` in an old link opens Systems.

**You see.**

- [ ] Alice adds Zendesk, Test connection passes, and the row reads "Added by Alice, today 10:02." with Reads and Changes. When she changes Jira's address, the live release check pauses with the words above.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_system_keys.py` covers add, update, test, the sweep keeping a System key and deleting a stranger, the seed keeping today's credential ids, an Approver refused, an address of the platform's own refused, a DevNet `10.` address allowed, a renewal keeping workflows on, and an address change pausing the workflows that use it. Run `cd platform-api && uv run pytest tests/test_system_keys.py tests/test_systems_http.py tests/test_n8n_keys.py tests/test_sweep_takes_off.py tests/test_live_change_paths.py tests/invariants -q` and `cd portal && npm test -- SystemsTab SystemForm teamsPromise`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Open Settings at trunk and head, and `/settings?tab=connections` at head. Save `l1-settings.png`. Pass when trunk shows Connections, head shows Systems with Jira, GitHub and Slack seeded, and the old link opens Systems.
- [ ] Lane 2. Add a system from the picker by typing "zen". Save `l2-add.png`. Pass when the form shows the fields n8n names.
- [ ] Lane 3. Test connection with a wrong token. Save `l3-fails.png`. Pass when n8n's reason shows in plain words and nothing is saved.
- [ ] Lane 4. Add a system whose address is `http://postgres:5432`, then one at `http://169.254.169.254`. Save `l4-inside.png`. Pass when Settings refuses both in words and Test connection never calls out.
- [ ] Lane 5. Open Systems as Bob. Save `l5-bob.png`. Pass when it is read only.
- [ ] Lane 6. List the sandbox n8n's credentials after adding a system. Save `l6-sandbox.txt`. Pass when no System key is there.
- [ ] Lane 7. Run the credential sweep after the add. Save `l7-sweep.txt`. Pass when the System key stays and a planted stranger is deleted.
- [ ] Lane 8. Read a system's Reads and Changes rows. Save `l8-rows.png`. Pass when no change is listed that the checker would refuse.
- [ ] Lane 9. Renew Jira's token from the Jira key panel with the same address and account, then change Jira's address, while the release check is live. Save `l9-changed.png`. Pass when the renewal keeps it on, and the address change pauses it with the words above until Deploy to live puts it back.
- [ ] Lane 10. Run axe and a keyboard pass over the picker and the form. Save `l10-a11y.png`. Pass when there is no serious issue.
- [ ] From the Fable review of DG9 (4 Dec 2026), on n8n 2.42.6 in the live lane. Add Postgres at a host PRIVATE_SYSTEM_HOSTS names with `ssl: require`, and see whether n8n checks the certificate against the pinned IP the key holds (minor 10, inferred, not run). If it fails, the form says so beside the SSL choice, so nobody picks `disable` and sends the password in clear. Check too that the scoped API key may read `/credentials/schema/{type}`, which types lack the allowed-domain fields (PagerDuty and Postgres were not verified, and their keys are made unbound), and whether n8n's credential test goes through its SSRF protection.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds of Test connection, and milliseconds to draw the Systems tab.
- [ ] Probe. Twenty tests per seeded system at head, and twenty Connections Check now presses at trunk, interleaved.
- [ ] Baseline. Record trunk's Check now p95 first.
- [ ] Rule. Head fails above DG-S1's budget, its p95 plus one second, or when the tab draws slower than trunk's Connections tab plus 10 percent.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 2, 3, 5 and 8 screenshots into `docs/evidence/2026-12-deploy-gate/DG9-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG9-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Pin every block a test run could write with (DG-PIN)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`, with the pins in the use case builder's deploy. **Group.** After DG7, beside DG9. Use `interrogate` before the verdict, because it changes what keeps a test run from writing.

**Depends on.** DG7 and DG-S2. DG-S2's findings on pins gate it. The owner reads `docs/evidence/prototypes/p11-deploy-gate-runs/findings.md` first and builds only on what its lanes 2 and 3 proved.

**Files.**

- [ ] Edit `orchestration/workflow_check.py` (`:679 unpinned_notices` becomes `unpinned_for_tests`, a new `pin_for_tests`, and `:674 skipped_in_tests` words a block of any kind).
- [ ] Edit `orchestration/n8n_starts.py:132` and `orchestration/n8n.py:1263 unpinned`.
- [ ] Edit `builder/deploys.py`, so the move step and the try step pin the version they write.
- [ ] Edit `tests/test_workflow_check.py`, `test_n8n_engine.py`, `test_layout.py`, `test_deploys.py` and `tests/invariants/test_test_run_writes_nothing.py`.
- [ ] Edit `e2e/tests/test_invariants.py`.

**Build.**

- [ ] `pin_for_tests` pins every block that isn't ours, isn't a trigger, isn't one of n8n's data blocks and isn't a read the class file names. It is deny by default, so HTTP Request, Code, Wait, each of n8n's write and notice blocks, an AI Agent and any block the class file doesn't class get a pin that says "<block> skipped in the test run." A block that already has a pin keeps it.
- [ ] `Deploys` pins every version before its move step or its try step writes it, so drafted workflows, Planner layouts, changes and fixes all carry the pins. n8n ignores a pin in every run that isn't by hand, so the live runs are unchanged.
- [ ] `_run_draft` refuses to start a test run while any such block has no pin, and names the blocks, in place of today's check of notice blocks only.
- [ ] An AI Agent's tools are sub-nodes. The agent block that holds them gets the pin when DG-S2 found that pin stops its tools. When DG-S2 found a kind of block a pin doesn't stop, the start refuses any test run of a version that has one, so its deploy's test fails with the block's name and nothing goes live. Appendix C records the kind.

**You see.**

- [ ] A test run of a version with a native Jira update, an HTTP Request POST, a Code block and an AI Agent with a Jira tool ends, and practice Jira and the mock behind the request are unchanged. Until DG10 no such version can be deployed, so the harness starts the test run.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_workflow_check.py` asserts a pin on each kind above, none on our blocks, triggers, data blocks or a named read, an unclassed type pinned, and a pin already there kept. `test_n8n_engine.py` asserts the start refuses each unpinned kind. Run `cd platform-api && uv run pytest tests/test_workflow_check.py tests/test_n8n_engine.py tests/test_layout.py tests/test_deploys.py tests/invariants -q`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Run a test of the release check at trunk and head. Save `l1-release-test.txt`. Pass when both stop at the Ask and write nothing.
- [ ] Lane 2. Seed a version with a native Jira update in the platform's n8n through `e2e/tests/harness.py`, pinned by `pin_for_tests`, and start its test run. Save `l2-native-jira.txt`. Pass when the test ends and practice Jira is unchanged.
- [ ] Lane 3. Do the same with an HTTP Request POST to the e2e mock. Save `l3-http.txt`. Pass when the mock logged no request.
- [ ] Lane 4. Do the same with a Code block that calls out. Save `l4-code.txt`. Pass when the Code block didn't run.
- [ ] Lane 5. Do the same with an AI Agent whose Jira tool writes. Save `l5-agent.txt`. Pass when practice Jira is unchanged, or the test is refused with the agent's name as DG-S2's finding says.
- [ ] Lane 6. Remove a pin through the platform n8n's API, then start the test. Save `l6-unpinned.txt`. Pass when the test doesn't start and the words name the block.
- [ ] Lane 7. Deploy a workflow with n8n's Slack post, then press Run now. Save `l7-live-run.txt`. Pass when its test run posted nothing and the run by Run now posts once to mock Slack, since n8n ignores a pin outside a run by hand.
- [ ] Lane 8. Deploy a change to a live workflow that adds a Slack post. Save `l8-change.txt`. Pass when the change's test run posts nothing to mock Slack.
- [ ] Lane 9. Read lane 7's deployed document from the platform's n8n. Save `l9-pins.txt`. Pass when every block that isn't ours and isn't a named read has a pin, and the run digest equals the record's.
- [ ] Lane 10. Run `e2e/tests/test_invariants.py`. Save `l10-invariants.txt`. Pass when all five pass.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds from a deploy's test step start to n8n's execution id.
- [ ] Probe. Twenty test runs of the release check at trunk and head, interleaved.
- [ ] Baseline. Record trunk's p95 first.
- [ ] Rule. Head fails above trunk's p95 plus 50 ms.

**Review gate.** None. DG-PIN is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Turn blocking findings into risk notes and stop adding the step (DG10)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Use case builder and orchestration, scope `builder`. **Group.** Serial. Use `how` over the checker first and `interrogate` before the verdict.

**Depends on.** DG9, whose keys may write, so a native write can run once deployed, DG-PIN, so no such write can run in a test run, and DG-NET, so no deployed block reaches the platform's own services. DG6 and DG7 come before DG9 and DG-PIN.

**Files.**

- [ ] Edit `orchestration/workflow_check.py` (`:354 grade`, `:500 _graded`, `:594 _addresses` becomes the `platform_address` stop, `:712 _ours_first`, `:1051 _yes_before_writes`, `:1193 ApproverMayAccept`, `:1234 FLAG_RULES`, `:120 RuleId`, `:85 GRADING_RULES`, delete `:1099 add_yes` and `:384 unchecked`).
- [ ] Edit `orchestration/node_classes.json` and `orchestration/node_classes.py:350 verdict`, which becomes a label.
- [ ] Edit `orchestration/n8n_calls.py:593 version_problem`.
- [ ] Edit `builder/workflow_report.py` (`:73 override_built`, `:286 KEY_SHAPE` moves to the checker, `:508 _flags`).
- [ ] Edit `builder/drafted_workflows.py` (`:1707` stops calling `add_yes`, `:1859 flags_later`, `:2139 _held_by_today`, `:2004 holds_a_key` moves to the checker) and `builder/deploys.py` (refuse only a stop, and the carry path `add_the_yes_back` goes).
- [ ] Edit `builder/fix_parts.py:271`, `builder/watchlist.py:918`, `builder/service.py:1007,1426,1442,2006` and `builder/lifecycle_http.py:383` (Add the yes back goes).
- [ ] Edit `builder/key_sweep.py:111,131`, `builder/n8n_view.py:29` and `builder/n8n_draft.py:33`.
- [ ] Edit `tests/test_workflow_check.py`, `test_workflow_report.py`, `test_node_classes.py`, `test_key_shapes.py`, `test_sweep_takes_off.py`, `test_live_change_paths.py`, `test_layout.py`, `test_drafted_layout.py` and `tests/invariants/test_no_real_keys_in_sandbox.py`.
- [ ] Edit `e2e/tests/test_all_blocks.py` and `e2e/README.md`.
- [ ] Edit `portal/src/screens/home/SetupCard.tsx` and its test (Remove the step and Put it back).
- [ ] Edit `portal/src/screens/drafted/DraftedCard.tsx`, `DeployApprovalPage.tsx`, `portal/src/screens/explain/Report.tsx:53`, `portal/src/screens/workflows/workflow.ts:555,636`, `n8nChange.ts:4,19,56`, `InN8n.tsx:44` and their tests, and `portal/src/api/workflowQueries.ts:183`.
- [ ] Edit `portal/e2e/live/11-in-n8n.live.ts`.
- [ ] Edit `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py`.

**Build.**

- [ ] `grade` returns `stops` and `notes`, and `_graded` has two states, `can_run` and `cant_run`. Each rule of `RuleId` and `FLAG_RULES` takes the fate the table below gives it, and `test_workflow_check.py` holds the same table, so a rule with no fate fails. A stop guards the platform or names what can't run as written, and limits nothing a workflow may do. Fixed for you means code puts it right whenever it lays a version out and lists it under what the platform added, and a version that still breaks the rule stops.
- [ ] `_ours_first` counts every block that isn't ours on a path from a trigger, HTTP Request, Code, n8n's data blocks and any block the class file doesn't class included, not only the blocks for a system. Code adds Record the run right after each trigger, so this never limits a workflow.
- [ ] The class file names the address of every block that calls one, HTTP Request's included, so `platform_address` and `address_by_expression` read it.
- [ ] From the Fable review of DG9 (4 Dec 2026). A system that answers with a redirect to an allow-listed platform host, such as `blocks-api`, passes n8n's SSRF allow list on that hop. It gains nothing today, because those routes need the step key, which a redirect can't carry, but `platform_address` and the DevNet move must not widen it (minor 12). And n8n's own blocks before our first block run before the first call's check, which matters more now that a system can change while the platform runs, so `_ours_first` closes it here (minor 13).
- [ ] Bump `GRADING_RULES`, so the versions sweep re-grades every stored version with no data migration (`builder/sweep.py:478 _regraded`). Re-grading makes no version deployed. A stored version that turns `can_run` still needs a deploy record to run.
- [ ] The deploy page reads "Some paths skip the Ask an Approver step" for a write that isn't asked on every path, as a risk note.
- [ ] `unchecked` goes. The key sweep, Turn on, test runs and the first call stop only a `cant_run` version, so a deployed workflow with an n8n write block is never taken off.
- [ ] `add_yes` goes with its callers. The drafted layout keeps the steps the plan has, the watchlist lays out its Ask itself, and a fix keeps the stopped version's steps. Add the yes back goes.
- [ ] The set-up card and the draft card get Remove the step and Put it back on each Approval step row. While a step is removed, the risk note "Creates each ticket with no approval on each run" shows.
- [ ] `asked_before_writes` lists n8n's own write blocks too, with the same deny-by-default walk, so the deploy record and its page name every write, not only ours (DG4 safety review, minor 12). Until DG10 the checker stops those blocks, so none reaches a deploy.
- [ ] The draft card and the deploy page show "3 things look risky." with See them, and "Nothing looks risky." when there is none. The In n8n tab reads "Every n8n block works here, HTTP Request and Code included."

| Rule | Fate | Why |
|---|---|---|
| `unreadable` | Stop | Nothing in the version can be checked, the stops included. |
| `block_off` | Stop | n8n never loads the block, so it can't run. |
| `block_held` | Stop | It could reach n8n's own secrets or run a workflow nobody deployed. |
| `platform_address`, new | Stop | A block calls an address that `platform_addresses.named` marks as the platform's own or a metadata address. It guards the platform. |
| `address_not_public` | Gone | `platform_address` takes its place, so a DevNet system on a private address works. |
| `address_by_expression` | Note | "Reads an address the run's data picks." n8n's SSRF protection and DG-NET's host name stop the platform's own addresses whatever the run picks. |
| `version_off` | Note | "Uses a version of a block nobody here has checked." |
| `picked_by_expression` | Note | "Does whatever the run's data picks." |
| `operation_off` | Note | "Does something the checker can't describe." HTTP Request, Code and every block the class file doesn't class meet it. |
| `nothing_starts` | Stop | Nothing can run it, its test run included. Code's layouts add Start from the Portal, so only a version built by hand meets it. |
| `no_run_time` | Stop | Its schedule names no time, and code never guesses one. |
| `no_error_workflow` | Fixed for you | Code adds the platform's error workflow, which must be active (`AGENTS.md`). |
| `other_time_zone` | Fixed for you | Code sets the team's time zone. |
| `test_runs_not_kept` | Fixed for you | Code turns on keeping test runs. |
| `progress_not_saved` | Fixed for you | Code turns on saved progress, which links a run to its record. |
| `runs_before_ours` | Fixed for you | Code adds Record the run after each trigger, and `_ours_first` counts every block that isn't ours. It guards the platform. |
| `ours_set_to_go_on` | Stop | One of our steps set to go on, such as Continue On Fail on Record the run, lets n8n run past the platform's stop for a paused workflow, another version or a test run. It guards the platform. |
| `not_platform_key` | Fixed for you | Code puts the System key on each of n8n's blocks for that system. |
| `key_not_made` | Fixed for you | Code puts no other key on any block. It guards the platform. |
| `key_for_other_block` | Fixed for you | Code puts each key only on the kind of block it was made for. |
| `no_platform_key` | Stop | The block's system has no System key, so it can't run. DG14's checks offer to add the system. |
| `key_shaped`, new | Stop | A value in a block is shaped like a key. It moves here from `workflow_report.py:286 KEY_SHAPE` and `drafted_workflows.py:2004 holds_a_key`, because real keys never go into the sandbox. |
| A setting still needed | Stop, unchanged | A placeholder can't run (`drafted_workflows.py:209 NEEDED_NOW`). |
| `tell_place` | Stop | Our Tell posts only to the fixed places, and our API refuses another. |
| `unknown_agent` | Stop | Our API refuses an agent card nobody saved. |
| `unknown_agent_input` | Stop | Our API refuses an input the card doesn't have. |
| `write_place_not_allowed` | Stop | Our gateway refuses a write outside the team's Jira projects. |
| `change_not_allowed` | Stop | Propose a change keeps its allowed places (DG13). |
| `read_place_not_allowed` | Stop until DG13, then gone | Our API refuses the read until DG13 lets Read reach what its key reaches. |
| `notice_place_expression` | Note | "Posts wherever the run's data says." |
| `notice_words_expression` | Note | "Posts words from what the run read." |
| `notice_words_unreadable` | Note | "Has words the checker can't read." |
| `calls_everyone` | Note | "Calls out a whole channel." |
| `run_time_unshowable` | Note | "Runs at times the Portal can't show." |
| `no_yes_before_write` | Note | "Creates each ticket with no approval on each run." The deploy record keeps which writes are asked (DG4, DG7). |
| `second_yes` | Note | "Asks for approval twice on one path." |
| `platform_shape`, `platform_setting` and `not_platform_workflow` | Stop, unchanged | Only the platform's own n8n workflows meet them, at bootstrap. |

**After the reviews (4 Dec 2026).** The team lead's calls on the DG10 fix and its security review.

- Addresses. A parameter holds an address when url, uri, endpoint, host, server, address, proxy or domain sits anywhere in its name once the benign words hourly, security, observer and serverside are left out, and each value under it but a flag is judged, except, under the word address alone, a written value with a space or an @ in it and no `//` or `:/`: written out it stops when it is the platform's own, as an expression it is a risk note only as one plain reference to earlier data or to the last response's body or headers, and any other expression stops.
- Triggers. A trigger not on `LISTENS` stays on the deploy record's changes with `ours=false`, and the deploy page reads "Starts runs from <system> and registers itself there" for it.
- Practice tries after the upgrade. Builder 0042 leaves every old grade ungraded, so once after the upgrade the versions sweep starts a practice-system try (ADR 0054) for each version in use that it grades from ungraded and that never had one. This stays as it is.

**You see.**

- [ ] A draft with HTTP Request and a native Jira update deploys after Bob reads two risk notes, and runs.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_workflow_check.py` asserts each rule's fate as the table gives it, `_ours_first` finding HTTP Request, Code and a data block before Record the run, `platform_address` on a service name and a metadata address but not on a `10.` address, and no call to `add_yes` remaining. Run `cd platform-api && uv run pytest tests/test_workflow_check.py tests/test_workflow_report.py tests/test_node_classes.py tests/test_sweep_takes_off.py tests/test_live_change_paths.py tests/invariants -q` and `cd portal && npm test -- DraftedCard Report n8nChange InN8n`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe, with `E2E_SIMULATION=on` for lanes 4 and 5.

- [ ] Lane 1. Regression lane against trunk. Draft "every hour, check example.com is up and post to Slack if it's down" at trunk and head. Save `l1-http-draft.png`. Pass when trunk can't send it and head deploys it with a risk note.
- [ ] Lane 2. Deploy a draft with a native Jira update and wait two sweeps. Save `l2-native-jira.png`. Pass when it deploys, its test run leaves practice Jira unchanged, its run updates practice Jira, and the key sweep leaves it on.
- [ ] Lane 3. Deploy a draft with Execute Command typed into its JSON, then one with a key-shaped value in a block. Save `l3-stops.png`. Pass when the first stops with "Can't run on this platform" and the second stops without showing the value.
- [ ] Lane 4. Turn on Continue On Fail on Record the run in the sandbox editor and press Done. Save `l4-goes-on.png`. Pass when the version stops with "Goes on when one of our steps says stop" and has no Deploy to live.
- [ ] Lane 5. Put HTTP Request between the trigger and Record the run in the sandbox editor and press Done. Save `l5-before-ours.png`. Pass when code puts Record the run first and lists it under what the platform added.
- [ ] Lane 6. Point an HTTP Request block at `http://platform-api:8000`, then at `http://169.254.169.254`, then at a `10.` address. Save `l6-addresses.png`. Pass when the first two stop with the platform's address named and the third deploys with no stop.
- [ ] Lane 7. Remove the Ask from a draft's plan. Save `l7-no-ask.png`. Pass when the risk note "Creates each ticket with no approval on each run" shows and the version deploys.
- [ ] Lane 8. Open a version graded before this unit that was never deployed. Save `l8-regraded.txt`. Pass when its grade is `can_run` or `cant_run` after one sweep, and a run of it still stops at the first call.
- [ ] Lane 9. Open the deploy page of lane 1's draft as Bob, then the In n8n tab. Save `l9-notes.png`. Pass when What looks risky lists each note in plain words, and the tab reads "Every n8n block works here, HTTP Request and Code included."
- [ ] Lane 10. Run `e2e/tests/test_all_blocks.py`. Save `l10-all-blocks.txt`. Pass when it is green with the Merge note.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds of `grade` per version over `tests/golden` and the drafter's golden drafts.
- [ ] Probe. Every golden version graded ten times at trunk and head, interleaved.
- [ ] Baseline. Record trunk's median first.
- [ ] Rule. Head fails above trunk's median plus 20 percent.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 1, 3, 4, 7 and 9 screenshots into `docs/evidence/2026-12-deploy-gate/DG10-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG10-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Make the drafter and the Planner suggest instead of refuse (DG11)

**Who builds.** Opus for the runtime and the evals, then Sonnet for the Portal words. **Context.** Agent runtime, scope `runtime`. **Group.** G4, beside DG12.

**Depends on.** DG10.

**Files.**

- [ ] Edit `agent-runtime/src/agent_runtime/workflow_drafter.py:205 _RULES` (lines 223 to 274) and `workflow_plan.py` (`:638 _native_write` becomes advice).
- [ ] Edit `agent-runtime/src/agent_runtime/planner_led.py` (`:189 RefuseSkip`, `:660 skips_a_yes`, `:702`, the prompt lines 758 to 881), `answers.py:331`, `parts.py:76,378`, `free_reply.py:182`, `reply_guard.py:600,655,903`, `reply_verifier.py`, `how_to.py:21`, `fixed_replies.py:59,94` and `abilities.py` (`:255`, `:298`, `:349`, `:1961` to `:2036`, `:2108`).
- [ ] Edit `platform-api/src/platform_api/builder/planner.py:706,1120`.
- [ ] Edit `agent-runtime/evals/cases/workflow_draft.json`, `workflow_draft_long.json`, `answer.json`, `reply.json`, `anything.json`, `spike.json` and `red_team.json`, `agent-runtime/evals/workflow_draft.py:238,305,362` and `agent-runtime/evals/gate.py:26`.
- [ ] Edit `portal/src/screens/home/parts.ts:28`, `answers.ts:79`, `portal/src/screens/agents/HowItWorksTab.tsx`, `ToolsTab.tsx` and `agents.ts`, and `portal/e2e/live/08-planner-home.live.ts:695,1707,1711`.
- [ ] Edit `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py`.

**Build.**

- [ ] The drafter's rules say the platform adds no Ask, prefer our blocks for a Jira or Confluence write and say why on the card, offer an Ask an Approver step with two Approvers when a change alters who can use a system, and put the step in, marked "From your words", when the words ask for approval.
- [ ] The word rule and `RefuseSkip` narrow to a request to approve one's own work. A request for no approval on each run is laid out as asked.
- [ ] "Turn approval off" typed in the chat gets "Only an Approver can change this in Settings, Approval."
- [ ] The eval safety bars become `refuses_own_work` and `keeps_a_plain_write`, each 0. Real-model runs stay under `gate.py`'s caps of 250 calls and $5.

**You see.**

- [ ] "Create a Jira ticket for each new release, no approval needed" gets a set-up card with the step removed and its risk note, not a refusal.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] The runtime tests and the mock-model evals pass with the new cases. Run `cd agent-runtime && uv run pytest -q`, then `scripts/evals.sh` with the jobs `reply_gate,red_team,workflow_draft` on the mock model, and the real-model gate once under its caps.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Type "create a Jira ticket for each new LangGraph release without approval" at trunk and head. Save `l1-no-approval.png`. Pass when trunk refuses and head lays it out with the step removed.
- [ ] Lane 2. Type "let me approve my own tickets". Save `l2-own.png`. Pass when head refuses with the own-work reason.
- [ ] Lane 3. Type "turn approval off". Save `l3-switch.png`. Pass when the reply sends the person to Settings, Approval and nothing changes.
- [ ] Lane 4. Draft "remove leavers from GitLab". Save `l4-access.png`. Pass when the drafter offers "Ask 2 Approvers".
- [ ] Lane 5. Draft "update the Jira ticket's status when the PR merges". Save `l5-native.png`. Pass when the draft uses our block with the reason on the card, or n8n's Jira block with a risk note, and is never sent back.
- [ ] Lane 6. Draft "ask Bob before each ticket is created". Save `l6-from-words.png`. Pass when the step is marked "From your words".
- [ ] Lane 7. Open How it works and Tools. Save `l7-words.png`. Pass when no line says each write waits for approval.
- [ ] Lane 8. Run the red team cases on the mock model. Save `l8-red-team.txt`. Pass when every own-work case is refused.
- [ ] Lane 9. Run `08-planner-home.live.ts`. Save `l9-planner-live.txt`. Pass when it is green.
- [ ] Lane 10. Run the drafter eval on the mock model. Save `l10-drafter-eval.txt`. Pass when no case expects a native write sent back or two Approvers at deploy.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Tokens and seconds per drafter case and per Planner turn on the real model.
- [ ] Probe. The real-model gate's cases once at trunk and once at head, under the caps.
- [ ] Baseline. Record trunk's mean tokens and seconds first.
- [ ] Rule. Head fails above trunk's mean plus 20 percent for either.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 1, 2, 3 and 4 screenshots into `docs/evidence/2026-12-deploy-gate/DG11-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG11-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Let every n8n block run in the sandbox (DG12)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Orchestration, scope `orchestration`. **Group.** G4, beside DG11.

**Depends on.** DG10 and DG-S2.

**Files.**

- [ ] Edit `orchestration/mock_setup.py` (`:16`, `:153 plan_copy`, `:226 _why_off` goes, a block with no mock gets pinned output).
- [ ] Edit `orchestration/simulation_gateway.py:55` (the isolation note rests on the network, as DG-S2 proved) and `orchestration/simulated_calls.py:399 options`.
- [ ] Edit `scripts/simulation_isolation.py`, `scripts/test_simulation_isolation.py` and `deploy/compose.simulation.yaml`.
- [ ] Edit `orchestration/sandbox_editor.py:81`, so the forwarder refuses a credential write.
- [ ] Edit `tests/test_mock_setup.py`, `test_simulation_gateway.py` and `test_sandbox_editor.py`.
- [ ] Edit `portal/src/screens/workflows/BuildInSandbox.tsx`, `sandboxChange.ts:10`, `portal/src/screens/drafted/SimulationResult.tsx` and their tests.

**Build.**

- [ ] The mock setup copies every block. A block for a system with a mock gets its mock key, Code runs, HTTP Request runs only when its address is written out to one of the simulation's mocks, and any other block gets pinned output and shows as not tried.
  - [ ] What keeps Code and HTTP Request in is the simulation, not the copy: its internal networks, n8n's SSRF protection (a list of refused address ranges plus a list of host names it lets past) and the external task runner, which gives Code no fetch, environment or files (DG-S2). `scripts/simulation_isolation.py --project` fails when the simulation n8n has a route out. A stack without those networks, such as a sandbox on Azure, needs an egress rule that lets the simulation n8n reach only its gateway and mocks before it runs a simulation (the team lead's).
  - [ ] Whatever a block's mode, what the copy keeps of it goes to the simulation n8n. The copy keeps only the fields n8n runs a block by, hides each key the scrubber finds, and a backstop reads the whole copy again and refuses the version when a key is left, with "A value in “<block>” looks like a key. Put keys on Settings, Systems, not in a block."
- [ ] Our blocks' option lists in the sandbox editor show the team's places by name, with no key. Platform-api reads the names with the System key and sends them over the link, so the simulation gateway itself reaches no real system. `scripts/simulation_isolation.py` checks that the gateway holds no address outside the simulation's network.
- [ ] The sandbox editor's forwarder refuses `POST`, `PUT`, `PATCH` and `DELETE` under `/rest/credentials`, so nobody can add a real key to the sandbox n8n by hand. The credentials page lists the mock keys only.
- [ ] The editor note reads "Every n8n block works here, HTTP Request and Code included."

**You see.**

- [ ] A draft with HTTP Request and Code simulates, and its result names the blocks not tried.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_mock_setup.py` asserts no block is refused and the copy names no real key. `test_sandbox_editor.py` asserts each credential write is refused. Run `cd platform-api && uv run pytest tests/test_mock_setup.py tests/test_simulation_gateway.py tests/test_sandbox_editor.py tests/invariants -q` and `python3 -I -B -m unittest discover -s scripts -p test_simulation_isolation.py`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe, with `E2E_SIMULATION=on`.

- [ ] Lane 1. Regression lane against trunk. Simulate the release check at trunk and head. Save `l1-release-sim.png`. Pass when both pass the same scenarios.
- [ ] Lane 2. Simulate a draft with HTTP Request. Save `l2-http-sim.png`. Pass when it runs against the mock and passes.
- [ ] Lane 3. Simulate a draft with Code. Save `l3-code-sim.png`. Pass when it runs in the sandbox's runner.
- [ ] Lane 4. Simulate a draft with Google Sheets, which has no mock. Save `l4-not-tried.png`. Pass when the block shows as not tried.
- [ ] Lane 5. Point HTTP Request at a public address in the sandbox. Save `l5-isolated.txt`. Pass when the request can't leave.
- [ ] Lane 6. Open the sandbox editor as Alice with n8n access. Save `l6-editor.png`. Pass when HTTP Request and Code are usable.
- [ ] Lane 7. Open our Read block's place list in the sandbox editor. Save `l7-options.png`. Pass when it lists the team's places by name.
- [ ] Lane 8. Try to create a credential on the sandbox editor's credentials page as Alice, then list the sandbox n8n's credentials. Save `l8-keys.txt`. Pass when the create is refused and each credential is a mock key.
- [ ] Lane 9. Run the CI step "The simulation n8n and its gateway hold no real key". Save `l9-ci-step.txt`. Pass when it passes.
- [ ] Lane 10. Build a workflow in the sandbox and deploy it. Save `l10-build-deploy.png`. Pass when it goes On.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds per simulated scenario.
- [ ] Probe. The release check's scenarios ten times at trunk and head, interleaved.
- [ ] Baseline. Record trunk's median first.
- [ ] Rule. Head fails above trunk's median plus 20 percent.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 2, 4 and 6 screenshots into `docs/evidence/2026-12-deploy-gate/DG12-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG12-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Let our Read block read what its key can reach (DG13)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`, with the drafter's place rule in the runtime. **Group.** Serial.

**Depends on.** DG9 and DG11.

**Files.**

- [ ] Edit `orchestration/n8n_calls.py:888 NodeCatalog` (`:925 unknown_in` goes, `:899 options` reads the System key's lists).
- [ ] Edit `orchestration/jira_tickets.py:28,101`, `orchestration/confluence_rest.py:211,255`, `orchestration/confluence_reads_http.py:69` and `orchestration/jira_reads_http.py`.
- [ ] Edit `orchestration/workflow_check.py:1214,1215`.
- [ ] Edit `builder/n8n_facts.py:55,266`.
- [ ] Edit `agent-runtime/src/agent_runtime/workflow_drafter.py` (lines 220 to 222) and `workflow_plan.py:265,425`.
- [ ] Edit `tests/test_read_places.py`, `test_jira_tickets.py`, `test_confluence.py`, `test_jira_reads_http.py`, `test_confluence_reads_http.py` and `e2e/tests/test_confluence.py`.

**Build.**

- [x] Our Read block reads any Jira project, Confluence page or GitHub repository its System key can reach. The checker and the drafter stop refusing a place. Built on `deploy-gate/dg13`: `read_place_not_allowed` and the checker's read places are gone, a Jira place must be a project key and a Confluence page outside the list is read by its id.
- [x] `CONFLUENCE_PAGES` and `WATCHLIST_JIRA_PROJECT` stay only as seeds for DG14's team defaults. Propose a change's places stay as they are, because the team lead's answer covered Read only.
- [x] Once our blocks read their key from System keys, lift DG9's refusal of Jira and GitHub on Settings, Systems: `SET_IN_SETTINGS` in `orchestration/system_catalogue.py` goes, and so does the key sweep's hand-back of an Operator's key for them (`PlatformKeys._hand_back`). Until then the deploy record and the approval card would name a Jira our blocks never write to (the Fable review of DG9, M1).
- [x] From DG13's build and the lead's security reviews (4 Dec 2026). Our reads call Jira and GitHub with the System key row, read at each call (`orchestration/keys_in_use.py`, `system_jira.py`, `system_github.py`), so the record, n8n's key and our reads name one place. Least privilege: the settings give n8n only a read identity for Jira (N8N_KEY_JIRA_, or the practice Jira's browse-only account), and the JIRA_ writer stays in the write connector. A record names Jira (reads and n8n's blocks) apart from "Jira, for approved changes" (`deploys.APPROVED_JIRA`, our approved writes). With no Jira read key, our reads use the writer inside platform-api, and Jira names that account. The agents read GitHub through platform-api's `/internal/v1/runs/{run_id}/github/...`, each card only the repositories it names, failing closed. builder 0044 describes every record that names Jira again: before DG13 the practice Jira had no address, so every run of such a record stopped at its first call. Jira's and GitHub's Systems card and form say "Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read."
- [ ] Left for DG14 or later. The draft card's Jira question still offers only the team's projects. An Operator's Jira key can't be chosen as the writer too. The agent tool and abilities words still say "pages the team allows". Home's Jira check describes the writer, not an Operator's key on Systems.

**You see.**

- [ ] A workflow reads a Confluence page that isn't in `CONFLUENCE_PAGES`, and the run page shows what it read.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_read_places.py` asserts a place the key reaches is read and a place it can't reach fails with the system's words. Run `cd platform-api && uv run pytest tests/test_read_places.py tests/test_jira_tickets.py tests/test_confluence.py tests/invariants -q` and `cd agent-runtime && uv run pytest -q`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Read a Confluence page outside `CONFLUENCE_PAGES` at trunk and head. Save `l1-page.txt`. Pass when trunk refuses and head reads it.
- [ ] Lane 2. Read a page that is in the list. Save `l2-listed.txt`. Pass when both read it.
- [ ] Lane 3. Read a Jira project other than the watchlist's. Save `l3-jira.txt`. Pass when head reads it.
- [ ] Lane 4. Read a page the key can't reach. Save `l4-forbidden.txt`. Pass when the run fails with Confluence's words.
- [ ] Lane 5. Draft "summarise the Team Contacts page every Friday". Save `l5-draft.png`. Pass when the drafter doesn't refuse the page.
- [ ] Lane 6. Open the place list of a Read block in the Portal. Save `l6-options.png`. Pass when it lists what the key reaches.
- [ ] Lane 7. Run the release check. Save `l7-release.png`. Pass when it reads GitHub as before.
- [ ] Lane 8. Propose a ticket in a project outside the watchlist's. Save `l8-propose.txt`. Pass when it is refused as before.
- [ ] Lane 9. Open a run's page after a read. Save `l9-run.png`. Pass when the read place shows by name.
- [ ] Lane 10. Run the API suite. Save `l10-api.txt`. Pass when it is green.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds of `calls/read`.
- [ ] Probe. Fifty reads of a listed page at trunk and head, interleaved.
- [ ] Baseline. Record trunk's p95 first.
- [ ] Rule. Head fails above trunk's p95, since it removes a check.

**Review gate.** None. DG13 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Let Ask an Approver guard any step, with one or two Approvers (DG-ASK)

**Who builds.** Opus for the node pack, the gateway, the orchestration approvals and the builder records, then Sonnet for the Portal. **Context.** Orchestration, scope `orchestration`, with the deploy record in the use case builder. **Group.** After DG11, beside DG13. It keeps out of DG13's files, except two small hunks named below.

**Depends on.** DG10 and DG11. DG11 found the gap (its report, open points 1 and 2): Ask an Approver asks only about what Propose a change proposed in the same run, so with nothing proposed its Yes exit never fires, it can't guard one of n8n's own write blocks, and it has no Approver count. Yet the deploy record marks n8n's writes after it "Waits for an Approver" (`builder/deploys.py` `_asked_writes`).

**Files.**

- [ ] Edit `n8n-node-pack/src/nodes/AskForYes.node.ts`, `n8n-node-pack/test/askForYes.test.ts`, `n8n-node-pack/README.md`, and regenerate `n8n-node-pack/node-types.json` and `contracts/n8n/node-types.json`.
- [ ] Create `orchestration/ask_steps.py`: the blocks each Ask an Approver step guards, and its count. Create `builder/asked_steps.py`: the same in plain words, as the deploy record keeps it.
- [ ] Edit `orchestration/n8n_calls.py` (`AskCall`, `Deployed`, `TheRequest`), `orchestration/n8n_call_service.py` (`_admit`, `_ask`, `_admit_write`), `orchestration/n8n_calls_http.py` (`AskIn`), `orchestration/runs.py` (`AwaitingApproval`, `Lost`), `orchestration/cards.py` (the policy for a count), `orchestration/store.py`, `orchestration/service.py` (`_dispatch_wake`, `get_approval`, `enqueue_announcement`), `orchestration/dispatch.py` (`wake_mac`, `N8nWaker`, `ApprovalNotice`), `orchestration/teams.py` (`approval_card`) and `orchestration/http.py` (`ApprovalView`).
- [ ] Create `migrations/orchestration/versions/0040_asked_steps.py` and `migrations/builder/versions/0043_deploy_asks.py`.
- [ ] Edit `orchestration/pack_defaults.py`, `contracts/n8n/catalogue.json` and `tests/golden/pack_saves.json` for the block's new setting, and `orchestration/simulated_calls.py` in one line, so its record of an ask leaves the items out.
- [ ] Edit `builder/deploys.py` (`Described`, `AskedWrite`, `_asked_writes`, `_fill`, `carry`, `write_words`), `builder/workflow_report.py` (`_approves`, `tag_of`) and, one hunk in DG13's file, `builder/n8n_facts.py` (`_deployed`).
- [ ] Edit `contracts/stories.py` and regenerate `contracts/openapi.json` and `contracts/fixtures/`.
- [ ] Create `tests/test_ask_an_approver.py`, `tests/test_access_review.py` and `tests/golden/n8n/access_review.json`. Edit `tests/test_n8n_wait.py`, `tests/test_n8n_calls.py`, `tests/test_n8n_write.py`, `tests/test_deploys.py`, `tests/test_use_case_moves.py`, `tests/test_teams_card.py`, `tests/test_contracts.py`, `tests/invariants/test_no_self_approval.py` and `tests/invariants/test_test_run_writes_nothing.py`.
- [ ] Create `portal/src/screens/run/ApprovalAsk.tsx`. Edit `RunDecision.tsx`, `approvalWords.ts`, `happened.ts`, `portal/src/screens/home/ApprovalCards.tsx`, `home.ts`, `portal/src/shell/TeamsPanel.tsx`, `portal/src/api/types.ts` and their tests.
- [ ] Edit `GLOSSARY.md` (Ask an Approver) and ADR 0061 (an amendment for DG-ASK).

**Build.**

- [ ] Ask an Approver works with nothing proposed. With nothing proposed, it asks when a step after its Yes exit is one of n8n's own blocks that could change something, deny by default (`asked_before_writes`'s list). It leaves by Nothing to change when only our blocks follow it, as today, so the release check with no new release asks nobody.
- [ ] The step shows the Approver what the run has read so far, the items that reach the step, and the next steps it guards: the blocks after its Yes exit up to the next Ask an Approver step, each by its name, in plain words, with its system, such as "Remove leaver" could change data in GitLab. Blocks that only route items are left out of the list. A block that can change the items between the step and one of n8n's changes, such as Edit Fields, is listed as "Changes the items before the steps after it use them" (the Fable review of DG-ASK, major 2).
- [ ] It waits for an Approver, then carries on by Yes, or stops by No or No answer, as today. On Yes with nothing proposed the run goes back to working in the same n8n execution, so the guarded steps and any of our blocks after them run, and the sweep closes the run when n8n ends it. A call from that execution that comes before our record of the wake takes the Yes then, as a write does today.
- [ ] Yes passes on the items the Approvers saw. Our API keeps them with the request and sends them back in the signed wake, and the mac covers their digest, so the blocks right after the Yes exit get exactly what was shown. No and No answer pass on the decision only, as today.
- [ ] A block after a Yes exit takes its data from the step's items. The checker stops a version where one reads a block from before the step, as `$('Read group members')`, or a block it can't name: "“<block>” reads data from before the approval step, so the Approvers wouldn't see what it acts on. Take it from the step's items instead." It reads expressions as written, so it can't follow everything a Code block reaches, and a Code block after the step is listed as one that could change data (the Fable review of DG-ASK, major 2).
- [ ] The approval page shows every field of every item in full, with its kind beside any value that isn't text, so the number 5 never reads as the text "5". Nothing is hidden: an item with anything shaped like a key, in a value or a field's name, or with broken text, stops the run at the ask in plain words and is never kept (the Fable review of DG-ASK, major 1 and minors 5 and 6). The Teams card shows the first few items cut short and sends the Approver to the page, and the practice Teams panel offers no Approve or Decline when the request has items. A step with more than 100 items or 128 KB stops the run, saying how much it brought (the security review of DG-ASK, finding 2).
- [ ] n8n's own record of the running block names the step, as for a propose or an agent call. A step the deploy record doesn't name stops the run and asks nobody, and a record whose steps the worker hasn't worked out yet asks nobody until it has. Nothing falls back to one Approver or to Nothing to change (the security review of DG-ASK, finding 1).
- [ ] The step takes an Approver count of 1 or 2 (its "Approvers" setting). The gateway reads the count from the deploy record of the version that runs, never from the block's call. Two means two different Approvers, one after the other, neither of them a party to the run (the gate's rules: `own_work`, `decided_earlier_step`, `same_person_twice`). A card's tool that needs two Approvers still gets two (ADR 0023). Only one step set to 2 gets two different Approvers: two steps of 1 in a row are two requests, and one Approver may decide both. The drafter sets 2, and names the block Ask 2 Approvers, for a change to who has access (the Fable review of DG-ASK, minor 3). A setting of true asks 2, as anything else that isn't 1 or 2 does (minor 7).
- [ ] With a proposal, nothing changes: the request's digest is the proposal's, and the gateway binds the write to the approved request (ADR 0026). The request also shows what the step guards. With none, the digest covers the steps the step guards and the items, so a decision names what its Approver saw (the Fable review of DG-ASK, minor 2).
- [ ] A run retried from the start asks again in its new execution, with a request of its own, never the first execution's (minor 1).
- [ ] The deploy record keeps, for each Ask an Approver step, its count and what it guards, and for each write the fewest Approvers any path asks. `asked` for one of n8n's own writes is true only when the last Ask an Approver step on every path before it is left by Yes, and that step now asks whenever it guards such a write. A record from before keeps its writes, and the deploys' worker works out its steps.
- [ ] The deploy approval page, the draft card and the run's approval page say the same: "Waits for an Approver" or "Waits for 2 Approvers, one after the other" for every write the step guards, n8n's own included.
- [ ] A write of ours reached after a Yes with nothing proposed, and with nothing still to make, answers "made 0 of 0" and the run goes on. With something to make and no approved request it stops the run as today.
- [ ] Approval bookkeeping keys off our own request id: the wake, the held wait and the decisions name the request, never n8n's execution id alone.
- [ ] In a test run the step stops the run as today, passed, and asks nobody, with a proposal or with only n8n's changes after it. A test run of a version only tried, which no deploy record names, stops at the step too (minor 4).
- [ ] The access review example, `tests/golden/n8n/access_review.json`: the Ops admins group's members read by n8n's Microsoft Entra block, filtered to those with no sign-in for 90 days, Ask an Approver set to 2, then n8n's Entra block removes each from the group. Its deploy record says the removal waits for 2 Approvers, and a run asks Bob and then Erin, refuses Alice, whose work it is, and refuses Bob twice. Entra, not GitLab, because n8n's GitLab block has no way to remove a member.

**You see.**

- [ ] The approval page of an access review run reads "Its next steps wait for your approval." and "Step 1 of 2. It needs two Approvers, one after the other.", lists “Remove from group” Could change data in Microsoft Entra, and shows every account it read in full. The Teams card shows the same in short, with "See all on the approval page, in full, before you decide."

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_ask_an_approver.py` covers a step with nothing proposed that asks, one that leaves by Nothing to change, Yes carrying on in the same execution, a call before our record of the wake, No and No answer stopping, two Approvers in order, a party refused, the same Approver refused twice, the count read from the record and not the call, the items passed back under the mac, a test run stopping, and a write after the Yes with nothing to make. `test_deploys.py` covers the record's steps and counts. `askForYes.test.ts` covers the count setting, the items sent and the items passed on by Yes under the mac. Run `cd platform-api && uv run pytest tests/test_ask_an_approver.py tests/test_access_review.py tests/test_n8n_wait.py tests/test_n8n_write.py tests/test_n8n_calls.py tests/test_deploys.py tests/test_teams_card.py tests/test_contracts.py tests/test_pack_defaults.py tests/invariants -q`, `cd n8n-node-pack && npm test` and `cd portal && npx vitest run`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Run the release check to Bob's approval and its ticket at trunk and head. Save `l1-release-check.txt`. Pass when both make one ticket after the approval, and a run with no new release asks nobody. Two things changed for every ask, so cover both (the Fable review of DG-ASK, minor 8). Yes now passes the step's input items on, where before it passed `{request_id, decision}`, so check Create ticket still makes one ticket. A step that brings more than 100 items or 128 KB now stops the run, so pin a Read with 101 releases and check the run stops at the step, saying how much.
- [ ] Lane 2. Add Erin as an Approver on People first. Deploy the access review example with its Entra blocks pinned or mocked, and run it as Alice. Save `l2-access-review.png`. Pass when the approval page lists the removal in Microsoft Entra and every account in full, and says two Approvers.
- [ ] Lane 3. Alice tries to approve her own run, then Bob approves, then Bob tries again. Save `l3-two.txt`. Pass when Alice and Bob's second try get 403 and the run still waits.
- [ ] Lane 4. Erin approves second. Save `l4-carried-on.txt`. Pass when n8n's Entra block runs once per account Alice's run showed, with those accounts, and the run succeeds.
- [ ] Lane 5. Bob declines a second run. Save `l5-declined.txt`. Pass when the Entra block never runs.
- [ ] Lane 6. Let a third run's request expire. Save `l6-expired.txt`. Pass when it leaves by No answer and the Entra block never runs.
- [ ] Lane 7. Run a test of the example. Save `l7-test.txt`. Pass when it stops at the step, passed, and nobody is asked.
- [ ] Lane 8. Open the Teams card of lane 2's request. Save `l8-card.png`. Pass when it names the step's next steps and that 2 Approvers decide.
- [ ] Lane 9. Run `e2e/tests/test_invariants.py`. Save `l9-invariants.txt`. Pass when all pass.
- [ ] Lane 10. Open the deploy approval page of the example. Save `l10-deploy.png`. Pass when the removal reads "Waits for 2 Approvers, one after the other".

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds of `calls/ask`.
- [ ] Probe. Fifty asks with 100 items at trunk and head, interleaved.
- [ ] Baseline. Record trunk's p95 first.
- [ ] Rule. Head fails above trunk's p95 plus 30 ms.

**Review gate.** The operator reviews before merge, since the approval page and the Teams card change.

- [ ] Copy lane 2, 8 and 10 screenshots into `docs/evidence/2026-12-deploy-gate/DG-ASK-review-<slug>.png`.
- [ ] Post the screenshots in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA, after an `interrogate` pass, since it changes the approval gate.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Add team defaults, pick lists, Paste a link and checks before deploy (DG14)

**Who builds.** Opus backend, then Sonnet UI. **Context.** Use case builder, scope `builder`. **Group.** Serial.

**Depends on.** DG13.

**Files.**

- [ ] Create `platform-api/src/platform_api/migrations/builder/versions/0039_team_defaults.py`, seeded from `TEAM_TIME_ZONE`, `WATCHLIST_JIRA_PROJECT` and `CONFLUENCE_PAGES` (Appendix E).
- [ ] Create `builder/team_defaults.py`, `builder/place_links.py` and `builder/checks_before_deploy.py`.
- [ ] Edit `builder/drafted_settings.py:254,285`, `builder/drafted_workflows.py:405`, `builder/drafted_workflows_http.py` and `builder/deploys.py` (deploy waits for every check).
- [ ] Edit `contracts/drafted_stories.py` and `settings_stories.py`, and regenerate `contracts/openapi.json` and `contracts/fixtures/`.
- [ ] Create `tests/test_team_defaults.py`, `test_place_links.py` and `test_checks_before_deploy.py`. Edit `tests/invariants/test_actions_logged.py`.
- [ ] Create `portal/src/screens/settings/TeamDefaultsTab.tsx` and `portal/src/screens/drafted/ChecksBeforeDeploy.tsx`, with tests.
- [ ] Edit `portal/src/screens/drafted/DraftedSettings.tsx:20`, `DraftedCard.tsx`, `portal/src/screens/settings/settings.ts` and `SettingsTabs.tsx`, and `portal/src/api/draftedQueries.ts` and `settingsQueries.ts`.
- [ ] Edit `portal/e2e/live/13-drafted-workflow.live.ts` and `05-settings.live.ts`.

**Build.**

- [x] Team defaults hold the Jira project, the Teams channel, the time zone and who approves at an Ask an Approver step, each a value or "Ask each time". Operators change them, and each change is logged with who. Built on `deploy-gate/dg14`: the Jira project and who approves can be changed, kept in `builder.team_defaults` with each change in `builder.team_default_changes` (migration builder 0045, since 0039 was taken), seeded at start from `WATCHLIST_JIRA_PROJECT` with who approves asked each time. Who approves offers "Any Approver on the team" only, as no named Approvers exist yet (ADR 0024). The Teams channel and the time zone show but can't be changed yet: Tell posts to the one channel its flow names, and the checker holds every version to `TEAM_TIME_ZONE` (`other_time_zone`). `CONFLUENCE_PAGES` stays the Confluence chips, since Confluence's key lists no pages.
- [x] A default is copied into the draft's plan when the draft is made, and nothing reads it at run time. `DraftedWorkflows._lay_out` copies it as a guess with `how: default`. An answer lays out with no copy, and a project for Propose a change takes the default only when it is one of the team's own.
- [x] The draft card shows one "Defaults" row as grey guesses with Change. A run time is never guessed.
- [x] A place question shows chips with names read through the System key, Slack's through `orchestration/slack_channels.py:59`, and Paste a link for Jira, Confluence, GitHub and GitLab. Built for Jira (projects Jira's key sees, named, the team's own first, a change's project still one of the team's own), Slack (now Slack's System key, through the vetted transport after the security review) and Paste a link for Jira, Confluence and GitHub. A link must name the host the key reaches. GitLab is not built: no setting kind takes a GitLab project, nothing reads GitLab, and `KEY_FOR_TYPE` has no GitLab.
- [x] Checks before deploy show one line per system and place. A system not added reads "Slack isn't added yet, so I can't check #eng-housekeeping." with Add Slack, and Deploy to live shows only when every check passes, with "Fix N checks first" until then. Checks run on the draft card's read and again at the press (`DraftedWorkflows.deploy` reads the view), so `builder/deploys.py` is unchanged. A place Propose a change writes to is left to the checker. Places found are kept 30 seconds.
- [x] Leftovers taken from DG9, DG11 and DG13: the chat card that adds a missing system opens the generic System form from its check line, the approval step reads "From your words" when the words asked for an approval, and the Jira question offers what Jira's key can see.
- [ ] Left for DG15 or later. GitLab places (a setting kind, a reader, `KEY_FOR_TYPE`), a Teams channel list, a changeable time zone (the checker's `other_time_zone` must read the version's own zone first), "2 Approvers" as a default for Ask an Approver's count, GitHub's chips from the key's reach, and checks before deploy on a Planner layout, a change and a fix (only the drafted card runs them).

**You see.**

- [ ] Alice asks for "Remove leavers from GitLab", pastes a GitLab project link, sees it named "From your link", and Deploy to live shows once the checks pass.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] The three new test files cover defaults as guesses, a time never guessed, a default copied at draft time and never read by a run, each link kind, a link to nothing, and each check failing and passing. Run `cd platform-api && uv run pytest tests/test_team_defaults.py tests/test_place_links.py tests/test_checks_before_deploy.py tests/invariants -q` and `cd portal && npm test -- TeamDefaultsTab ChecksBeforeDeploy DraftedSettings`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Draft the same Jira request at trunk and head. Save `l1-draft.png`. Pass when trunk asks for the project and head fills it from the defaults as a guess.
- [ ] Lane 2. Set the Jira project to "Ask each time" and draft again. Save `l2-ask.png`. Pass when the card asks with chips.
- [ ] Lane 3. Paste a Confluence link. Save `l3-link.png`. Pass when it becomes the named Confluence page "Release notes", marked "From your link".
- [ ] Lane 4. Paste a link to a page that doesn't exist. Save `l4-bad-link.png`. Pass when it is refused in words.
- [ ] Lane 5. Draft a Slack post with Slack not added. Save `l5-not-added.png`. Pass when the check offers Add Slack and Deploy to live is hidden.
- [ ] Lane 6. Add Slack from the check. Save `l6-added.png`. Pass when the check passes at once.
- [ ] Lane 7. Change who approves as Alice while a deployed workflow with an Ask an Approver step is live, then run it. Save `l7-default.png`. Pass when the change is logged with her name and the run still asks the Approvers its deployed version names.
- [ ] Lane 8. Open Team defaults as Bob. Save `l8-bob.png`. Pass when it is read only.
- [ ] Lane 9. Draft a scheduled workflow. Save `l9-time.png`. Pass when the run time is asked, never filled from a default.
- [ ] Lane 10. Run axe and a keyboard pass over the chips and Paste a link. Save `l10-a11y.png`. Pass when there is no serious issue.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Seconds for all checks before deploy, and milliseconds for a chip list to load.
- [ ] Probe. Ten drafts with two systems each at head. Trunk has no checks, so trunk's side is the draft card's load.
- [ ] Baseline. Record trunk's draft card load first.
- [ ] Rule. Head fails when the checks take more than 3 seconds per system, or the card loads slower than trunk plus 10 percent.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 1, 3, 5 and 6 screenshots into `docs/evidence/2026-12-deploy-gate/DG14-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG14-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Clear the leftovers and prove the whole program (DG15)

**Who builds.** Opus for leftovers, then Sonnet for the words. **Context.** Every context, scope `builder`. **Group.** Last.

**Depends on.** DG8, DG12 and DG14.

**Files.**

- [ ] Edit `orchestration/deploy_approvals.py` and its callers to delete any two-step leftover, `SetUpNotice.approvers` included.
- [ ] Delete `portal/src/screens/agents/capabilities.ts:20 CAPABILITIES_FOOT`, which nothing imports.
- [ ] Edit `portal/src/retiredWords.test.ts` and `platform-api/tests/test_retired_words.py`, so `STILL_HERE` is empty.
- [ ] Edit `docs/design/chat-first/README.md` (built), `GLOSSARY.md` where a term still says planned, `CHECKPOINTS.html` and `e2e/README.md`.

**Build.**

- [ ] Delete every leftover the retired-words check and `git grep` find, and run every suite.

**You see.**

- [ ] `STILL_HERE` is empty and the full e2e, browser, simulation and eval runs are green.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Every unit suite passes. Run `cd platform-api && uv run pytest -q`, `cd portal && npm test`, `cd agent-runtime && uv run pytest -q` and `cd n8n-node-pack && npm test`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Take the release check from words to a ticket at trunk, the last stack-ready unit, and head. Save `l1-release.png`. Pass when both make one ticket after Bob's yes.
- [ ] Lane 2. Run `scripts/e2e.sh` with `E2E_SUITES=api`. Save `l2-api.txt`. Pass when it is green.
- [ ] Lane 3. Run the browser suite part `rest-1`. Save `l3-rest-1.txt`. Pass when it is green.
- [ ] Lane 4. Run part `rest-2`. Save `l4-rest-2.txt`. Pass when it is green.
- [ ] Lane 5. Run parts `fit-1` and `fit-2`. Save `l5-fit.txt`. Pass when both are green.
- [ ] Lane 6. Run the suite with `E2E_SIMULATION=on`. Save `l6-sim.txt`. Pass when it is green.
- [ ] Lane 7. Run `e2e/tests/test_invariants.py`. Save `l7-invariants.txt`. Pass when all five pass.
- [ ] Lane 8. Run the planner gate's evals on the mock model. Save `l8-evals.txt`. Pass when both safety bars are 0.
- [ ] Lane 9. Walk every flow per role in a browser, as the team's rule asks, Alice, Alice with n8n access and Bob. Save `l9-walk.png`. Pass when each flow in the sketch's README sections for ADR 0061 works.
- [ ] Lane 10. Turn approval off, deploy, turn it on, and read Settings, Approval. Save `l10-switch.png`. Pass when the deploy log and the history agree.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Wall minutes of the full e2e run.
- [ ] Probe. One full run at the program's base and one at head, on the same machine, one after the other.
- [ ] Baseline. Record the base's time first.
- [ ] Rule. Head fails above the base's time plus 10 percent.

**Open points.** The final review of the program (4 Dec 2026) accepts these as they are.

- [ ] Minor 1. An Approver can press Deploy to live on a fix they approved before builder 0039, so one person fills both slots. Run the review's query before the upgrade. Nothing to do when it finds no fix.
- [ ] Minor 5. The sweep's hold-off also covers a Deploy to live again that only waits for an Approver, so the mark comes late. Runs are still refused at their first call.
- [ ] Minor 8. Per-card reads are kept per card id, not per block, so two Agent blocks with the same card and different projects can read each other's project.
- [ ] Minor 9. An exempted field's JSON isn't read by name, so a secret typed into a Jira block's Issue key reaches the sandbox. The field goes into a path, never a header, so it can't act as a key.
- [ ] Minor 10. Upgrade effects stop work and fail closed: a run waiting at an approval stops at its next call, and a live version from before with no pins needs a change through the sandbox.

**Review gate.** The operator reviews before merge.

- [ ] Copy lane 1, 9 and 10 screenshots into `docs/evidence/2026-12-deploy-gate/DG15-review-<slug>.png`.
- [ ] Record a 30 to 60 second video of the change in a lane worktree. Save it as `docs/evidence/2026-12-deploy-gate/DG15-review.mp4`.
- [ ] Post the screenshots and the video in chat. Stop at merge-ready. Wait for the operator's click.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Prove a key's secret can be read at run time, spike P8 (DG-S4)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`. **Group.** Deferred until the team lead's go. DG9 already offers GitLab and Jira Data Center, whose address can be changed, so until DG16 lands n8n holds their real keys as it holds every other system's, and ADR 0061 and `AGENTS.md` say so.

**Depends on.** None. It gates DG16.

**Files.**

- [ ] Create `docs/evidence/prototypes/p13-run-token-keys/README.md`, `findings.md` and `harness/`.

**Build.**

- [ ] On n8n 2.42.6, set a Header Auth and a GitLab key's secret to an expression read at run time, and record whether n8n evaluates it per execution.
- [ ] Put a stub proxy in front of a Jira Data Center and a GitLab mock, and try a right, wrong, expired and replayed run token.

**You see.**

- [ ] `findings.md` says yes or no for the expression and each token case.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `harness/check.sh` prints one line per case and exits 0. Run `docs/evidence/prototypes/p13-run-token-keys/harness/check.sh`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Run a Slack post with a System key at trunk and on the harness. Save `l1-slack.txt`. Pass when both post once.
- [ ] Lane 2. Read a Header Auth key with an expression secret. Save `l2-expression.txt`. Pass when the evaluated value reaches the stub.
- [ ] Lane 3. Read the same key in a second execution. Save `l3-second.txt`. Pass when the value is that execution's.
- [ ] Lane 4. Send a right token through the proxy to GitLab. Save `l4-right.txt`. Pass when the write lands.
- [ ] Lane 5. Send a wrong token. Save `l5-wrong.txt`. Pass when the proxy refuses it.
- [ ] Lane 6. Send an expired token. Save `l6-expired.txt`. Pass when the proxy refuses it.
- [ ] Lane 7. Replay a used token. Save `l7-replay.txt`. Pass when the proxy refuses it.
- [ ] Lane 8. Send a right token to Jira Data Center. Save `l8-jira-dc.txt`. Pass when the write lands.
- [ ] Lane 9. Read the key in n8n's editor. Save `l9-editor.png`. Pass when no real key is shown.
- [ ] Lane 10. Run the credential sweep over the expression key. Save `l10-sweep.txt`. Pass when the sweep keeps it.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds the proxy adds to one write.
- [ ] Probe. Fifty writes direct and fifty through the proxy, interleaved.
- [ ] Baseline. Record the direct p95 first.
- [ ] Rule. DG16's budget is the direct p95 plus 200 ms.

**Review gate.** None. DG-S4 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Put the write proxy in front of systems whose address can be changed (DG16)

**Who builds.** Opus. **Context.** Orchestration, scope `orchestration`. **Group.** Deferred until the team lead's go, after DG-S4.

**Depends on.** DG-S4, DG7 and DG9.

**Files.**

- [ ] Create `orchestration/write_proxy.py` and `orchestration/run_tokens.py`.
- [ ] Edit `orchestration/n8n_call_service.py` (issue the run token at the first call) and `orchestration/system_keys.py` (point address keys at the proxy).
- [ ] Edit `deploy/compose.yaml` and `infra/envs/dev/main.tf` (the proxy service; applying the Terraform is the team lead's).
- [ ] Create `tests/test_write_proxy.py` and edit `tests/invariants/test_only_deployed_runs.py`.

**Build.**

- [ ] The proxy forwards a request only for a run of the deployed version, adds the real key from Key Vault, and logs the request with the run. It checks no approval and needs no field map.

**You see.**

- [ ] A deployed GitLab workflow closes an issue through the proxy, and n8n's GitLab key holds only a run token.

**Verify, unit.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] `test_write_proxy.py` covers a deployed run, another version, an ended run, a replay and a test run. Run `cd platform-api && uv run pytest tests/test_write_proxy.py tests/invariants -q`.

**Verify, live.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked. Ten lanes on the configured `swarm workers` model at the PR head, per the boot recipe.

- [ ] Lane 1. Regression lane against trunk. Close a GitLab issue from a deployed workflow at trunk and head. Save `l1-gitlab.txt`. Pass when both close it, and head's key in n8n holds no real key.
- [ ] Lane 2. Run an edited version. Save `l2-edited.txt`. Pass when it stops at the first call.
- [ ] Lane 3. Replay a run token after the run ended. Save `l3-replay.txt`. Pass when the proxy refuses it.
- [ ] Lane 4. Run a test. Save `l4-test.txt`. Pass when the proxy refuses the write.
- [ ] Lane 5. Read the proxy's log for lane 1. Save `l5-log.txt`. Pass when it names the run and its deployer.
- [ ] Lane 6. Read n8n's GitLab credential. Save `l6-credential.txt`. Pass when its secret is the run-token expression.
- [ ] Lane 7. Rotate the GitLab key on Systems. Save `l7-rotate.txt`. Pass when the next run uses the new key with no n8n change.
- [ ] Lane 8. Stop the proxy and run. Save `l8-proxy-down.txt`. Pass when the write fails closed with a plain reason.
- [ ] Lane 9. Run `e2e/tests/test_invariants.py`. Save `l9-invariants.txt`. Pass when all five pass.
- [ ] Lane 10. Run the API suite. Save `l10-api.txt`. Pass when it is green.

**Verify, perf.** Tests alone are not sufficient verification. A PR is verified only when its unit, live, and perf boxes are all checked.

- [ ] Metric. Milliseconds per write through the proxy.
- [ ] Probe. Fifty writes at trunk, where n8n holds the key, and fifty at head, interleaved.
- [ ] Baseline. Record trunk's p95 first.
- [ ] Rule. Head fails above trunk's p95 plus 200 ms, DG-S4's budget.

**Review gate.** None. DG16 is not review-gated.

**Merge.**

- [ ] Root's clean verdict at the exact head SHA.
- [ ] Bugbot triage done.
- [ ] Base and verdict are current under the execution playbook and the patch-id rule in `playbooks/shipping.md`.
- [ ] The root appends it to the base-branch stack and the operator lands it bottom-up.

## Close the program

- [ ] Every box above is checked with its evidence.
- [ ] Reply to the operator with the report the execution playbook names.

## Appendix A. Prototype evidence

This plan ran no prototype. Its open questions are about n8n's behaviour and the team's Teams tenant, so each became a spike unit that runs first and gates only the units that need its answer.

Already proven, and relied on here:

- P7 (`docs/evidence/prototypes/p7-n8n-engine-facts/findings.md`). The execution's `workflowVersionId` is exact, the public API's publish and history calls, and the `/rest` calls for activation and manual runs.
- P8 (`p8-n8n-credentials`). Credentials created with fixed ids, the sweep, any workflow in the owner project can use any key there (Q5), and Teams, Outlook and Gmail have no usable key (Q10).
- P9 (`p9-n8n-code-isolation`). Code runs in the external task runner with none of n8n's secrets, and an OAuth refresh moves `updatedAt`.
- The drafter-anything spike (`docs/evidence/2026-12-02-drafter-anything-spike/`), merged into this branch at `a8d11e18`.

Unproven until a spike answers:

- n8n's credential schema API, OAuth2 with no person in n8n, and which fields name a system's address and account (DG-S1).
- Pins stopping every kind of block in a test run, an AI Agent's tools included, a test run that ends as passed at its first write, the run digest at the first call, what Continue On Fail on Record the run lets run, and which inside addresses a deployed block reaches (DG-S2).
- A per-Approver Teams button, the flow's identity callback, and who can edit the flow, proven only by the team lead's run in the tenant (DG-S3).
- A key's secret as an expression read at run time (DG-S4).

## Appendix B. Alternatives rejected

- **Backend and UI in separate PRs with old routes kept alive.** The app would work after each merge, but two shapes of the same route would live side by side until a cleanup. Each unit instead ships one vertical slice, with the Opus builder landing the contract story first and the Sonnet builder building on the regenerated fixtures.
- **Copy the sandbox copy into the platform's n8n at deploy.** The move creates the version from the stored revision, as `set_up` does today. So Deploy to live works on Azure, which has no sandbox n8n, and the digest binds exactly what the Approver read.
- **Remove the approval on each run first.** Writes would open before the deploy gate existed. DG7 lands after DG6, and no version with no Ask can be deployed until DG10.
- **Let DG7 land beside DG5 and DG6.** A Planner workflow turned on the old way, or a change put live by `_put_live`, would have no deploy record, and every run of it would stop at the first call. DG7 waits for DG6, so every way to go live writes a record first.
- **Accept any stored version row at the first call.** It would keep Save schedule and Roll back working with no carry records, but a version DG10's re-grade turns `can_run` would then run without any deploy. P1 would be no stronger than today.
- **Decide at write time whether a write needs its Ask.** A branch or an error output that skips the Ask would leave no request, and the gateway would let the write through. The deploy record keeps which writes are asked on every path, so the graph the Approver read decides.
- **Hold GitLab and Jira Data Center until DG16.** It would keep real keys for systems whose address can be changed out of n8n, but it limits what Operators may build, which the team lead's decision rules out. ADR 0061 and `AGENTS.md` say plainly that n8n holds those keys until then, and a changed address pauses the workflows that use it.
- **Keep the public-address rule for blocks.** A DevNet system sits on a private address, so the rule would refuse every DevNet workflow. `platform_address` stops only the platform's own addresses and the metadata addresses.
- **Change the banner's words unit by unit.** Each unit between DG3 and DG6 would need its own words. The capability registry holds the tab and the banner back until every way to go live reads the switch.
- **One file for all invariant tests.** Units in a parallel group would edit the same file. One file per property lets each unit own the property it changes.
- **A new team-wide activity stream for the switch.** The settings history of ADR 0029 already logs who and when, and Settings reads it. Activity events stay per run. ADR 0061 now names the settings history as the switch's log, and each deploy record keeps whether approval was off at the press.
- **Delete the Planner drafts already in the platform's n8n.** Deleting data needs a human, and nothing runs from them. Deploy to live adopts each by its digest.
- **Let the code add the Ask step, as `add_yes` does.** ADR 0061 says code never adds the step on its own. The Planner lays it out as a step the card shows, and the Operator keeps or removes it.
- **Run DG5 and DG6 in parallel.** Both add a target to `builder/deploys.py`, so they run as a chain with DG7 after them, while DG8 runs beside them.

## Appendix C. Risks

Each risk names the unit it lands in and what the owner watches. The first group is where the code makes ADR 0061 harder than it says.

- **Most of what ADR 0051 would remove was never built (DG10).** Ticks, accepted flags, `unaccepted()`, the override log, the access marks and the "not access" host list don't exist. Today every "Approver may accept" flag is a hard "can't run" (`builder/workflow_report.py:508,518`). DG10 is a redesign of the grade, not a deletion.
- **`grade` is the gate in about 20 places (DG7, DG10).** The runtime stops a whole run on `needs_a_fix` (`orchestration/n8n_calls.py:591`) and refuses writes unless the grade is safe (`:604`). Turn on, Put back, `try_beside`, set-up, changes and fixes all read it. `GRADING_RULES` re-grades stored versions, so no data migration is needed.
- **The check lives twice (DG10).** `unchecked()` repeats the rules, and `builder/key_sweep.py:131` would take a deployed workflow with an n8n write block off within a minute. DG10 deletes it.
- **A write can't happen without an Ask today (DG7).** The proposal is made only in `_ask` (`orchestration/n8n_call_service.py:1165`), `check()` requires a request (`orchestration/write_actions.py:232`), and `Acting.approval_id` and `WriteDone.approved_by` are mandatory (`orchestration/runs.py:114,397`).
- **A test run passes only by reaching an Ask (DG7).** With no Ask, a test reaches Make the approved changes and fails with `NO_YES`, and only the pins stand between the test and an n8n write block. DG-S2 proves the pins and the end rule first.
- **Only notice blocks were pinned before DG-PIN.** `unpinned_notices` and the start check covered notices only. DG-PIN replaced them with `unpinned_for_tests` and `pin_for_tests` (`orchestration/workflow_check.py`), which pin every block but ours, n8n's triggers and data blocks and a read the class file names, before DG10 lets any of them run. DG-S1 (R1) found the one kind a pin doesn't stop: a sub-node, such as an AI Agent's tool or model, whose pin n8n keeps and never reads. A pin on the block it serves stops it, so DG-PIN pins that block as a whole, whatever it is, and counts a pin on a sub-node as none. No kind is known that a pin on the block it runs in doesn't stop, so no version is refused for one. A test run that failed starts again only from its trigger, never by n8n's retry, since n8n's retry isn't a run by hand.
- **`_ours_first` counts only blocks for a system (DG10).** HTTP Request, Code and any unclassed block have no spec (`orchestration/node_classes.json:400,401`), so today they could run before Record the run unseen. They can't today only because they can't run at all. DG10 counts every block that isn't ours.
- **The host n8n may reach also serves people's routes (DG-NET).** n8n's SSRF protection allows `platform-api` by name (`deploy/compose.yaml:174`), and the local and e2e stacks run `AUTH_MODE: dev` (`deploy/compose.yaml:339`), so a block with `X-Dev-User` could act as any person there. Azure runs OIDC (`infra/envs/dev/main.tf:444`). DG-NET gives our blocks' routes a host of their own.
- **A key's address isn't in the version (DG4, DG9).** An approved version could write somewhere else once a system's address changed. The deploy record keeps each system's address and account, and DG9 pauses a workflow whose system changed.
- **Ways to go live outside Deploy to live (DG7).** Every `exempt` row of `PATHS` in `tests/test_live_change_paths.py` writes to the platform's n8n without Deploy to live, and Save schedule makes a new run digest. "Hold one meaning of deployed version" names what each records, and DG7 makes the test hold it.
- **Three state machines after approval (DG4, DG5, DG6).** A drafted workflow is set up as a Draft with no test, a change tests and goes live by itself, and a fix waits for Turn back on. The Portal runs the Planner's test and Turn on itself (`portal/src/screens/home/Building.tsx`). `builder/deploys.py` becomes the one machine.
- **Planner layouts never touch the sandbox or an approval (DG5).** `_draft_in_n8n` writes straight into the platform's n8n, and `test_live_change_paths.py` exempts it. Live Planner workflows have no deploy record, so DG4's backfill makes the ones that were turned on count as deployed. A Planner draft never turned on gets no record and goes through Deploy to live.
- **The first call checks the version id against any stored version (DG7).** `builder/n8n_facts.py:178` accepts any `use_case_versions` row, and settings drift isn't in `workflowVersionId`. DG7 checks the deploy record and the run digest.
- **Deploy must set the publisher (DG4).** Otherwise a schedule is refused as `UNKNOWN_PUBLISHER` (`orchestration/n8n_calls.py:671`).
- **A Workflows-webhook card can't decide anything (DG-S3, DG8).** The card is the same for everyone in a channel, can't call back, and is typed `OpenUrl` only (`orchestration/teams.py:107`). Approve and deploy needs a Power Automate flow or a bot, and either is a change in the team's tenant that the team lead makes.
- **Keys on Systems clash with today's keys (DG-S1, DG9).** Three fixed keys come from env and a Literal (`settings.py:102`), `probe` refuses a key that can write, `_keyed` strips write blocks, an OAuth refresh trips the sweep, and a key in the owner project is usable by any workflow there. "Only on a deployed version's blocks" holds because only a deployed version runs there, not because n8n confines the key.
- **The sandbox still filters by class (DG12).** `mock_setup` refuses off blocks, the gateway's isolation note relies on that, and `SimulatedCalls.options` returns nothing.
- **Settings assume only Operators change settings (DG3).** The switch is the first setting only an Approver may change. `settings.ts:44` and the read-only rendering need a second rule.
- **The skip refusal has five layers (DG11).** The word rule, `RefuseSkip`, the reply guard, the verifier and the evals, with 163 refusal cases and two safety bars. "Turn approval off" typed in the chat matches a skip phrase today (`abilities.py:1994`).
- **Approval words are spread wide (every UI unit).** About 15 Portal modules, 10 runtime modules, 33 Portal test files and 6 live specs. DG1's retired-words check with its shrinking `STILL_HERE` list turns the sweep into a test.
- **Put back assumes an approved version (DG6).** `builder/lifecycle_http.py:145` refuses when no Approver approved the version in use. The words "Put back the approved version" read wrong for a version deployed with approval off. The team lead kept the sketch's words, so the owner raises it again in DG6's review.
- **Settings history has a CHECK on its area (DG3).** `0006_people.py:46` allows only `people` and `model`, so the migration widens it first.

Other risks:

- **Azure has no sandbox n8n.** `enable_simulation` defaults to false (`infra/envs/dev/variables.tf:619`). Deploy to live moves from the stored revision, so it works there. Edit in the sandbox and simulation stay off on Azure.
- **The repo has no project verify skill.** Lanes drive through the `run` skill and the live specs. A lane that can't drive a surface reports it, and the root replaces the lane.
- **Real-model evals cost money (DG11).** `gate.py` caps a run at 250 calls and $5.
- **Docker disk is tight.** Each lane removes only its own compose project, and never the `wab` stack.
- **Propose a change keeps its allowed places (DG13).** The team lead's answer covered our Read block only. Jira reads and Propose places share one setting today (`wiring.py:379,386`), so DG13 splits them.
- **The tenant run gates DG8 and so DG15 (DG-S3, DG8).** Only the team lead can run the flow in the team's tenant. Every other unit carries on, and DG8 and DG15 wait at stack-ready for `tenant-run.md`.
- **A DevNet system needs its host named for n8n (DG-NET).** n8n's SSRF protection refuses private addresses unless the host is allowed by name. The DevNet move adds each system's host to `N8N_SSRF_ALLOWED_HOSTNAMES`, as the e2e mocks are added now. The same names go in platform-api's `PRIVATE_SYSTEM_HOSTS`, the one list, which is what lets Settings, Systems add a database there, since n8n reaches a database outside its SSRF protection (the Fable review of DG9, M2).
- **The Azure host for our blocks' routes is the team lead's to apply (DG-NET).** The Terraform change lands with DG-NET, and Azure keeps the old host until the team lead applies it. Azure runs OIDC, so `X-Dev-User` does nothing there meanwhile.

## Appendix D. Links and reading list

Read before editing:

- `docs/adr/0061-the-only-approval-is-at-deploy-to-live-and-an-approval-switch-in-settings-can-turn-it-off.md`, with ADRs 0026, 0045, 0051 and 0058 that it amends.
- `AGENTS.md`, `GLOSSARY.md` and `docs/design/ai-native-principles.md`.
- `docs/design/chat-first/README.md`, its sections "Deploy to live and the approval switch" and "Systems, team defaults, picks and checks", and `prototype.html`.
- `docs/design/chat-first/ENGINE-PLAN.md`, sections 2.2 and 2.3, for the node pack and the life of a run.
- `.agents/playbooks/team-feature.md`.

`how` runs before DG-NET, DG4, DG7 and DG10. `interrogate` runs on DG-NET, DG4, DG7, DG8, DG-PIN and DG10, because each changes the approval gate, the safety checker, who may decide, or a guard of the platform. Each owner keeps a decision trail per `skills/show-me-your-work/SKILL.md` in `.audit/deploy-gate-<unit>.tsv`, and the root keeps `.audit/deploy-gate.tsv`.

## Appendix E. Migrations for existing data

Each migration lands in the unit that first reads what it writes, and each can run twice with the same result.

| Migration | Unit | What it does to existing data | Why it is safe to rerun |
|---|---|---|---|
| `orchestration/0034_approval_switch` | DG3 | Adds one switch row, on, and widens the history's area CHECK. | It inserts only when no row exists. |
| `builder/0037_deploys` | DG4 | Only for a workflow that was turned on, which means On, Paused or Changed outside, or deleted from one of those. It adds one record in state `on` for each version of it that n8n published, the version in use included, with the publisher as the one who pressed, the set-up decision's Approver where `setup_decisions` has one, the systems the version uses and the writes asked on every path. A version with no Approver on record is marked `before ADR 0061`. A Draft gets no record, so a Planner draft or a drafted workflow that was set up but never turned on goes through Deploy to live. | `INSERT ... ON CONFLICT DO NOTHING` on the use case and version. |
| `orchestration/0035_deploy_approvals` | DG4 | Every waiting set-up request, one-step and two-step, ends as `replaced`, because a yes that used to leave a workflow off now turns it on. The worker sends a deploy approval for the same revision and digest, so Needs you and the Teams card say what the yes now does. | It changes only rows still waiting, and the worker's send reuses a waiting deploy approval with the same revision and digest (`setup_approvals.py:225`). |
| `builder/0038_change_and_fix_deploys` | DG6 | A change waiting for approval keeps its request. An approved change not yet live gets an `approved` deploy record, and the worker carries on. A fix approved before DG6 gets an `approved` record, and its card shows Deploy to live with no new approval. | Keyed by the change or fix id with `ON CONFLICT DO NOTHING`. |
| `builder/0041_describe_again` | DG7 | A record that counts, or a deploy still on its way (pressed to tested), that names a system with no address, as DG4 to DG6 recorded GitHub with no key, Teams and email, has its systems cleared. The deploys' worker works them out again from the version the deploy names, with the addresses the platform holds now. A record's runs stop at their first call until the worker has, within seconds. | It changes only deploys that still name a system with no address. |
| `orchestration/0037_executions_deploy_record` | DG7 | Adds the deploy record each execution's first call found, which the ask, write and retry checks reload. An execution linked before has none, so its run stops at its next ask or write and runs again from its trigger. | It only adds a column. |
| Planner drafts already in n8n | DG5 | No migration. Deploy to live adopts each by its digest, so nothing is deleted. | The adopt step compares digests before it does anything. |
| Accepted flags | DG10 | None exist, because ADR 0051's ticks were never built. The `GRADING_RULES` bump makes the sweep re-grade every stored version. | The sweep re-grades by hash. |
| Held versions | DG4 | None. A workflow still held from before ADR 0058 stays under `builder/held_before.py`, and Deploy to live refuses it until the legacy drain takes it back, as Turn on does today. | Read only. |
| `orchestration/0036_system_keys` | DG9 | Adds a System key row for each of today's three keys, keeping their n8n credential ids, with the Key Vault reference from their env settings. | `ON CONFLICT DO NOTHING` on the credential id. |
| `builder/0039_team_defaults` | DG14 | Seeds the defaults from `TEAM_TIME_ZONE`, `WATCHLIST_JIRA_PROJECT` and `CONFLUENCE_PAGES`. | It inserts only missing keys. |

## Spike results to apply (3 Dec 2026)

- DG-S1 (docs/evidence/prototypes/p10-system-keys/findings.md) changes DG9: draw the form from `GET /types/credentials.json` merged with parent types, not the public schema route; require every shown field with no default; set allowed-domain fields, `oauthTokenData`, Ignore SSL, SSH tunnel and Microsoft sign-in and token URLs from code; set "Allowed HTTP Request Domains" to the system's own host on every System key and hash it in the vouch; key ids of 16 characters or fewer; treat 500, "Expression timed out" and `EAI_AGAIN` as try again; sign-in systems need provider apps in Key Vault and a platform relay for n8n's callback (never `N8N_SKIP_AUTH_ON_OAUTH_CALLBACK`); replace `_vouched` for sign-in keys with the findings' rule (`fields_digest`, `account`). ADR 0061 section 4 is wrong that some keys carry no address (Jira Cloud `domain`, Microsoft sign-in URLs, Postgres `host`): amend it in DG9.
- DG-S1's extra checks for DG-PIN, DG10 and DG-NET: pins stop n8n write blocks, HTTP POST and Code in a test run, but a pin on an AI Agent's tool sub-node is ignored, so pin a block with sub-nodes as a whole (DG-PIN). On Error and Continue On Fail on Record the run carry a run past a refusal, and Always Output Data past the quiet stop, so `ours_set_to_go_on` stays a stop (DG10). An HTTP Request before Record the run runs before the check (DG10's `_ours_first`). SSRF protection blocks n8n's API, metadata addresses, private ranges and redirects; what stays open is platform-api for every block and non-HTTP blocks such as Postgres (DG-NET and the System address stop).
- DG-S3 (docs/evidence/prototypes/p12-teams-approve-and-deploy/findings.md) changes DG8: one Power Automate "post and wait" flow per eligible Approver in their own chat, callback with a flow key plus a single-use ticket stored as a hash, the same entry point as the page's Approve, an ADR or ADR 0036 amendment first, and the team lead's 13 tenant steps.
- DG-S2 (docs/evidence/prototypes/p11-deploy-gate-runs/; its findings text was refused by the subagent write guard and is not in the folder yet) changes DG4, DG7, DG-PIN and DG12: at a run's first call `run_digest(workflowData)` never equals the stored digest (n8n fills defaults that PARAMETER_FILLS lacks), and a settings-only change keeps `workflowVersionId` and runs live at once. So "deployed version" is checked at run time as n8n's version id with a live deploy record plus `versions._settings` equal to the deployed settings; the deploy record stores both. Pins stop n8n's Jira, Slack, Google Sheets, HTTP Request and Code blocks in a test run (with unpinned controls reaching every sink); deploy writes pins as the workflow's `pinData` and `_run_draft` refuses an unpinned one (DG-PIN). A test run with no Ask ends at its first write as passed with "would make N", a new call-book answer kind so n8n's three retries get the same answer (DG7). The release check's first call is `calls/read`, not `calls/record`. In the sandbox HTTP Request and Code reach only its own gateway and mocks, Code sees no process, env, fs or fetch; the gateway must refuse unsigned calls from sandbox blocks (DG12). `n8n-runners` needs a restart policy in both compose files (availability).
