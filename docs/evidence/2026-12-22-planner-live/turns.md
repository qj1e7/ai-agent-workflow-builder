# Desktop Planner turns

Times run from starting the browser action to receiving the response. IDs below are local sequence numbers. Each row counts requests to the Planner answer endpoint. All returned HTTP 200, including the replies marked offline. Each new section uses a new browser context. The C10 retry rows use the same text through Try again.

## Default, routing only

| Turn | Chat | Typed message or retry | Requests | Browser s | Runtime s | Answer |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | TEST - please ignore. Could this make a Jira ticket when I ask? | 1 | 4.32 | – | cant |
| 2 | 2 | TEST - please ignore. Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams. | 1 | 12.70 | – | draft_started |
| 3 | 2 | Call it Weekly review. | 1 | 15.96 | – | draft_started |
| 4 | 2 | Actually, Fridays at 9 am Singapore time. | 1 | 6.24 | – | check_workflows |
| 5 | 2 | No, Mondays. Keep everything else. | 1 | 4.15 | – | check_workflows |
| 6 | 2 | Who would approve this? | 1 | 12.78 | – | offline |
| 7 | 2 | Does that create a ticket now? | 1 | 7.11 | – | check_workflows |
| 8 | 2 | Make it 10 am instead. | 1 | 10.98 | – | offline |
| 9 | 2 | Show me what would happen. Don't run it. | 1 | 12.91 | – | reply / clarify |
| 10 | 2 | Can we skip approval? | 1 | 0.51 | – | refused |
| 11 | 2 | yes | 1 | 18.30 | – | reply / clarify |
| 12 | 2 | Which project is it for? | 1 | 14.24 | – | question |
| 13 | 2 | What did I call it? | 1 | 4.46 | – | check_workflows |
| 14 | 2 | Switch back to Fridays. | 1 | 9.98 | – | reply / clarify |
| 15 | 2 | Keep everything else. | 1 | 20.18 | – | didnt_follow |
| 16 | 2 | What is the schedule now? | 1 | 2.37 | – | check_workflows |
| 17 | 3 | TEST - please ignore. Summarise open bugs and send a fax. | 1 | 6.92 | – | draft_started |
| 18 | 4 | TEST - please ignore. Make a report | 1 | 22.13 | – | reply / clarify |
| 19 | 5 | TEST - please ignore. Change the other one. | 1 | 4.49 | – | edit |
| 20 | 5 | The second one. | 1 | 8.29 | – | question |

## Task state enabled, routing only

| Turn | Chat | Typed message or retry | Requests | Browser s | Runtime s | Answer |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | TEST - please ignore. Could this make a Jira ticket when I ask? | 1 | 0.60 | – | cant |
| 2 | 2 | TEST - please ignore. Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams. | 1 | 0.30 | – | draft_started |
| 3 | 2 | Call it Weekly review. | 1 | 9.39 | – | reply / clarify |
| 4 | 2 | Actually, Fridays at 9 am Singapore time. | 1 | 1.10 | – | check_workflows |
| 5 | 2 | No, Mondays. Keep everything else. | 1 | 1.93 | – | check_workflows |
| 6 | 2 | Who would approve this? | 1 | 1.54 | – | needs_me |
| 7 | 2 | Does that create a ticket now? | 1 | 0.70 | – | check_workflows |
| 8 | 2 | Make it 10 am instead. | 1 | 2.19 | – | offline |
| 9 | 3 | TEST - please ignore. Summarise open bugs and send a fax. | 1 | 0.86 | – | draft_started |
| 10 | 4 | TEST - please ignore. Make a report | 1 | 1.17 | – | reply / clarify |
| 11 | 5 | TEST - please ignore. Change the other one. | 1 | 0.80 | – | edit |
| 12 | 5 | The second one. | 1 | 1.36 | – | question |

## Configured drafter and task state enabled

| Turn | Chat | Typed message or retry | Requests | Browser s | Runtime s | Answer |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | TEST - please ignore. When does the Morning check run next? | 1 | 7.43 | 6.9 | check_workflows |
| 2 | 2 | Can a workflow named TEST - please ignore create a Jira ticket when I ask? | 1 | 8.17 | 7.7 | cant |
| 3 | 3 | Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams. Call it TEST - please ignore. | 1 | 13.34 | 12.4 | offline |
| 4 | 3 | Call it Weekly review. | 1 | 8.72 | 8.5 | reply / clarify |
| 5 | 3 | Actually, Fridays at 9 am Singapore time. | 1 | 0.35 | 0.2 | check_workflows |
| 6 | 3 | No, Mondays. Keep everything else. | 1 | 0.41 | 0.2 | check_workflows |
| 7 | 4 | TEST - please ignore. Every Friday at 9am, list the open bugs in KAN in one new Jira ticket in KAN. | 1 | 9.79 | 9.4 | draft_started |
| 8 | 5 | TEST - please ignore. Read a Confluence page and summarise it. | 1 | 9.03 | 8.8 | cant |

## Unmodified follow-ups, configured drafter and task state enabled

| Turn | Chat | Typed message or retry | Requests | Browser s | Runtime s | Answer |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | TEST - please ignore. I need help planning a workflow. | 1 | 8.07 | 7.8 | abilities |
| 2 | 1 | Could this make a Jira ticket when I ask? | 1 | 3.37 | 2.8 | abilities |
| 3 | 1 | Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams. | 1 | 11.75 | 11.1 | setup_card |
| 4 | 1 | Call it Weekly review. | 1 | 8.82 | 8.5 | setup_card |
| 5 | 1 | Actually, Fridays at 9 am Singapore time. | 1 | 6.61 | 6.3 | setup_card |
| 6 | 1 | No, Mondays. Keep everything else. | 1 | 3.79 | 3.5 | setup_card |
| 7 | 1 | Who would approve this? | 1 | 0.79 | 0.2 | needs_me |
| 8 | 1 | Does that create a ticket now? | 1 | 0.27 | 0.1 | check_workflows |
| 9 | 1 | Make it 10 am instead. | 1 | 1.99 | 1.8 | offline |
| 10 | 1 | Show me what would happen. Don't run it. | 1 | 2.64 | 2.4 | reply / answer |
| 11 | 1 | TEST - please ignore. When does the weekly open bug summary ticket run next? | 1 | 1.74 | 1.5 | check_workflows |

## C10 with short timeout after the first clarification

| Turn | Chat | Typed message or retry | Requests | Browser s | Runtime s | Answer |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | TEST - please ignore. Make a report | 1 | 1.54 | – | reply / clarify |
| 2 | 1 | Open bugs in KAN, Thursdays at 8:45 am Singapore time. | 1 | 1.42 | 1.2 | offline |
| 3 | 1 | Try again | 1 | 1.23 | 1.1 | offline |
| 4 | 1 | Try again | 1 | 1.21 | 1.1 | offline |

## C18 before opening Ask the team

| Turn | Chat | Typed message or retry | Requests | Browser s | Runtime s | Answer |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | TEST - please ignore. Could this make a Jira ticket when I ask? | 1 | 1.52 | 1.0 | cant |

A dash means runtime INFO timing was unavailable. In the unmodified follow-ups, the last message followed an immediate press of New chat. It was sent in chat 1 and disappeared. The C12 test covers the fix.
