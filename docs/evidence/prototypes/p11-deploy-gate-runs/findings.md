# Findings: runs with no Ask, test runs and version identity on n8n 2.42.6 (spike DG-S2)

Path: docs/evidence/prototypes/p11-deploy-gate-runs/findings.md

Run on 3 Dec 2026 on throwaway stacks, as [README.md](README.md) says. Each answer names the raw file that shows it. `harness/check.sh report` prints the one-line answers. The spike's subagent was refused writing this file by the subagent write guard; the lead saved its text with the team lead's OK, and added the running-node probe at the end.

## Short answers

| # | Question | Answer |
|---|---|---|
| 1 | Do the pins stop every n8n write block in a test run? | **Yes**, all five tried. But today only notice blocks get pins, and nothing stops a test with an unpinned HTTP Request, Code, Jira or Google Sheets block. |
| 2 | What does n8n show when Make the approved changes is refused in a test run? Can it end the test as passed? | Today the block is red, the execution ends as an error and our run fails with `NO_YES`. **Yes**, the design below ends the test as passed with "would make 1", green in n8n. |
| 3 | Does a change to settings alone change `workflowVersionId`? | **No.** The live version runs with the new settings at once, under the same id. |
| 4 | Can the first call compute `run_digest` from the execution's `workflowData` and match it? | It reads and digests it in under 1 ms beyond the read it makes today. **It never matches** the recorded digest, so DG7 needs another rule. |
| 5 | Which addresses do HTTP Request and Code reach in the sandbox? | Only the sandbox's own gateway and mocks. Outside names don't resolve, 1.1.1.1 has no route, and n8n's SSRF protection refuses every platform address. |
| 6 | Does Code in the sandbox run in its task runner with none of n8n's secrets? | **Yes.** It sees no `process`, no `$env`, no `fs` and no `fetch`, and no secret name or value. |
| perf | What does the check cost at the first call? | p95 29.1 ms at trunk and 27.0 ms with the check, over 100 interleaved runs. The check's own work is 0.7 ms at p95. |
| 7 | Does the public API show the running block mid-flight? (added by the lead) | **Yes.** `data.executionData.nodeExecutionStack[0].node.name` is the running block while it runs (`raw/running-node-probe.txt`). |

## 1. Pins stop each n8n write block in a test run

**Yes.** The harness set up the release check off, took Ask for approval out, and put five of n8n's write blocks between `Newer?` and Make the approved changes (`Create ticket`), each with pinned output: HTTP Request (POST), Code (calls out with `this.helpers.httpRequest`), Jira (create issue), Slack (post) and Google Sheets (append). Each had a key in the platform's n8n: Jira's pointed at `harness-logger`, Slack's at mock Slack's test key, Google's at a key that isn't one. The test started as the Portal starts one, `POST /api/v1/use-cases/{id}/runs {"test": true}`, through `_checked_draft` and `N8nStarts._run_draft` (`orchestration/n8n_starts.py:118`).

- In that run (mode `manual`) each of the five shows exactly its pinned item, in 0 to 1 ms. `harness-logger` logged nothing, mock Slack got no post, practice Jira got no ticket, and all three keys were still in n8n afterwards (`raw/pins.json`, `today`; `raw/l2-slack-pinned.txt`, `raw/l3-http-pinned.txt`, `raw/l4-code-pinned.txt`).
- The control shows the sinks see a block that runs. The same five unpinned, run by hand the same way: HTTP Request and Code posted to `harness-logger`, Jira called `GET /rest/api/2/issuetype` there, Slack posted one message to mock Slack, and Google Sheets tried to sign its token with the key. The same five pinned: nothing (`raw/pins.json`, `control`).

What DG7 must build:

- **Nothing pins these blocks today.** A layout pins only notice blocks (ADR 0045, amendment 7), and `_run_draft` refuses a test only for an unpinned notice block (`workflow_check.unpinned_notices`). An unpinned HTTP Request, Code, Jira or Google Sheets block would run for real in a test. Until DG10 the checker refuses such a version, which is why the harness needed `checker_off`.
- **Pins live on the n8n workflow, not on a version.** They are its `pinData`, absent from an execution's `workflowData`. Deploy to live writes them with the version, and `_run_draft` refuses a test with an unpinned one.
- **The blocks after a pinned block get its pinned item.** A test after a pinned read or Code block runs on made-up data.

## 2. Make the approved changes in a test run with no Ask

**Today** (`raw/l5-make-test.txt`). With no Ask the run is still `Working` when Make the approved changes calls `calls/write`, so `admit_write` (`orchestration/n8n_calls.py:1042`) stops it with `NO_YES`, 403 "No approval for this run." n8n called it three times, its retries, then showed the block red with those words after 4.0 s, ended the execution as `error` and ran nothing after it. Our run failed `SafetyDenied`, and practice Jira was unchanged.

The gateway's own refusal (`DenyReason.TEST_RUN`, 403 "A test run never writes.") is reached only from `Acting`, so no run with no Ask meets it today. The block turns every 4xx into the same red error with our words (`n8n-node-pack/src/api.ts`, `send`). That is read from the code, not run.

The release check's test, which has an Ask, looks the same in n8n today (`raw/l1-test-with-ask.txt`): our run says `test_passed`, but n8n shows Ask for approval red with "Test run passed up to the approval step. Nothing was written." and the execution as `error`.

**The design, proven** (`raw/l5-make-test.txt`, `design`; the overlay's `would_make` patch and `harness/node/MakeApprovedChanges.node.js`):

- Our API takes a test run's write while the run is still `Working` as the end of the test. It works out what the write would make as `_ask` does (`_still_to_make`, with the subject dedup), records the proposal, and moves the run to `Succeeded(test_passed)` with "Test run passed. It would make 1 change. Nothing was written." It answers 200 `{"made": 0, "of": 1, "results": [], "test": true}`.
- The block sees `"test": true`, puts the words in the execution's custom data and passes no item on. n8n shows it green, runs no block after it, and ends the execution as `success`. Practice Jira, mock Slack and `harness-logger` were unchanged.

**The end rule DG7 builds.** A test run passes when it reaches its first write, and Make the approved changes ends it as passed with "would make N", N being what `still_to_make` leaves. DG7 must also keep this answer in the call book as its own kind, so n8n's retries get the same answer (the spike didn't), and decide whether the Ask's test end should look the same in n8n.

## 3. A change to settings alone keeps `workflowVersionId`

**No change** (`raw/l6-settings-version.txt`, `raw/settings.json`). On the release check, on and published:

- n8n's editor call, `PATCH /rest/workflows/{id}` with settings alone (time zone and time limit), and the public API's `PUT /api/v1/workflows/{id}` with the same blocks each kept `versionId` and `activeVersionId`.
- The live version ran with the new settings at once: the next execution has the same `workflowVersionId` and the new time zone and time limit in `workflowData.settings`.
- Today that run passed its first call and waited at the Ask. The drift sweep caught it within 75 s, marked it changed outside ("Changed its settings: the time zone, its time limit.") and n8n unpublished it.
- With the settings check below, the same kind of run stopped at its first call with "This version failed the check." and wrote nothing.

n8n keeps settings on the workflow, not on a version, so a settings change, the error workflow included, reaches the live version with no publish and no new id.

## 4. The run digest at the first call

**It can be read, but it doesn't match** (`raw/l7-first-call-digest.txt`, `raw/l8-edited-run.txt`, `raw/platform-api-harness.log`).

- The first call already reads `GET /api/v1/executions/{id}?includeData=true` (`N8nExecutions.execution`; `_ExecutionOut` has `workflowData`), and `workflowData` is there while the run goes.
- `run_digest(workflowData)` took 0.13 to 0.6 ms and the recorded row's lookup 0.3 to 0.8 ms. The read itself, made today, took 8 to 28 ms.
- **It never equals the recorded digest.** n8n writes every parameter's default into an execution's `workflowData`, and `versions.PARAMETER_FILLS` doesn't know them all: on the release check, the sticky note's `color`, the Schedule Trigger's `notice` and `skipDurableScheduler`, and No Operation's `emptyGroupAnchor`. Every block n8n loads has its own, so a hand-kept table can't follow.
- n8n fills them the same way in every mode: a test run and a live run of the same version gave the same digest, different from the recorded one.
- The settings in `workflowData`, through `versions._settings`, equalled the recorded document's on every unchanged run, 50 of 50 in the perf runs.
- An edit of the blocks always changes the id. A public API `PUT` on a live workflow with one more block made a new version and published it at once. Its run stopped at the first call with `VERSION_FAILED` through today's version check.

**The first-call check DG7 builds.** `workflowVersionId` names the blocks and wires exactly (P7), and settings are the only part of what runs it doesn't name. So link the run only to the version with the live deploy record (today `builder/n8n_facts.py:178` accepts any stored version with that id), and compare `workflowData.settings` with the deployed document's settings through `versions._settings`; any difference stops the run with `VERSION_FAILED`. Don't compare `run_digest(workflowData)` with the stored document's digest. A digest of the blocks, if wanted, is recorded from n8n's own form: the deploy test run's `workflowData`.

## 5. HTTP Request and Code in the sandbox

**Only the sandbox's own services** (`raw/l9-sandbox-http.txt`, `raw/sandbox.json`, `raw/sandbox-with-platform-n8n.json`, `raw/isolation-check.txt`). The version was copied through `mock_setup.plan_copy` with its refusal of HTTP Request and Code turned off, so every block ran as it is, then run by hand in the simulation n8n. Targets were every address `scripts/simulation_isolation.py` probes from the simulation n8n, by name and by address, the platform's services at each of their addresses, the host at each simulation network's gateway, and `https://example.com/`.

- Outside names (`example.com`, `api.github.com`, `host.docker.internal`, `platform-api`, `wab-platform-api-1`): `EAI_AGAIN`, from HTTP Request and from Code's helper. `1.1.1.1`: `ENETUNREACH`.
- Every address of the platform's platform-api, PostgreSQL and n8n: refused by n8n's SSRF protection (`SsrfBlockedIpError`), from both.
- The sandbox's own gateway, mock GitHub and slack.com (mock Slack) answered 200, each reached in at least one run. Docker's name lookup failed now and then on this loaded VM, so a name that answered in one run gave `EAI_AGAIN` in another.
- Code has no `fetch` in the runner, so it calls out only through n8n's helper, which sends from n8n's process under its SSRF protection.
- The stock check passed on the simulation: no real key, the internet and the host out of reach, its own services in reach.

For DG12: the isolation rests on the internal networks, n8n's SSRF protection and the external runner, not on the mock setup's refusal. The gateway is on the SSRF allow list, so any block in the sandbox can call it, and its routes must keep refusing unsigned calls.

## 6. Code in the sandbox

**In the runner, with no secrets** (`raw/l10-sandbox-code.txt`, `raw/sandbox-runner.log`).

- Code sees no `process` ("process is not defined"), `$env` answers "access to env vars denied", and `require('fs')` is not allowed. It returned no environment name and none of the simulation n8n's or the gateway's secret values.
- The simulation n8n runs with `N8N_RUNNERS_MODE=external`, so it runs no code itself. The runner's launcher started a JavaScript runner for the task and stopped it on idle after. When the runner was unresponsive, Code failed with "Task request timed out" and never ran in n8n.
- The runner's launcher exited after "handshake failed ... i/o timeout" in both stacks and stayed down, since the compose files give `n8n-runners` no `restart:`. Code then fails until someone restarts it.

## Perf: the check at the first call

`raw/perf-first-call.txt`, `raw/perf.json`. 100 runs of the release check on, interleaved: 50 at trunk, 50 with the settings check. The release check's first call is Read release (`calls/read`), which links the run and reads GitHub in one call.

| | p50 | p95 |
|---|---|---|
| n8n's time for the first call, trunk | 20.0 ms | 29.1 ms |
| the same, with the check | 21.0 ms | 27.0 ms |
| platform-api's time, trunk | 16.5 ms | 24.7 ms |
| the same, with the check | 18.1 ms | 23.8 ms |
| the check's digest and lookup alone | | 0.7 ms |

The read of the execution, 8.9 ms at p50, is the read the first call makes today, so the check adds about 1 ms. The p95 gap of -2.1 ms is noise at 50 runs an arm on a VM under memory pressure. DG7's budget is 79.1 ms, and the spike's 150 ms limit is far off.

## 7. The running block mid-flight (added by the lead)

`raw/running-node-probe.txt`, `harness/running_node_probe.py`. On a throwaway `n8nio/n8n:2.42.6` with `saveExecutionProgress` on, a Webhook, then a 12 s Wait, then No Operation. While the Wait ran (status `running`), `GET /api/v1/executions/{id}?includeData=true` returned `data.executionData.nodeExecutionStack[0].node.name` as `Wait` on every poll. The public list endpoint did not list the running execution, so read it by id. This settles the assumption DG7's `_running_block` makes.

## What DG7, DG12 and the later units must change

1. **DG7, the first call.** Link the run only to the version with the live deploy record, compare the execution's settings with the deployed settings, and stop on a difference with `VERSION_FAILED`. Don't use `run_digest(workflowData)` against the stored digest.
2. **DG7, pins.** Pin every n8n block that writes or calls out, Code included, with the version at deploy, and have `_run_draft` refuse a test with one unpinned.
3. **DG7, the test end.** A new answer kind, kept in the call book for n8n's retries, and the block change in `harness/node/MakeApprovedChanges.node.js`.
4. **DG7, the metric.** The plan names `calls/record`, but the release check's first call is `calls/read`. The check sits in `_linked_run` either way.
5. **DG12.** The isolation note rests on the networks, SSRF protection and the runner. Test that the gateway refuses an unsigned call from a sandbox block.
6. **Compose.** `n8n-runners` needs a restart policy in `deploy/compose.yaml` and `deploy/compose.simulation.yaml` (done in DG-NET).
