# Phase 1 · Workflow execution reliability audit

21 December 2026 · Reviewed `main` at `9e8999db` · Windows, Python 3.14.5, PostgreSQL 17, desktop Chrome

> These findings describe the original revision. See the [Phase 2 fixes, verification and recovery instructions](2026-12-21-execution-reliability-phase2.md) for the current behavior.

**Fix Jira recovery first.** A lost reply can leave a completed action outside the platform’s record. In a practice run the Portal said “0 of 1 made” although Jira held a ticket. In a separate three-action test, Retry completed successfully with **four tickets for three actions** when a single search missed the earlier ticket. A recorded approval limits the requested work, so silently doing that work twice is a serious reliability problem.

This audit used temporary PostgreSQL databases, the real platform services in a test harness, practice Jira, simulated n8n and Teams endpoints, and the production Portal bundle with intercepted API responses. No live customer data, credentials, integration settings, approvals or deployed workflows changed. No Planner changes. The findings establish reproducible failure modes. Their frequency on live systems remains unknown.

## Ranked findings

| ID | Severity | Finding | First change to make |
|---|---|---|---|
| ER1 | High | A later retry can duplicate a Jira ticket after a lost create reply and a single empty label lookup. | Keep the write unresolved until the platform can verify its outcome. |
| ER2 | High | The failed run reports an uncertain change as unmade. The troubleshooter assures the Operator that Retry avoids a duplicate. | Put the uncertainty and the safe next action above Retry. Enforce the same rule in the API. |
| ER3 | Medium | Approval notifications can be accepted multiple times. After all responses are lost, the app says the post failed. | Distinguish unconfirmed delivery from rejection and avoid encouraging another blind send. |
| ER4 | Medium | GitHub shows a successful Jira contract workflow when the Cloud suite did not run. | Display the last actual sandbox result and the skip reason separately. Keep the project opt-in. |

### ER1 · Lost Jira reply during a batch

1. Authorize three creates, A, B and C. Return the first key normally. Let practice Jira persist B, then drop the create reply. The gateway stops before C.
2. Retry immediately. The connector’s active claim blocks a second create. This safeguard worked.
3. Retry after the 25-second hold. In the control, search returns B. In the failure case, hide B for just the first label search, as can happen while indexing. The Cloud case waits 26 seconds. The other cases advance only the test claim timestamp.
4. Compare the approved actions, recorded results and actual tickets.

| Point in time | Gateway result | Practice Jira |
|---|---|---|
| First stop | 1 of 3 made. B and C both have status `not_made` with different detail. | A, B |
| Immediate retry | Held. No extra ticket. | A, B |
| Later retry, label visible | 3 of 3, success | A, B, C |
| Later retry, first lookup empty | 3 of 3, success | A, B, **B**, C |

Both practice Cloud and Data Center reproduced the last row. The lookup miss was injected deliberately. This confirms the behavior under that condition, without measuring the indexing delay of either vendor service.

[WriteGateway](../../platform-api/src/platform_api/orchestration/write_actions.py#L584) serializes attempts and reuses completed records. [JiraWriteConnector](../../platform-api/src/platform_api/orchestration/jira.py#L409) holds an unanswered create, then [searches once and falls through to create on a miss](../../platform-api/src/platform_api/orchestration/jira.py#L437). [ADR 0035](../adr/0035-reach-jira-through-one-rest-adapter-and-let-the-practice-jira-speak-jiras-api.md) documents this residual risk. The [existing lost-answer test](../../platform-api/tests/test_jira_contract.py#L650) covers a visible result after the hold.

**Phase 2 acceptance.** Retry safe reads with a bounded wait. If no trustworthy match appears, keep B unresolved and C pending. A lookup miss alone cannot prove the first write failed. Reuse a validated match and continue C exactly once. Keep account, project, title, time, write key and approval checks. Test concurrent retries, a process restart and the case where Jira never received B. Define how an authorized person resolves the last case without silently resending the change.

### ER2 · The Operator sees conflicting recovery advice

In the n8n test harness, an approved write created `MOCK-1` before the reply was lost. The write result said `not_made`. Run detail, troubleshooting and event endpoints all returned 200. In Chrome, the [stopped run](../evidence/2026-12-21-execution-reliability/stopped-run.png) showed “0 of 1 made” and said a retry finds the earlier ticket instead of making another one. Only [expanding Details](../evidence/2026-12-21-execution-reliability/details.png) revealed that the write might have reached Jira.

The starting points are [result mapping and failure summary](../../platform-api/src/platform_api/orchestration/n8n_calls.py#L2057), [retry advice](../../platform-api/src/platform_api/monitoring/troubleshooter.py#L925) and [the Portal’s collapsed details](../../portal/src/screens/run/Outcome.tsx#L105). The browser replay used the three captured API responses with supporting fixtures. A delayed 503 on Retry produced one POST, a disabled busy button and a visible error. The duplicate in ER1 was reproduced separately through the gateway.

**Suggested wording** for an unresolved create

> Jira may already have created this ticket. We haven’t received confirmation. Check Jira before trying again.

**Phase 2 acceptance.** Show confirmed, unconfirmed and unattempted actions separately. Offer a read-only status check and a way to identify the affected Jira record. Run detail, activity, troubleshooting and the retry endpoint must agree. A new run must not be presented as a safe workaround.

### ER3 · Approval cards with lost acknowledgements

The mock Teams flow accepted each request before the test discarded the HTTP response. The [approval sender](../../platform-api/src/platform_api/orchestration/teams_posts.py#L128) turns a missing answer into a dispatch failure. The [outbox](../../platform-api/src/platform_api/orchestration/service.py#L2349) retries at delays of 2, 5, 15, 30 and 60 seconds. The test advanced its clock between ticks.

| Responses lost | Requests accepted by the mock flow | Final approval delivery state |
|---|---|---|
| 0 | 1 | Sent |
| 1 | 2 | Sent |
| 6 | 6 | Failed, with an `approval_announce_failed` event |

[ADR 0036](../adr/0036-the-approval-request-goes-to-teams-as-an-adaptive-card-that-opens-our-approval-page.md) accepts duplicate cards for one approval. Counts here are webhook acceptances. They do not establish the number of cards displayed in Teams or any duplicate decision. The problem is certainty. After a timeout, the [event](../../platform-api/src/platform_api/orchestration/service.py#L2392) advises manual sharing and the [Portal](../../portal/src/screens/run/words.ts#L492) says “Couldn’t send to Teams”.

**Phase 2 acceptance.** Preserve retries for confirmed transient failures. Represent a missing response as “Delivery unconfirmed. Check the Teams channel before sharing this link.” Keep the original approval link and audit the attempts. Test a slow or lost acknowledgement separately from an explicit refusal. A workflow’s Tell step already handles an uncertain post differently and avoids a second send.

### ER4 · Jira Cloud coverage

The [21 December settings job](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50750051172/job/156604677028) logged “Nothing ran. The repository variable JIRA_CONTRACT_PROJECT names no project.” at 07:18:26 UTC. The [suite](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50750051172/job/156604758294) was skipped. This is [intentional for scheduled runs](../../.github/workflows/jira-contract.yml#L47). [Issue #341](https://github.com/qj1e7/ai-agent-workflow-builder/issues/341) records historical failures. The [last recorded Cloud evidence](../evidence/jira-contract/README.md) predates the practice fixes.

**Next verification.** Surface “Cloud not tested” in the summary and record the last actual result. Use a dedicated disposable project when one is designated. The existing suite creates 16 issues and moves three to Done, so this audit left the project setting untouched. A successful sandbox run would still need a separate lost-response test.

## Recovery paths that worked

| Path | Evidence from existing platform tests |
|---|---|
| Gateway writes | [Concurrent callers and partial batches](../../platform-api/tests/test_write_gateway.py) reuse completed keys and resume after a known failure. |
| Approval and target changes | [Write checks](../../platform-api/tests/test_n8n_write.py) cover declined, expired, cancelled and insufficient approvals. A [changed Jira destination](../../platform-api/tests/test_jira_target_switch.py#L157) blocks a retry to the new site. |
| n8n starts and retries | [Engine tests](../../platform-api/tests/test_n8n_engine.py#L426) cover a lost start response, a repeated Retry press and checking whether a native block could repeat a side effect. A retry can resume at a block or restart at the trigger. Never promise step-only recovery across all workflows. |
| Workflow notifications | [Tell tests](../../platform-api/tests/test_n8n_tell.py#L350) cover 5xx, interruption mid-post and replay. A second post was suppressed. This is separate from approval delivery. |
| Jira and Confluence | [Jira](../../platform-api/tests/test_jira_contract.py#L373) covers rate limits, retry limits, lost replies, concurrent writes and refusal. [Confluence](../../platform-api/tests/test_confluence.py#L237) distinguishes permission errors and unavailable reads. Native Confluence writes and recovery against a live site remain unverified. |

## Reproduce the audit

Existing suites on the reviewed commit had **1,037 passes, 51 skips and zero failures** in 26 selected test files. Of 51 skips, 49 required an external Jira sandbox and two were specific to another Jira flavor. No Cosmos or full-stack live test is counted. The [test selection and observed results](../evidence/2026-12-21-execution-reliability/results.txt) separate those tests from the additional experiments.

On the original revision two cases failed when B appeared twice. The [eight replay checks](../evidence/2026-12-21-execution-reliability/replay_checks.py) now enforce the Phase 2 outcomes. They cover four partial batches, three Teams responses and a stopped run with a read-only Jira check.

From `platform-api` with Docker running, use the locked dependencies and leave `PLATFORM_TEST_DATABASE_URL` unset. The script uses the repository’s disposable database fixture. It makes no calls to real Jira or Teams. It is outside normal test discovery.

```sh
uv run --frozen python -m pytest -q -s --tb=short -c pyproject.toml ../docs/evidence/2026-12-21-execution-reliability/replay_checks.py
```

On the Phase 2 branch the expected exit code is 0. Both late-search cases must produce one copy of B. The last case prints the temporary folder containing `case.json`. To inspect the desktop state, intercept the matching Portal run, events and troubleshoot GETs with those three responses. Open the returned run as an Operator and compare the default advice with Details. The recorded Chrome pass used a 1440 × 860 viewport and a delayed, simulated 503 on the retry endpoint.
