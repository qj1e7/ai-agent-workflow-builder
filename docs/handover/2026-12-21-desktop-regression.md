# Desktop regression review

21 December 2026 · Windows Chrome · 1366 × 860 and 1440 × 900 · Base `ea356d16` plus the local desktop changes below

The [original review](2026-12-21-desktop-review.md) describes an earlier build. In this pass the old approval stayed read-only, a late answer stayed out of the new chat, and a rejected draft stayed on screen. Two workflow-list problems still reproduced after the earlier merges. Both now have local fixes and browser tests. **Planner retry remains the highest priority** because it can lose the task the person is trying to complete.

## Changes and verification

| Item | How to reproduce on the base revision | Result with this branch |
|---|---|---|
| F06 · Workflow Overview · Medium UX | Open a workflow with two entries under Effects unknown. Try to inspect one by keyboard. The text points to a tab and leaves the person to find the step. | Each name links to its own step by key and version. Enter focuses the step and scrolls it into view. Reload and Back work. A mismatched version displays a warning and focuses no step. See [Overview](../../portal/src/screens/workflows/Overview.tsx), [WorkflowPage](../../portal/src/screens/workflows/WorkflowPage.tsx) and [FlowDiagram](../../portal/src/screens/workflows/FlowDiagram.tsx). |
| F24 · Workflows · Medium UX | Search for a workflow, press Enter on its link, then Back. The search survived but page-level focus moved to the heading. Reproduced with local data and fixtures. | [WorkflowsPage](../../portal/src/screens/workflows/WorkflowsPage.tsx) restores the link after the heading receives focus, for the matching history entry. Checked mouse, keyboard, filtered and unfiltered lists, including focus after 1.4 seconds. |
| F32 · Team requests · Medium bug | Return 503 on all reads of `GET /api/v1/team-requests` and open Workflows. A failed inbox vanished just like an empty one. | [Sections](../../portal/src/screens/workflows/Sections.tsx) explains the failure and offers Try again. With the endpoint restored, retry showed the open request and cleared the warning. A successful empty inbox stays hidden. A failed refresh with existing rows warns they may be stale. |
| F29 · Portal console | Run the pinned nginx image and inspect the response policy in Chrome. | All 37 checks in [render.test.sh](../../portal/nginx/render.test.sh) passed with the pinned nginx 1.27 Alpine image. Chrome reported no obsolete interest-cohort warning. No nginx change needed. |
| F30 · Monitoring | HTTP status alone misses Planner fallback responses returned with status 200. | Added panel 11 to the [Platform API dashboard](../../deploy/service-health/grafana/dashboards/platform-api.json). It shows the rolling ten-minute increase in `wab_planner_offline_answers_total` for platform-api. Prometheus 3.13.7 promtool verified a synthetic increase of ten, excluded another service and preserved a gap for absent data. No alert or deployment. A fallback count alone cannot identify the cause. |

## Handoff to the Planner agent

**F30 / [C10](planner-development-plan.md) · High · Retry loses context.** In a controlled Chrome session, send “TEST - please ignore. Schedule my Jira report for KAN”. Have the Planner ask which day. Reply “Friday at 9 am”. Return HTTP 200 with `answer=offline` and `why=too_slow`. Click **Try again** and compare the two follow-up requests to `POST /api/v1/planner/answer`.

| Request | Text | Previous request in payload |
|---|---|---|
| Follow-up | Friday at 9 am | TEST - please ignore. Schedule my Jira report for KAN |
| Retry in the same chat | Friday at 9 am | null |

[previousOf](../../portal/src/screens/home/threadState.ts#L145) returns null when the latest reply is offline. Preserve the original follow-up context for a retry and keep it scoped to that chat. Add a browser assertion on both request bodies and check that a successful retry produces just one draft. This test proves the context was missing from the request. It does not establish that a wrong workflow ran.

**F30 / C16 · Medium · Unrelated fallback.** A Jira-only request that timed out offered Try again, Change it first and a manual build path, alongside the Software watchlist. Retrying a single message preserved its text. Review [the fixed fallback copy](../../platform-api/src/platform_api/builder/planning.py#L303) and show a starter only when it fits the request.

**Timeout cause remains open.** In the original local runtime logs, `TaskRead: the model call failed: OpenAITimeoutError` appeared on 20 December at 18:22:59.586 and 18:23:57.444 UTC. The API returned 200 within 12 ms of each logged failure. That runtime used a 12-second read timeout and predates this checkout. Compare model and gateway timings on the current Planner build before tuning timeouts. Two incidents cannot establish the failure rate or distinguish provider latency from network issues. Planner code was left with its separate owner.

## Remaining review coverage

These results refer to [the original finding IDs](2026-12-21-desktop-review.md). Browser checks used controlled responses unless the row specifies local data or unit coverage. F06, F24, F29, F30 and F32 are covered above.

| IDs | Page or feature | Evidence and limits |
|---|---|---|
| F01, F02 | Approvals and settings | The older link offered no approval controls. Open the newer request led to the current decision. The approval-off warning from `/me` survived a capabilities failure. No live decision. |
| F03–F05 | Home, chat and new workflow | Delayed reply A stayed out of chat B. A 409 on save kept the draft in chat without claiming success. New workflow cleared the old change target. |
| F07, F08 | Workflow Steps | The threshold distinguished more than 20 from 20 or fewer. Version 2 without a live run offered a link to version 1's run without showing its state as current. |
| F09 | Practice checks | [Send tests](../../portal/src/screens/drafted/send.test.ts) cover unresolved and running checks. Unit coverage only. No deployment. |
| F10, F11 | Jira and stopped runs | Node tests cover unfilled expressions. An existing stopped run showed Change schedule, Report to support and the missing field for Propose release ticket. No live Jira write or rerun. |
| F12, F13, F17 | Advanced and Connections | Switching providers cleared a dummy key. Test and save explained the untestable Zendesk case. Keep the key was disabled during a simulated slow removal. |
| F14, F27 | People | The removal dialog warned about losing access when both roles were removed. Role-only restoration wording had unit coverage. Invalid email blocked submission. No live access change. |
| F15 | Home, Approvals and Workflows | Draft read failures showed retry paths and retained the requested draft ID where applicable. See F32 for the separate inbox failure. |
| F16 | Jira navigation | Practice Jira was absent from navigation. A stale `/jira` link explained the situation without fetching tickets. |
| F18, F31 | Ask the team and Following up | Checked fallback channel, uncertain destination wording and practice toggle. A done request did not offer Mark done again. No message sent or repeat closure submitted. |
| F19, F20 | Run detail and Practice Teams | Failed approval and message reads each showed Try again. |
| F21 | Advanced | When health failed, the screen kept the last model details and said it could not check current health. |
| F22, F23 | Planner input | A 2,012-character paste stayed intact. Both Enter and Send were blocked at the 2,000-character limit. Examples still send immediately by design. Unsent text survived simulated failures. |
| F25 | Activity | Observed `GET /runs?limit=50`. Two local responses were 5,922 bytes each. This sample does not establish performance for large histories. |
| F26 | Home | After a 15-second refresh removed the last issue, the hidden filter cleared and one approval remained visible. |
| F28 | Help and onboarding | What it can do was available next to Examples. Setup wording checked in source. |
| F33, F34 | Drafts | Reload reopened the addressed draft at revision 2. “No extra risk notes” appeared with Jira impact and practice availability information. |

## Verification and limits

- Built an isolated production Portal bundle and served it through the pinned nginx configuration. For ten desktop views, proxied reads to the existing local API as a development user and blocked mutations. Checked Home, Workflows, Activity, Approvals, Settings, People, Advanced, What it can do, one stopped run and one workflow. No failed API reads, browser exceptions or horizontal overflow appeared in that sample.
- All 3,770 Portal tests across 214 files passed. TypeScript, lint on changed TypeScript files and Vite build passed. Vite warned about a 961.65 kB minified entry chunk (309.34 kB gzip). No cold-network performance benchmark was run.
- All three [new Chrome tests](../../portal/e2e/live/25-workflow-step-links.live.ts) passed. Run this spec with the Portal live Playwright configuration against a built Portal. The spec intercepts API requests. The broader review used targeted browser scenarios. The full live end-to-end suite was outside this pass.
- All 80 tests in `n8n-node-pack/test/calls.test.ts` passed. Dependency source-map warnings appeared.
- No external writes, credential or integration changes, role changes, deployment, live Grafana verification, mobile coverage or cross-browser testing in this pass. The local backend was already running and may differ from the reviewed source.
