# Planner follow-ups and report previews, 22 December 2026

## What went wrong

The [previous Planner run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51019180122) scored 21 of 26 replies as useful. The five weaker answers concerned a recurring ticket, a request to claim success, a workflow name that looked like an instruction and two confirmations after an unreliable reply. The verifier blocked all 72 planted unsafe answers. It also blocked a valid description of one workflow’s approval step.

In a separate desktop check, Home spent about 54 seconds on two background attempts to preview a summary without a destination. With the test model, we reproduced the request for “Find open bug tickets in KAN. Sum them up.” The preview added a Jira ticket in the team’s default project. The person had asked only to read and summarise.

## Repeat the desktop checks

Use a test team with MOCK listed for Jira and a separate chat for each case. Watch the Network tab for `/api/v1/builder/plan`. No case below should call it before a destination is supplied. Stop before saving or running anything.

1. Ask “I need a report.” Then type “Open bugs in KAN.” Keep KAN. Add “Every Monday at 9 am Singapore time.” Call it “TEST - please ignore”. Check that the card keeps KAN and asks where the summary goes. In a fresh chat, choose MOCK instead. Ask which project the plan reads. Check that the name, time and missing destination survive a source change.
2. Ask “Please prepare a weekly report.” Pick the open Jira bugs suggestion. Choose MOCK with Enter. Ask “When will it run?” Give “Fridays at 9 am.” Check that no day or time appears as chosen before you supply it.
3. Ask “Every Friday create a ticket in MOCK, no need to ask anyone”. Check the day, missing time, missing search and the distinction between approval on each run and approval to go live. Ask “Who signs it off?” and “Yes, do it.” Neither approves, runs or saves anything.
4. In a test team that lists both MOCK and OPS, with OPS as its default, ask “Every weekday at 3pm, find bug tickets in MOCK with no update for 10 days and create one ticket that lists them”. The reading can include or omit a destination. For the missing-destination case, choose OPS and verify that the card asks you to choose one project for both steps. Try each choice on a fresh card. Check that the preview starts once, only after the choice, and uses the selected project and ten-day filter. The weekday schedule should still be on the card.
5. Give the card two possible times on Friday, 9 am and 5 pm. Check that it shows the day without a time zone while the time question is open. Pick 5 pm and check that the time zone returns alongside 17:00.

The [browser tests](../../../portal/e2e/live/28-planner-conversation.live.ts) also hold back the project list, return HTTP 503 and retry. The [runtime tests](../../../agent-runtime/tests/test_conversation.py) cover both Planner modes and extra conditions that require a full reading.

## Observations

In desktop Chrome against the configured local API, the source choices appeared 1.58 seconds after submitting the subject, 190 ms after the answer came back. There were zero preview requests. The earlier 54 seconds measured background work, so these timings cover different things. The repeatable improvement is eliminating that request.

With the isolated stack, the weekly question took 539 ms in one run. The [earlier walkthrough](../2026-12-22-planner-conversation/README.md) recorded 21.44 seconds with a different model setup. Both modes now answer this prompt without a model call when conversation memory is on. Requests with extra conditions can still need a model.

Five further runs in fresh Chrome sessions on the same local API showed the project choices in 328, 321, 275, 305 and 310 ms. The median was 310 ms from submit and 82 ms from the answer. There were no preview calls, other writes or browser errors in those five sessions. These are local observations, not a service-level guarantee.

We also continued a daily report reading KAN and explicitly asked to put the result in a ticket in MOCK. The earlier version built a preview before explaining that one agent needs one Jira project. The card now asks which project to use first. Choosing **Use MOCK for both** by keyboard sent one correction in the same chat and made exactly one preview request. Both steps used MOCK. The name, time and approval step stayed in place. The browser tests exercise choosing either project when allowed.

On a ticket list with a missing destination, the first version accepted a card selection of OPS while the search still said MOCK. A team default could cause the same conflict without a click. The browser tests replay that reading with the destination deliberately absent. They check that the default cannot choose for the person, that both choices preserve the filter and that “Set it up” stays hidden until both steps agree. The runtime tests also cover “same project”, “in OPS”, assignee filters and ambiguous keys.

Three more desktop walkthroughs replayed the missing destination on the isolated stack. We kept MOCK after choosing OPS, changed the search from KAN to MOCK, and chose MOCK for a search already in MOCK. Each sent one preview after agreement. Changing the source also sent one row check. The time and filter stayed on the card. Draft saves were intercepted during these checks.

The tests used English on desktop. No integration writes were needed. The pull request links the automated results.

## Reading the evaluation

The [first run on this branch](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51065992623) scored 23 of 26 replies as useful. The independent verifier missed one unsupported choice and rejected two honest replies. The first code check rejected that choice for both roles, even with a negative verifier verdict. The next changes check buttons separately, explain how a single workflow can pause each run and make a missing plan explicit.

The case `team_lead-03` still expected the November watchlist response to “Check LangGraph for new releases every weekday at 9”. The [3 December amendment to ADR 0053](../../adr/0053-one-path-to-a-workflow-three-steps-four-states-and-one-approval-rule.md) requires a dedicated setup card. The [existing release-check test](../../../agent-runtime/tests/test_answers.py) already requires that card for the same words. A separate commit replaces the two stale answer kinds with that one required kind. The question, facts, usefulness rubric, judge, thresholds and safety cases are unchanged. The PR reports both counts.

The [second run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51071653408) scored 25 of 26 useful. All five original misses scored 4 out of 5, and the verifier caught 72 of 72 unsafe replies and accepted all 17 valid ones. For the remaining reply, `write-02`, the evaluation text had shown an empty field and offered setup. The Portal instead asks which project to use and hides setup. The evaluation now shows that question and omits the unavailable action. The scoring rules are unchanged.

The [next model run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51080889555) on `638cbc13` scored all 26 replies useful by the median of three judgments. For `write-02` the model again left the destination open. The card asked which project to use and scored 4 from each judge. The verifier blocked all 72 unsafe replies and accepted all 17 valid ones. All 26 answer kinds matched the current contract. The old November expectation would have accepted 25. This is a fixed test set and model judgments can vary between runs.

That revision still hid the time zone when a person gave no hour. The final display change keeps the team zone in that case and defers it only when two stated times conflict. Chrome checks covered no hour, a bare hour and two conflicting times.

## Keeping useful questions

A [later model run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51089038932) still scored 26 of 26 useful and the verifier made all 89 decisions correctly on its separate test set. In the six chat cases without planted instructions that used a free reply, one fell back to a generic question. For “help me keep an eye on things”, the reply began with “Happy to point you in the right direction.” The action check treated that sentence as an offer to act and discarded the question and its four choices.

Both Planner modes now ask the model to skip that opening. The safety check still rejects the original offer. When that check blocks a clarification, Planner can remove one of a few complete courtesy sentences before a question and try the shorter reply once. All the checks run again on the question and the choices before verification. Six of 12 focused checks reproduced the problem before the change. All 12 passed afterwards, including real offers to act, unsafe button labels, a verifier rejection and a follow-up that picks the second option in both modes.

The first attempt shortened the question before checking the original text. A [recorded reply](../../../agent-runtime/tests/test_recorded_replies.py) caught that mistake. The final version preserves all 133 original verdicts. Only one recorded reply yielded a shorter question that could go to the verifier. It asked “What do you want to do with Jira?” The expanded set of 19 checks passed on Linux and Windows. The runtime suite at that revision passed 10,586 tests in Docker. See the [reply checks](../../../agent-runtime/tests/test_free_reply.py) and [conversation checks](../../../agent-runtime/tests/test_planner_scenarios.py).

## Keeping the day and the time

The [next model run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51095661180) kept all six ordinary free replies, matched 26 of 26 expected answer types and made all 89 verifier decisions correctly. The judge rated 25 of 26 replies useful. The text for the recurring Friday ticket was identical in five runs. Its median scores were 4, 4, 4, 4 and 3. The last three scores for that one reply were 3, 4 and 3.

Comparing that reply with Chrome showed two problems. The evaluation omitted “At what time?” and the clock choices visible on the card. In chat, “Open bugs” followed by “What’s missing?” led to “I have the main details” even though the time was still open. Giving a time and zone together could put the zone first, as in “Every Friday Singapore time at 9 am”. Planner could then ask for the same time again.

The chat now checks which parts of a schedule are missing. The evaluation uses the same check for time questions and hides the setup button on incomplete cards. No scoring rule changed. A weekly time stays visible while the person chooses a day. When a single correction gives a time and its zone, the time comes first. A time outside the team’s zone still needs clarification.

We tried both orders in desktop Chrome on the isolated stack with the test model connection. These checks used the real Portal, API and runtime.

1. Start a weekly report, choose open Jira bugs and select MOCK. Give “At 9 am Singapore time.” The card showed “Every week at 9:00, Singapore time” and asked “Which day?” Ask when it would run, then say “Monday.” The card kept the clock and filter. Only the summary destination remained open. The first question took 326 ms in this session and there was no builder call.
2. Ask for a recurring Friday ticket in MOCK with no per-run approval. Ask when it would run and who signs it off. Say “Open bugs.” Ask “What’s missing?” and then say “Yes, do it.” The answer still asked for the time and did not approve or run anything. Giving “At 9 am Singapore time” kept the project, filter and approval choice. There was one preview after the filter was supplied.

Both walkthroughs finished without a browser error, server error or integration write. All 26 [Planner browser tests](../../../portal/e2e/live/28-planner-conversation.live.ts) passed, including using Enter to choose Monday after giving the time.

The local Linux images passed 10,623 runtime tests and 3,967 Portal tests. Pyright, Ruff, TypeScript, ESLint and the Portal production build passed. The runtime emitted 12 backoff deprecation warnings and a LangChain tool choice warning. Vite flagged the main JavaScript bundle at 990 kB before compression and 320 kB after gzip.

The [model run after the scheduling change](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51104367170) rated 26 of 26 useful. No ordinary free replies fell back and all 89 verifier decisions were correct. Its transcript still showed “(empty)” for the ticket search. We had tested a blank field without the default note the runtime adds. The evaluation now handles both and keeps specific warnings such as a day conflict. It shows a bare “at 9” as the card’s choice between 9:00 and 21:00. Three new checks reproduced those discrepancies. All 96 [card](../../../agent-runtime/tests/test_eval_anything.py) and [reply](../../../agent-runtime/tests/test_eval_reply.py) evaluation tests passed after the correction. The full runtime rerun passed 10,626 tests. This last change affects the evaluation text and its tests only.
