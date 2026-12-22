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

The tests used English on desktop. No integration writes were needed. The pull request links the automated results.
