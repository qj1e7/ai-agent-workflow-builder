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

## Our Ask an Approver block and n8n's own Retry

Second spike, 4 Dec 2026, for the W7c safety review (M2 and minor 3). One throwaway `n8nio/n8n:2.42.6` container with no volume, ports on 127.0.0.1 only, removed after. The node pack is built from `n8n-node-pack/src` and mounted read only at `/opt/wab/n8n-nodes-wab` with `N8N_CUSTOM_EXTENSIONS`, where `deploy/n8n/Dockerfile` puts it. `stub.mjs` runs in the same container and stands in for the platform's node routes: `calls/ask` answers waiting with a request id, and it logs every call it gets (`stub.log.jsonl`). The wake is signed as the platform signs it, with the container's own `WAB_NODE_KEY`.

The workflow is Webhook, then Ask an Approver (one Approver). Its No answer exit goes to "Post after No answer", its Yes exit to Code "Slow after Yes" (10 seconds) then "Post after Yes", and its No exit to "Post after No". Each Post is n8n's own HTTP Request, standing in for one of n8n's blocks that changes something. It posts to the stub, so the stub's log shows which ran. The Retry is the one in n8n's executions list, `POST /rest/executions/{id}/retry` signed in, with `loadWorkflow` false ("Retry with original workflow") and true ("Retry with currently saved workflow").

`python3 -I probe.py ask-yes`, then `ask-cancel`, `ask-retry-waiting`, `ask-crash`, `ask-wake-crash 0,2,5,10,25,50,100` and `ask-wake-crash 20,25,30 no`. Each case's `*-verdict.json` says which exit the Ask left by, which blocks after it ran, and what the stub heard from each execution. `stack-heads.json` shows the head of each saved stack and the wait marks.

| Case | The original after | n8n's Retry | The retry left the Ask by | Ran after the Ask | Did the retry call the platform |
|---|---|---|---|---|---|
| Control: a signed yes wakes it (`q6`) | success | not pressed | Yes | Slow after Yes, Post after Yes | not pressed |
| Stopped while it waits, Retry with original workflow (`q7`) | canceled | accepted | No answer | Post after No answer | no |
| The same, Retry with currently saved workflow (`q7b`) | canceled | accepted | No answer | Post after No answer | no |
| Retry pressed while it still waits (`q8`) | still waiting | accepted | No answer | Post after No answer | no |
| n8n killed while it waits (`q9`) | still waiting after the restart, not crashed | accepted | No answer | Post after No answer | no |
| The same original, then woken with a signed yes (`q9`) | success | | Yes | Slow after Yes, Post after Yes | |
| n8n killed 0 to 10 ms after a yes wake was sent (`q10`) | still waiting: the wake never reached n8n | not pressed | | | |
| n8n killed 25 ms after a yes wake (`q10-25ms`) | crashed, stack head the Ask with no tries left | accepted | Yes, the wake's decision | Slow after Yes, Post after Yes | no |
| n8n killed 50 or 100 ms after a yes wake (`q10-50ms`, `q10-100ms`) | crashed at Slow after Yes, the Ask's try left by Yes | accepted, picks up at Slow | kept as it ran, Yes | Slow after Yes, Post after Yes | no |
| n8n killed 20, 25 or 30 ms after a no wake (`q11`) | crashed, stack head the Ask with no tries left | accepted | No, the wake's decision | Post after No | no |

Why, in n8n 2.42.6's own code. `putExecutionToWait` sets `waitTill` in the execution's saved run data as well as on the execution. A stop clears only the execution's (`stopDuringRun`), so the saved run data still says it waited (`stack-heads.json`, `q7-stopped`). A retry runs that saved run data. `WorkflowExecute.handleWaitingState` sees the `waitTill`, marks the head of the stack, the Ask, as disabled and drops its waiting try. A disabled block runs no code of its own: `handleDisabledNode` passes its first input to its first exit. Our first exit is No answer. A wake does the same marking but first puts the decision's items on the Ask's exits and sets `forwardAllOutputs` (`webhook-helpers.js`, `prepareExecutionData`). n8n saves that with the progress, so after a crash in that moment the record's stack head holds the decision, and a retry passes it on as it was decided (`q10-25ms-after-restart`, `q11-no-25ms-after-restart`).

What the platform takes from it:

- n8n's Retry never leaves our Ask by Yes without the platform's decision. Stopped, still waiting, or after a crash while it waits, it leaves by output 0, No answer. That is why output 0 is No answer.
- On that path n8n never runs the block's code and never calls the platform. The stub heard nothing from any retry. So no check inside the Ask block can guard it.
- The No answer exit then runs with nobody having decided no answer. A Retry of an execution that still waits leaves the original waiting, so the Approver's yes can still carry the original on by Yes. Both branches then run (`q9`).
- After a crash between a wake and the Ask finishing, the Ask has no tries in the record, so it no longer reads as waiting. Its stack head holds the decision the platform sent, and n8n's retry passes on exactly that decision, Yes or No. So carrying such a run on with n8n's retry takes the platform's own decision.
- Nothing the platform says sends anyone to n8n's Retry or to stop a run in n8n.
