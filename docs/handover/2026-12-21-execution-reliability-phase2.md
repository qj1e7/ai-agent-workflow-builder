# Phase 2 · Execution reliability

21 December 2026 · Based on `main` at `9e8999db` · [Original audit](2026-12-21-execution-reliability-audit.md)

In the audit, losing Jira’s reply and missing a single search result produced four tickets for three approved actions. Replaying that case now produces A, B and C exactly once in both practice Jira flavors. When Jira cannot verify B, the batch stays stopped before C.

## How to recover a stopped write

1. Open **Review the Jira ticket** from Home or open the original run in Activity. Read the confirmed, unconfirmed and unattempted counts. The stopped action identifies the Jira label. See the [desktop warning](../evidence/2026-12-21-execution-reliability/recovery.png).
2. Allow 25 seconds after the lost answer for the first attempt’s claim to expire. As an Operator, choose **Check Jira**. The platform looks up the saved action and its original destination. It leaves both the run and the write record unchanged.
3. When a [verified key appears](../evidence/2026-12-21-execution-reliability/verified.png), check the ticket. **Continue run** resumes through the existing retry and approval checks. The connector validates the existing ticket again before continuing with any remaining approved actions. Other workflow steps can still repeat according to n8n’s retry plan. Read any warning about them first.
4. If the check fails or finds nothing, wait for indexing and check again. If uncertainty persists, leave the run stopped. Give support the run ID, original site, project, time and label. A Jira administrator should check the original account’s history, permissions and matching tickets. An empty search alone cannot establish that the write never arrived.
5. If a person can establish that the request never reached Jira, document that evidence and arrange a separately authorized correction for only the outstanding work. There is no automatic reset or force-create button. Keep the original record. Starting the whole workflow again can repeat work or reuse the same subject key.

## What changed

| Finding | Behavior and code |
|---|---|
| ER1 · Jira duplicates | [Connector](../../platform-api/src/platform_api/orchestration/jira.py) and [REST adapter](../../platform-api/src/platform_api/orchestration/jira_rest.py) retain an unresolved key across retries and restarts. Recovery searches twice on a miss, half a second apart within the existing deadline. One unique match must pass the project, label, account, creation time, title and competing write checks. Multiple results, incomplete pages and failed lookups cannot trigger another create. A known pre-send failure or a definite rejection permits a fresh attempt under the normal retry policy. |
| ER2 · Misleading write outcome | [Gateway](../../platform-api/src/platform_api/orchestration/write_actions.py) keeps the failed action’s position in the saved proposal. The [Operator endpoint](../../platform-api/src/platform_api/orchestration/http.py) accepts only the run ID. It rejects a changed target and returns a key only after verification. The [run page](../../portal/src/screens/run/Outcome.tsx), [Home](../../portal/src/screens/home/home.ts), activity, troubleshooter and n8n distinguish unconfirmed work from work never attempted. |
| ER3 · Lost Teams replies | [Teams sender](../../platform-api/src/platform_api/orchestration/teams_posts.py), [run outbox](../../platform-api/src/platform_api/orchestration/service.py) and [deploy jobs](../../platform-api/src/platform_api/orchestration/deploy_approvals.py) stop resending a card after an ambiguous reply, including 408 or 5xx. Check the channel before sharing the original link. A connection failure before sending or an explicit rejection still follows the retry policy. Decisions and expiry rules are unchanged. A process crash after acceptance but before recording the outcome can still cause a duplicate after the lease expires. |
| ER4 · Cloud coverage | The [workflow](../../.github/workflows/jira-contract.yml) labels a missing project and records the reason for skipped checks. It searches the previous 12 completed runs for a sandbox job whose actual test step succeeded or failed. If it finds none, it says so and links the [recorded evidence](../evidence/jira-contract/README.md). A scheduled settings check can still finish green while Cloud is skipped. |

## Verification

The groups below overlap. The counts describe separate runs and should not be added together.

| Check | Result |
|---|---|
| [Audit replay](../evidence/2026-12-21-execution-reliability/replay_checks.py) | 8 passed. Four partial batches produced three tickets each. The mock Teams flow accepted one request in each case, including when every response was lost. The read-only lookup returned the one existing ticket. |
| Platform API | 1,750 passed in the broader run. The subsequent Jira, status, run, contract and monitoring selection passed 1,332. Each selection skipped 51 live sandbox cases and two cases specific to another Jira flavor. |
| Safety | 1,019 invariant tests passed. A later run of 882 checks passed for action logging, key destinations, known writes and test runs that must make no changes. |
| Portal | 3,773 passed across 214 files on the final run. Four scans of Portal wording hit the default five-second limit during concurrent builds. All passed with a 30-second CLI limit. The repository timeout is unchanged. |
| n8n pack | 169 passed in the Node 26 Linux build environment. A Windows-only launcher and path separator failure required running the original tests in Linux. |
| Desktop Chrome | The production Portal bundle used stopped-run responses from the API harness, with intercepted requests. A simulated 503, empty result and verified key made three GETs and zero retries. Continue sent one request, stayed busy and displayed the delayed 503. |
| Jira contract reporting | All nine job tests and the repository’s pinned actionlint passed. The tests used fake GitHub history and a local stub suite. |
| Full stack | All eight API invariants passed with a linked simulation n8n and local practice systems. The first run without simulation passed seven and skipped the linked case. |
| Static checks | Python type checking, all seven import rules, Ruff, changed Portal and n8n lint checks and the production Portal build passed. Vite retained its bundle-size warning. |

The Windows test harness used separate loopback ports because port 8000 was occupied. In the disposable checkout only, the simulation launcher used an empty file in place of `/dev/null`, the installed Python executable and a separate Docker project. The first linked run used custom image tags and passed all eight API checks. The isolation checker rejected those tags. I restored the repository’s simulation Compose file in the test copy, rebuilt its images with the required `:sim` tags and reran isolation on both linked stacks. Static checks and all 60 address probes passed. The original application stack kept running.

These checks used temporary databases, practice services and isolated Docker projects. They establish behavior under injected faults. Live Jira Cloud latency, real Teams delivery and the GitHub-hosted workflow were not exercised. No integration credentials or settings changed. No database migration is required. The new result values and status endpoint are documented in [the contracts](../../contracts/README.md).
