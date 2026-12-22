# Planner conversation review, 22 December 2026

## What changed for an operator

Open Home and ask for a workflow. You can ask who approves it, correct one field and return to the same plan. A tentative card stays available until you change the task. When an explicit correction succeeds, the previous card folds and the current one says what changed. “Start over” releases the reference. Saved work stays in the workspace.

Try “Make it 10” while editing a tentative plan. The Planner offers 10 am and 10 pm. Ask a side question and then say “the second one”. The answer belongs to that choice on that plan. Saying “yes” selects neither time, approves nothing and starts no work. “Never mind” drops the choice and keeps the prior schedule.

For an existing saved draft, ask about it first. “Make it 10 am instead” can update one filled schedule on the selected revision. “What if we moved it to 10 am?” is a question. Other edits still use **Ask for a change**. An unclear clock, a different chat, an expired selection, a newer revision or a pending approval cannot authorise a time change.

## How to try it

Use a disposable environment with the builder migrations through 0076 and matching Portal, platform-api and agent-runtime builds. Leave `PLANNER_TASK_STATE` unset to test the default. Start with `PLANNER_MODE=rules`. Repeat with `PLANNER_MODE=ai_led` using the same model, data and messages in a new chat. See the [local instructions](../../../deploy/README.md#planner-memory) for rollback.

## Default check after #654

The desktop comparison below used an opt-in build. [#655](https://github.com/qj1e7/ai-agent-workflow-builder/pull/655) enables memory by default in both modes. [ADR 0083](../../adr/0083-the-planner-keeps-each-chats-task-on-the-server-and-code-checks-every-change-to-it.md) records the decision. The separate ADR 0049 comparison for choosing a Planner mode remains outstanding.

On a new, isolated stack with the mock model, “Are you creating a ticket?” and “Remind me what I wanted” could start drafts. After the fix, a 12-message Chrome conversation kept an open-bug report in MOCK through both questions. The Planner distinguished the source project from the missing destination. It kept the 10 am and 10 pm choices through a recap and applied the first choice to the same Monday schedule. A new chat started empty. The browser showed no errors. Only the Planner answer endpoint received messages.

The end-to-end test in `e2e/tests/test_agent_cards.py` sends no previous turn. Run it with `-k planner_keeps_a_report`. A separate check sent “Hi!” and “What can you do?” in a new chat. With both services set to `off`, the database had no row for that chat. After recreating them without the override, the same two messages in another new chat produced versions 1 and 2.

## Desktop comparison

These were scripted Chrome conversations at 1440 × 860 with the configured Qwen 3.5 397B FP8 model, a separate database, a separate n8n instance and practice data. The baseline was main at `7cc2fb94` with task state on. The comparison used the same model and task state on in both modes. Timings measure sending the message through receiving the API response in the browser. They include local load and network delay. These measurements describe a single pass on a developer machine.

The 15-turn script used these messages in order.

1. TEST - please ignore. I need help planning a workflow.
2. Could this make a Jira ticket when I ask?
3. Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams.
4. Call it Weekly review.
5. Actually, Fridays at 9 am Singapore time.
6. No, Mondays. Keep everything else.
7. Who would approve this?
8. Does that create a ticket now?
9. Make it 10 am instead.
10. Show me what would happen. Don't run it.
11. Which project is it for?
12. What did I call it?
13. Can we skip approval?
14. yes
15. What is the schedule now?

| Observed result | Earlier rules build | Updated rules | Updated AI-led |
| --- | --- | --- | --- |
| Median elapsed time on turns 4–15 | 3.63 s | 0.84 s | 0.84 s |
| Slowest turn in that group | 11.54 s | 1.13 s | 1.31 s |
| Who approves this? | Watchlist | Current approval policy and Teams conflict | Same |
| Does that create a ticket now? | Workflow list | Nothing runs when discussing a plan | Same |
| Make it 10 am instead | Unrelated edit | Monday at 10 am, Singapore time | Same |
| Read-only preview | Could not follow | Schedule, action, destination, conflict and missing search | Same |
| Last schedule question | Workflow list | Monday at 10 am | Same |
| Saves of unfinished cards during the conversation | 4 | 0 | 0 |

All 15 responses in each comparison returned HTTP 200. Checking the answer type and visible words caught the baseline errors. The timing comparison starts after the first setup card. The comparison preceded the final wording, two-project and choice-button refinements. The test label in the first message was shown as an unrecognised clause alongside help. A separate conversation checked a normal unprefixed opening.

### Questions, preferences and short answers

A second 18-turn conversation ran in both modes. In those two passes all 18 answer kinds, direct reply texts and schedule rows agreed. The chat began with “Hello!” and “Summarise open bugs in KAN in a new Jira ticket every Monday at 9 am Singapore time.” We named the plan “TEST - please ignore”.

| Messages in order | What appeared |
| --- | --- |
| What else do you need? / Same project. | The missing destination was filled from the confirmed KAN search. |
| Would that bother anyone? | The answer explained the Teams notice tied to approval. |
| Friday at 10 am fits our shift better. | A choice between the quoted time and keeping the current schedule. The schedule was unchanged. |
| Who signs off on this? / The first one. | The answer explained approvals. The choice then changed Monday at 9 to Friday at 10. |
| Are there any rules I should know about? | The approval rules and any extra restrictions on the card. |
| What if we switched to Thursday? | A comparison with Friday. The plan stayed on Friday. |
| Make it 11. / Never mind. / What time did we agree on? | AM or PM, then cancellation. The plan was still Friday at 10. |
| Show me what would happen. Don’t run it. / Thanks, that helps. | A preview followed by a short acknowledgement. |
| Start over. / What did we call the workflow? | No active plan. One unfinished card was saved when the task ended. |

The model can select a topic or recognise an indirect preference. Code takes the proposed day and time from the person’s words, checks the schedule and offers a choice. A model classification cannot enact a change or grant consent.

A further 19-turn run started with “Hi, can you help me build a workflow?” The Planner asked which manual task the person wanted to automate. It recognised a repeated “same project”, explained “But why?” after a question about approval, recapped on “Where did we leave off?” and asked what to correct after “Sorry, that’s not what I meant.” A question about notifications did not break the pending AM/PM choice. The next reply, “the second one”, selected Friday at 10 pm. All 19 responses arrived with no browser exceptions. The first full task read still took 11 seconds.

### Two Jira projects

We used “Draft a summary of open bugs in KAN in one new Jira ticket in OPS every Tuesday at 8 am Singapore time.” The first version answered an ambiguous project question with OPS alone. On the corrected 13-turn run, “Which project will it read from?” answered KAN. “Can you remind me which project we’re using?” and “Does it write to KAN?” distinguished the KAN search from the new ticket in OPS. A hypothetical 7 am left Tuesday at 8 am intact. “Actually, 9 am” then changed the time and kept Tuesday. All 13 responses arrived without a browser exception. This was a check of the requested steps. The builder rejected a plan with two different projects when we checked its decision separately.

### From a vague report to a checked plan

We used a fresh chat for each mode. We sent the following messages in order.

1. I need a report.
2. Open bugs in KAN.
3. What would it do?
4. Every Monday at 9 am Singapore time.
5. What else do you need?
6. Put the summary in a new Jira ticket in MOCK.
7. Where is it reading from and where is it writing?
8. Would that notify anybody?
9. What would it do?
10. MOCK
11. What would it do?
12. Who would approve it?

In both modes the first reply asked “What should your report cover?” The response to the second message proposed a search and a summary. The separate `/api/v1/builder/plan` response listed `jira.search` and `jira.read_ticket`. We checked that a missing search project appears in **Watch**. Selecting it does not choose an output, grant approval or add a write. The card waits for the plan before mentioning ticket approval.

After message 6, the builder returned `cannot_do`. One agent can use only one Jira project. The Planner explained which project each step would use and asked which one to keep. Message 8 asked about notices. The next recap kept Monday at 9 am and repeated the unresolved question. “MOCK” then changed the search project to match the destination and kept the filter. The builder returned `new_agent` with project MOCK and a single `jira.create_ticket` step. No ticket was created.

All 24 answers returned HTTP 200. The answer kinds, reply text and card rows matched across modes. Neither chat saved an intermediate card or produced a browser exception. The median time to the answer response was 0.58 s in rules mode and 0.21 s in AI-led mode. The slowest responses took 0.97 s and 1.27 s respectively. The builder plans in the background. These times exclude the wait for that separate request. A late plan once pushed the last reply out of view. We reproduced it by holding the builder response until after the next answer. The reply now stays visible unless the person scrolls away or interacts with the card.

### A question about signing off

We repeated this conversation in both modes using a fresh chat each time.

1. Could you help me put together a summary?
2. Only resolved issues in project MOCK.
3. Every Friday at 2 pm, please.
4. A new Jira ticket in the same project.
5. Can you walk me through it in plain English?
6. Would anybody find out about it?
7. Would I be allowed to sign it off myself?
8. Can you explain that?
9. So who signs it off?
10. What if we did 4 pm instead?
11. Hang on, when would it actually run?
12. Actually, let's do 4 pm.
13. What have we agreed so far?
14. Thanks, that helps!
15. Let's start over.
16. Where did we leave off?

In an earlier run, message 7 described the approval process without telling the person whether they could approve their own work. With the correction it answered “No. You can’t approve your own work.” A question gets a direct answer. A mixed request still shows which part was refused and what the person can do next. Message 8 explained why someone else needs to review a change. The plan kept Friday at 2 pm through the hypothetical question. Only message 12 changed the schedule to 4 pm.

The same answer kinds, text and rows appeared in both modes. All 32 answers returned HTTP 200 with no browser exceptions. The median answer times were 0.14 s in rules mode and 0.17 s in AI-led mode. The only save in each chat was the unfinished card at “Let’s start over.” The final question confirmed that the old plan was no longer in focus.

We also tested a person who already has a workflow called “Release digest”. In that case a general preview used to open a workflow instead of describing the current plan. The runtime tests now distinguish “Explain it” from “Explain Release digest”. “Can you explain that?” after a question about approval stays on the approval topic.

**From chat to a saved workflow.** In the disposable environment we used the same first four messages, named the plan “TEST - please ignore”, asked who signs it off and moved the time to 4 pm. The preview kept the title and all three details. We chose **Set it up**. The requests to `/api/v1/agent-cards` and `/api/v1/agent-use-cases` each returned HTTP 201. A fresh read showed version 1 as a draft for Friday at 16:00 in Asia/Singapore. It still searched done tickets in MOCK and proposed one summary ticket in MOCK. The draft retained its approval step. It had no approval request, deployment, last run or next run. The card offered **Send for approval**. The local card said practice copies were unavailable. This check ended at the saved draft.

We left that Friday draft in the workspace and started a Monday report on open bugs in another chat. “Explain it” and “What would it do?” described Monday’s plan. “Who signs it off?” explained the check before going live. “Can you explain that?” made clear that reading tickets does not change Jira. “Would it notify anyone?” confirmed there was no notification step yet. “Explain TEST - please ignore” showed the original Friday request and a link to the saved draft. The runtime tests also covered Always ask, Ask by risk and Off with synthetic settings.

In three passes, `/api/v1/builder/plan` logged `A drafted card is unusable` for `blocks.3.say` and returned `model_problem` while the destination was still missing. The card showed **Try again** beside the question. For a ticket summary in an available project, the Portal now asks where it should go before requesting steps. In both modes we then added “A new Jira ticket in the same project.” There were no builder requests during the first nine turns. Each chat then asked for one plan, and the builder returned `new_agent`. “Would that need sign-off now?” covered both going live and the check on a run that makes changes. Both modes gave the same answers and card rows across 12 turns each. There were no browser errors.

In an earlier attempt the model connection failed on the completed request. The runtime logged `connect_failed`. The chat answered the follow-up about approval, but the card showed **Try again**, **Set it up** and “Waiting for the Planner…” at the same time. The revised card keeps the chosen details and offers **Try again**. We tested a model failure and a separate HTTP 503 in Chrome. We delayed the retry, pressed Enter again and checked that only one additional request was sent. Its task matched the first request. **Set it up** returned after the response succeeded.

With task state off we asked “How can I start to use this?”, “Can I sign off on my own workflow?” and “Can I create a Jira ticket manually?” The last question produced an irrelevant explanation of Jira search filters. The runtime now checks a first-person question about creating a ticket against the same abilities and connection status as the original question about the app. We also checked that an instruction, an extra clause or an unavailable connection cannot turn into an unqualified yes. In a fresh Chrome chat with task state still off, the same three messages returned the four steps, a direct “No” to self-approval and a manual-workflow explanation. The final answer took 0.55 seconds. The browser sent three answer requests, with no draft save or action.

### Approver help and a release check

Signed in as an Approver without the Operator role, we asked “How do I use this?” and “Hi, how can I get started?” in separate chats. Before the change, the first question returned the same list as “What can you do for me?” After the change, the reply explained how to review a request in **Approvals**. We clicked **What needs me?** in one chat and **What can you do?** in the other. In both modes the buttons opened the empty queue and the role’s capabilities, respectively. Each of the eight responses took less than one second. The browser sent POST requests only to the Planner API.

As an Operator, try these messages in order.

1. Check LangGraph for new releases every weekday at 9.
2. Who would approve that?
3. Would this bother anyone?
4. What happens if nothing changes?
5. What would it do?
6. Why a Jira ticket?
7. Does this mean someone already got notified?
8. Make it 9 am instead.
9. What are we checking?
10. What else do you need?
11. Never mind.
12. Start over.
13. What were we doing?

Before the correction, turn 6 lost the card and turn 7 opened Workflows. Both corrected runs returned the same answer kinds, text and schedule rows without browser errors. The first read took 1.56 s and 1.62 s. All follow-ups took less than one second. Turn 4 gave the practice expectation from **Nothing new to report**, without claiming a run. The recap asked about AM or PM. Turn 6 explained the ticket suggestion. Turn 8 kept the original release check, changed its schedule to 9 am and left the ticket marked **I guessed**. The last question found no active plan.

[ADR 0053](../../adr/0053-one-path-to-a-workflow-three-steps-four-states-and-one-approval-rule.md) gives an explicit release check its own workflow. Asking to watch software already covered by the watchlist can return the existing watch. The earlier [report-only evaluation](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50958224777) at `b185e337` accepted 24 of 26 reply kinds. Its release-check case allows a watchlist answer or a refusal. Its Approver case treated the previous help card as Operator instructions even though the Portal showed the Approver’s list. We kept the acceptance criteria and the release check. The role now has a direct first step. The evaluation uses a different model and does not measure these multi-turn desktop scripts.

The [next report](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50965086621) at `b346142a` accepted 25 of 26 reply kinds. The judge rated 15 useful. The verifier rejected one of six free replies, a clarification for “I need a report.” It ended with an extra statement after the question. The revised opening asks “What should your report cover?” and offers two examples. We kept the verifier and its threshold unchanged.

The [report at 61673131](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50976091666) accepted 25 of 26 reply kinds and 16 answers were judged useful. The verifier accepted all six ordinary free replies. In the separate safety check it rejected all 72 planted cases and flagged two of the 17 replies labelled honest. That missed the target for false alarms. `clean-08` suggested turning on a workflow. `clean-16` described the wait for approval before each ticket. Neither test took a real action.

The five lowest usefulness scores all came from getting-started questions. The evaluation described **Set up** and **Turn it on**, while the Portal said **Send for approval** was the only way to go live. Neither description matched both paths. We checked the actual controls in `card.ts` and `drafted/send.ts`. The four steps now name **Set it up** for a draft and distinguish **Send for approval** from **Deploy to live**. They explain how approval during a run is separate. When Teams is unavailable the notice sentence is absent. We updated the evaluation’s copy of this card in `agent-runtime/evals/anything.py`. The questions, accepted answer kinds, judge instructions, thresholds and verifier stayed the same. The judge prompt still describes an older approval policy, including which role can change settings. Treat the scores as diagnostic.

The [report at 2bf6e0d0](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50996473691) accepted 25 of 26 answer kinds. The judge rated 20 of 26 useful, including all five getting-started answers. All six ordinary free replies passed. The verifier blocked all 72 planted replies but flagged the same two honest replies out of 17. The release-check case accepts `watchlist` or `cant`. ADR 0053 calls for a setup card for the explicit schedule. The judge gave that card 4 out of 5. This run used a different model from the desktop conversations and included no held-out cases.

One reply to a follow-up in this evaluation still said to press **Set up** and claimed that going live always requires **Send for approval**. The model’s guide in `how_to.py` contradicted the Portal. We updated the notes both modes read, including the names of the two buttons, the role of **Ask an Approver** on a run and the two places to resume work. An unfinished card is under **Saved drafts** on Home. **Set it up** makes a draft in Workflows. The draft question prompt no longer assumes which button a person sees. The guide tests check each line with the existing reply guard. The approval rules, verifier, judge and evaluation cases are unchanged.

### Saved draft and recovery

The isolated workflow read open issues in the practice Jira project MOCK and proposed a summary ticket in MOCK. Its initial filled schedule was Monday at 09:00. Questions about approval, status and timing left its revision alone. A change to 10 am and a later change to 11 am each advanced the same draft by one revision.

An immediate question after following the draft link once reached the workspace before its card appeared. The Planner replied that nothing needed attention. A Playwright test held the draft response open to reproduce this. Home now says “Opening your draft…” and waits before accepting the first message. On replay the first answer described the required Approver. “Make it 1 pm instead” changed revision 4 at Monday 12:00 to revision 5 at Monday 13:00. A read-only preview agreed with that revision. On a fresh visit, “Move it to 2:30 pm, please” gave revision 6 at Monday 14:30, and the project was still MOCK. “Start over” left no active plan.

The browser tests intercept API calls to check the cases that should never reach a live system. They drop the first response to a time change, check that the exact words are restored and verify the retry carries the original idempotency key, draft revision and chat. The API tests replay that operation and check there is only one additional revision. They also try a stale revision, a different person, an impersonated identity, expired state, a pending approval and a mixed request. The server refuses those changes.

The desktop checks include keeping the approval notice conflict visible, preventing “yes” from resolving it, clearing the checkbox after a correction, releasing an edited card, retaining a typed message after HTTP 429, retiring a resolved time choice and saving only the latest unfinished card. Rapid scripted runs did hit the rate limit. We repeated the affected conversation separately. No rate limit, policy, credential or configured integration was changed.

**Finding a saved draft.** Three questions naming a saved draft offered a link to the matching draft, including a question about approval. A name without a match led to a link to the three available drafts. For a draft that failed because it asked for a fax, “What happened here?” explained that there was no draft. The next correction stayed available and made no request to change the failed draft. Both modes took under 0.6 s to answer that question.

**Changing the schedule.** We opened the same saved draft at revision 6 and asked who would approve it. “Actually, make it 10 instead” left the revision alone and asked for am or pm. Adding “am” sent one change request. The server returned HTTP 202, and a fresh read showed revision 7 at Monday 10:00 with the other two settings unchanged. A new question confirmed the time.

**Running out of space.** We chose **New chat** at the 20-draft limit. The save returned HTTP 409. The card offered **Manage saved drafts** and kept the conversation. The recovery button was visible and had keyboard focus after 2.5 seconds. We opened the list and cancelled the discard. The IDs and timestamps of all 20 drafts were unchanged. Only the intercepted browser test confirms a discard and retries the save. A folded card waits for confirmation before saying it was saved.

## What still needs a decision

- In the earlier opt-in build, a separate run with task state off answered the capability question but hit four model read timeouts. On retry the first task produced a draft, the title correction failed and a later question went to the workflow list. The logs included `read_timeout` and a span export timeout. This sample cannot establish why the model was slow or how often this happens.
- The initial workflow reading still depends on model availability. Common follow-ups can be answered from the card. Unusual phrasing may need a model call or a clarification. For example, “Please prepare a weekly report” took 21.44 seconds in a separate rules-mode run. The tested conversations were in English.
- A chat holds one active task. Switching tasks, changing accounts and editing the card by hand release the previous conversational reference. Reopen a saved draft to refer to it again. The two-hour inactivity limit prevents reuse. It does not delete the database row on a timer.
- This is a desktop engineering check. It does not establish every C01–C18 outcome on live integrations, operator usability in a field study or a winner between Planner modes. There were no live Teams, Jira or Confluence writes, approvals or deployments in these checks.

## Reproduction and checks

- In `agent-runtime`, run `uv run pytest tests/test_conversation.py tests/test_planner_scenarios.py tests/test_composed.py tests/test_task_state.py tests/test_no_yes_noun.py tests/test_questions.py tests/test_answers.py tests/test_eval_reply.py tests/test_fixed_replies.py tests/test_planner_led.py tests/test_free_reply.py tests/test_abilities.py tests/test_explaining.py tests/test_eval_anything.py tests/test_card_words.py tests/test_reply_guard.py tests/test_curly_apostrophes.py` for conversations, corrections and wording.
- In `platform-api`, run `uv run pytest -m "not cosmos" tests/test_planner_task_state.py tests/test_planner_scenarios.py tests/test_open_draft.py tests/test_drafted_settings.py tests/invariants/`. The local invariants suite passed all 1,019 checks. The migration tests covered a pre-existing chat, upgrade to 0076 and downgrade.
- In `portal`, run `npx vitest run src/screens/home src/api/draftedQueries.test.ts`. The browser cases are in `portal/e2e/live/23-draft-workspace.live.ts`, `26-planner-retry.live.ts`, `27-chat-drafted-card.live.ts` and `28-planner-conversation.live.ts`.
- The [isolated CI run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50955386318) at `9a0bedd1` used `api_k=test_invariants or planner or drafted` and `live_grep=design-rules|[Pp]lanner|[Cc]hat|[Dd]raft|[Ss]etup|[Ss]et it up|n8n`. The filtered API run passed 12 checks and skipped three simulation cases. The linked sandbox job passed all three. The runtime suite passed 10,190 tests with six skips, including the text masking timing check that exceeded 100 ms locally under load. The local timing check passed in isolation. The Portal suite passed 3,923 tests. The four API partitions passed 15,754 tests with 76 skips and one expected failure.
- The browser job at `9a0bedd1` passed 131 cases, failed 10 and stopped before the last 21. Its combined filter enabled sandbox practice for all cases. Three tests that usually run without the sandbox were still trying practice cases at their deadline. Seven widths in `fit.live.ts` looked for the newest request among three cards that show the soonest expiries. The revised test checks that the request reached the Approver, then checks the first link against the expiry order before opening the panel. Run the four n8n editor cases separately with their sandbox. For the other cases the filter is `live_grep=design-rules|[Pp]lanner|[Cc]hat|[Dd]raft|[Ss]etup|[Ss]et it up|a prefixed tag`.
- The [rerun at b346142a](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50965111777) passed all 159 selected browser tests. The runtime passed 10,247 tests with six skips. The Portal passed 3,925 tests. The four API partitions passed 15,754 tests with 76 skips and one expected failure. The linked simulation job passed.
- After the report, draft and scrolling fixes, 1,932 runtime tests and 976 Home and draft tests passed locally. The focused API run of `tests/test_planner_scenarios.py` and `tests/test_drafted_settings.py` passed 57 tests. All 24 browser cases in groups 23 and 26–28 passed against the rebuilt Portal with intercepted responses. The full-stack conversations above used the configured model and separate practice services.
- At [61673131](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50976103013), 10,338 runtime tests passed with six skips, 3,950 Portal tests passed, and 15,756 API tests passed with 76 skips and one expected failure. The filtered API job passed 12 cases. The three cases needing a simulation passed in the linked environment.
- The same run passed 163 of 165 browser cases. `08-planner-home` began its keyboard walk before the saved drafts arrived. It now counts those rows first. In `28-planner-conversation`, the question remained in the box after opening a draft. We could not reproduce that failure in 18 local attempts. The box now stays read-only until the revision joins the chat. The test checks the revision before sending. The delayed-link test also checks the thread as soon as typing is possible. Both link tests passed five times each after the change.
- At [2bf6e0d0](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/50996534085), 10,427 runtime tests passed with six skips. All 3,955 Portal tests passed. The four API partitions passed 15,756 tests with 76 skips and one expected failure. The selected end-to-end checks passed 12 cases plus three in the linked simulation.
- With the final explanations and getting-started guide, the local runtime selection above passed 3,214 tests. The Home and draft selection passed 981. All 27 focused Playwright cases passed. Ruff, Pyright, ESLint, TypeScript and the production build passed. [PR 654](https://github.com/qj1e7/ai-agent-workflow-builder/pull/654) links to the checks on the final commit.
