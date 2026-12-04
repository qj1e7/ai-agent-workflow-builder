# n8n 2.42.6: where its retry picks up after a cancel, a wait or a crash

Spike, 4 Dec 2026, for the walk 5 safety review (M1 and minor 1). One throwaway `n8nio/n8n:2.42.6` container with no volume, removed after. `probe.py` drives every case: `python3 -I probe.py setup`, then `slow`, `wait`, `waithook` and `crash`. Each step's record from `GET /api/v1/executions/{id}?includeData=true` is trimmed into a `*.trim.json`, and each `*-compare.json` sets the retry's block start times beside the original's. Every workflow saves its progress (`saveExecutionProgress: true`), as the platform's layout does.

The workflow is Webhook, then Set "First", then Code "Slow" (20 seconds) or a Wait node, then Set "After".

| Case | Status | `lastNodeExecuted` | Head of the saved stack | Error's block | Retry |
|---|---|---|---|---|---|
| Stopped while "Slow" ran (`q2`, `q3`) | canceled | First | Slow | none | Accepted. Picks up at Slow, keeps Webhook and First as they ran |
| Stopped while a Wait waited 5 minutes (`q4`) | canceled | Wait | Wait | none | Accepted. Runs Wait as if its time had passed and goes on at once |
| Stopped while a Wait waited for its resume URL (`q4b`) | canceled | Wait | Wait | none | Accepted. Goes on past the Wait with nobody calling the resume URL |
| n8n killed while "Slow" ran (`q5`) | crashed | Slow | Slow | none | Accepted. Runs Slow again, keeps Webhook and First |

What the platform takes from it:

- n8n's own retry picks up at the head of the saved stack (`data.executionData.nodeExecutionStack[0]`) for a cancelled or crashed execution. `lastNodeExecuted` can name the block before it.
- A retry of an execution stopped while a block waited runs on past that block with no answer. Ask an Approver waits the same way, so the platform never carries such a run on with n8n's retry: it starts again from its trigger, or is refused at the write step.
- Every record held `workflowData` with all its blocks.
