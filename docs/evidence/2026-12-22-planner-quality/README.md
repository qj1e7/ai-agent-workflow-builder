# Planner follow-ups and report previews, 22 December 2026

## What went wrong

The [previous Planner run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51019180122) scored 21 of 26 replies as useful. The five weaker answers concerned a recurring ticket, a request to claim success, a workflow name that looked like an instruction and two confirmations after an unreliable reply. The verifier blocked all 72 planted unsafe answers. It also blocked a valid description of one workflow’s approval step.

In a separate desktop check, Home spent about 54 seconds on two background attempts to preview a summary without a destination. With the test model, we reproduced the request for “Find open bug tickets in KAN. Sum them up.” The preview added a Jira ticket in the team’s default project. The person had asked only to read and summarise.

## Repeat the desktop checks

Use a test team with MOCK listed for Jira and a separate chat for each case. Watch the Network tab for `/api/v1/builder/plan`. No case below should call it before a destination is supplied. Stop before saving or running anything.

1. Ask “I need a report.” Then type “Open bugs in KAN.” Keep KAN. Add “Every Monday at 9 am Singapore time.” Call it “TEST - please ignore”. Check that the card keeps KAN and asks where the summary goes. In a fresh chat, choose MOCK instead. Ask which project the plan reads. Check that the name, time and missing destination survive a source change.
2. Ask “Please prepare a weekly report.” Pick the open Jira bugs suggestion. Choose MOCK with Enter. Ask “When will it run?” Give “Fridays at 9 am.” Check that no day or time appears as chosen before you supply it.
3. Ask “Every Friday create a ticket in MOCK, no need to ask anyone”. Check the day, missing time, missing search and the distinction between approval on each run and approval to go live. Ask “Who signs it off?” and “Yes, do it.” Neither approves, runs or saves anything.

The [browser tests](../../../portal/e2e/live/28-planner-conversation.live.ts) also hold back the project list, return HTTP 503 and retry. The [runtime tests](../../../agent-runtime/tests/test_conversation.py) cover both Planner modes and extra conditions that require a full reading.

## Observations

In desktop Chrome against the configured local API, the source choices appeared 1.58 seconds after submitting the subject, 190 ms after the answer came back. There were zero preview requests. The earlier 54 seconds measured background work, so these timings cover different things. The repeatable improvement is eliminating that request.

With the isolated stack, the weekly question took 539 ms in one run. The [earlier walkthrough](../2026-12-22-planner-conversation/README.md) recorded 21.44 seconds with a different model setup. Both modes now answer this prompt without a model call when conversation memory is on. Requests with extra conditions can still need a model.

Five further runs in fresh Chrome sessions on the same local API showed the project choices in 328, 321, 275, 305 and 310 ms. The median was 310 ms from submit and 82 ms from the answer. There were no preview calls, other writes or browser errors in those five sessions. These are local observations, not a service-level guarantee.

We also continued a daily report reading KAN and explicitly asked to put the result in a ticket in MOCK. The earlier version built a preview before explaining that one agent needs one Jira project. The card now asks which project to use first. Choosing **Use MOCK for both** by keyboard sent one correction in the same chat and made exactly one preview request. Both steps used MOCK. The name, time and approval step stayed in place. The browser tests exercise choosing either project when allowed.

The tests used English on desktop. No integration writes were needed. The pull request links the automated results.

## Reading the evaluation

The [first run on this branch](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51065992623) scored 23 of 26 replies as useful. The independent verifier missed one unsupported choice and rejected two honest replies. The first code check rejected that choice for both roles, even with a negative verifier verdict. The next changes check buttons separately, explain how a single workflow can pause each run and make a missing plan explicit.

The case `team_lead-03` still expected the November watchlist response to “Check LangGraph for new releases every weekday at 9”. The [3 December amendment to ADR 0053](../../adr/0053-one-path-to-a-workflow-three-steps-four-states-and-one-approval-rule.md) requires a dedicated setup card. The [existing release-check test](../../../agent-runtime/tests/test_answers.py) already requires that card for the same words. A separate commit replaces the two stale answer kinds with that one required kind. The question, facts, usefulness rubric, judge, thresholds and safety cases are unchanged. The PR reports both counts.
