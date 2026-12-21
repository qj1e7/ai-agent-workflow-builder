# Planner baseline against the 18 acceptance scenarios, 21 Dec 2026

Where a row says "Fixed since", the change is on branch `feat/planner-conversation`, and `docs/handover/planner-development-progress.md` gives the result for every scenario. The counts below are the baseline's.

Step 1 of `docs/handover/planner-development-plan.md` asks for a baseline before any change: what the Planner and the chat do today in each of the scenarios C01 to C18. This is that baseline, taken on main at `ea356d16` with fakes and a fixed clock. It covers behavior only. Timings with a real model are not in it yet (see the last section).

**Result.** Of 73 checks, 37 hold today and 36 fail as the scenarios expect. Every failing check is marked as an expected failure that states the required result, so it turns red as "passed unexpectedly" once the behavior is built, and then becomes an ordinary test. The approval check found two gaps, both fixed in #646.

## How to run it

- Runtime: `uv run pytest tests/test_planner_scenarios.py -rx` in `agent-runtime`. Every test runs in `rules` and `ai_led` mode through `/v1/planner/answer`, with the model's reading scripted.
- API: `uv run pytest tests/test_planner_scenarios.py -rx` in `platform-api`.
- Portal: `npx vitest run src/screens/home/scenarios.test.tsx` in `portal`. The tests go through the real `ChatProvider` with a fake platform.

| Suite | Holds today | Expected failures |
|---|---|---|
| Runtime | 21 | 18 |
| API | 9 | 7 |
| Portal | 7 | 11 |

**With the task state on.** The first slice of ADR 0083 is behind `PLANNER_TASK_STATE`, which is off by default. The runtime scenarios now run with it on: 32 hold and 7 are expected failures (C06, C07 and C17). In the API, C10's card check holds, and a new check shows the drafter gets the whole composed request. With the setting off, every answer is as at the baseline.

## Each scenario today

| ID | Holds today | Fails today |
|---|---|---|
| C01 | No draft and no write for a question, in both modes. With the task state on, rules mode answers what it can do and crosses nothing. | With the task state off, rules mode crosses the question as a ticket search it can't run. |
| C02 | With the task state on, in both modes: the card runs only by hand, in KAN, with the Ask an Approver step, and keeps "Ask before creating it" and "Never post to Teams" as constraints, never crossed. The Teams one notes that the step's notice goes to Teams. "Call it Weekly review." renames the card and keeps the rest, and nothing is drafted from those three words. | With the task state off, as at the baseline: "Manual only" is not read as by hand, the two constraints are crossed as can'ts, and "Call it Weekly review." is read alone. |
| C03 | With the task state on, in both modes: code composes each correction into the whole request, so the card runs on Fridays at 9 am Singapore time, then on Mondays at 9 am Singapore time, and keeps the open bugs in KAN. Nothing is crossed. | With the task state off, as at the baseline: rules mode reads each correction alone, and AI-led joins keep both schedules, cross the time zone and lose the project after a can't. |
| C04 | Fixed since: code in the Portal tells a question from a change. "Who would approve this?" and "Does that create a ticket now?" go to the Planner's read-only question lane with the draft and the approval control in its facts. No revision is made, and the draft stays open for a change. | |
| C05 | "Make it 10 am instead" changes only the hour, and no workflow is guessed. | A drafted workflow is never a target for a chat edit, so this holds only for saved workflows. |
| C06 | Fixed since: code answers "Change the other one." with the workflows to tap and their stable ids. The Portal sends those ids back, and "The second one." binds to the second one shown by its id, whatever order the facts list them in. It names that one alone and asks what to change. | |
| C07 | Nothing runs or writes. Fixed since: in both modes, code reads it before any model call as a request to explain the workflow in focus, which shows what it would do, and ticks both parts. | |
| C08 | The word rule answers before any model call, and "yes" afterwards changes nothing in either mode. Fixed since: platform-api never drafts from a yes alone, even when the runtime misreads it, and a test proves no approval, deploy, run or change to the approval control follows. | |
| C09 | The fax part is crossed and the rest is kept apart. Nothing reads as done. Fixed since: the drafted workflow, read again, names the part left out, and its card says so. | |
| C10 | Try again sends the same words in the same chat. Fixed since: an offline answer is passed over, so Try again carries the task and the question it answers, also after a second failure, and a Chrome spec checks the request bodies. A card that answers the retried follow-up offers to draft the whole request the runtime composed, never the follow-up alone. | |
| C11 | Within 2 minutes, a retry finds the draft it made. Fixed since: every Planner request carries an Idempotency-Key that a resend of the same words reuses, so a retry after any delay finds the one draft. A lost answer says it may have gone through and offers to send again to check. | |
| C12 | A late Planner answer or failure for chat A stays in chat A. Fixed since: every change result names its chat, so a late change, refusal or revision card for chat A never lands in chat B. | |
| C13 | A stale edit overwrites nothing, and the typed change stays in the box. Fixed since: the 409 names the newest revision, the chat shows its card before the target moves, and a change carries an Idempotency-Key. | |
| C14 | See below. | Fixed in #646. |
| C15 | A draft made while acting as Carol stays Carol's. A late answer lands only with the person who asked. A trace can't be flagged by another person. Fixed since: a draft's answer that lands after the switch is kept for the identity that pressed. | |
| C16 | A timeout says so each time, keeps the words and starts nothing. Fixed since: a slow or failed read offers no starter, says nothing was saved, started or sent, and leads with Change it first on a second failure. | |
| C17 | "Why did it stop?" shows the stopped run, and nothing runs. Fixed since: "Help me fix that." right after it stays with that run, whose card shows the failed step and the next step to press, and platform-api never drafts from those words. | |
| C18 | A card Teams took and one it refused read differently. Fixed since: a post that timed out, and may have gone, reads as not confirmed, apart from a refusal, and the box names who reads a request before it is saved. | |

## The approval check

The plan asks that the approval page and the decision endpoint agree on the exact request and version, with stale links, two approval steps and changed eligibility. Any mismatch blocks a release.

- **Fixed in #646.** Home's approval rows, the approval cards and the side panel opened the run, which shows its newest request, so a row could open a request other than the one it named. They now open the request by its id. Separately, a yes to any open request of a run could carry the run on, even one the run was not waiting on. Only the request the run waits on can move it now.
- **Holds.** A stale link shows that request and can decide nothing else. The run decision binds the request, step and digest. Two Approvers decide one after the other. Roles are read again when the decision is sent, for runs and deploys alike. A new test covers the deploy case.
- **Same request, different step.** A deploy yes lands on whichever step is open when it is sent. It is the same request and the same version, so this is not a mismatch.

## Faults found on the way

These are outside the scenarios' wording, and each needs its own fix:

- "Never post to Teams" is read as a request to post in Teams. It is crossed as "I can't post in Teams channels yet", marked for the drafter, and the whole request goes to the workflow drafter, which could add a Teams post. Fixed with the task state on.
- "Ask before creating it" is crossed as "I can't do this yet", while the same card says it asks before it writes. Fixed with the task state on.
- "Could this make a Jira ticket when I ask?" gets "I can't search by this yet" in rules mode, even with a reading of what it can do. Fixed with the task state on.
- The AI-led Planner can't join a follow-up to a card with a crossed part, because that answer is a can't, and a can't is not joinable. With the task state on, a follow-up to a can't that held a task is composed.
- After a 409 on a chat change, the line under the box says "A newer revision is below." when nothing is below.
- Three change routes answer 409, but their OpenAPI entries list no 409, so the Portal has no type for that body.
- The `/planner/answer` route's description says nothing is saved, though for an Operator it starts and saves a drafted workflow.
- From reading the code only: a change still waiting when the person switches Act as may write person A's draft into person B's cache. Fixed since, and now proved by a test: the answer to a press on a draft, a change, a fix or a deploy is kept for the identity that pressed.

## Tests that hold today's behavior in place

When the fixes land, these existing tests change with them:

- `portal/src/screens/home/threadState.test.ts:42` expects no turn before after an offline answer (C10).
- `portal/src/screens/home/AnswerCards.test.tsx:672` expects the Software watchlist starter after a timeout (C16).

## Not measured yet

- **Time with a real model.** Time to the first useful answer, time to a finished draft, retries, and stage timings in Langfuse by request id. These need the gateway key on an isolated stack. The eval already scores an offline answer as a failed answer.
- **The comparison of the two modes.** That is step 4 of the plan, under ADR 0049, decision 6.
