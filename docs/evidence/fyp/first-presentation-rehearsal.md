# First presentation rehearsal

**26 December 2026 · 7 minutes · desktop · practice data only**

Alice wants to check a software release. Bob needs to know what would change before he approves it. End by showing how the team detects a regression and what a release would require. This script follows assessment item 17. The first half covers the application and the second covers CI/CD.

## Before the session

- Use an isolated practice stack with the model, GitHub, Teams and Jira test services. Verify the workspace and destination **MOCK**. If any target is real or uncertain, use the recorded examples. Never change a connection for this demonstration.
- Prepare the **Software watchlist** with LangGraph 1.2.14 installed and 1.2.16 available. Have a separate run waiting at **Ask an Approver** with one proposed ticket. Record its run and approval IDs. Open that run in two desktop profiles, Alice as Operator and Bob as an eligible Approver. The [browser example](https://github.com/qj1e7/ai-agent-workflow-builder/blob/7505b4ed/portal/e2e/live/02-run-page.live.ts) uses the [waitingRun fixture](https://github.com/qj1e7/ai-agent-workflow-builder/blob/7505b4ed/portal/e2e/live/support/stack.ts) for this state.
- Keep a second tab on Alice’s **Home**. Verify that LangGraph appears on the watchlist, that the chat can answer and that Singapore time is the default. Dismiss notifications, close private tabs and enlarge the browser until the back row can read it.
- Open the linked jobs below before presenting. Use saved evidence if GitHub requires a fresh login. Do not start deployment, rerun tests on real services or display secrets. A rehearsal uses up a pending request. Prepare a fresh practice run before presenting.

## 0:00–3:30 • Application

| Clock | Show | Say |
|---|---|---|
| 0:00–0:30 | In Alice’s Home, type “Check LangGraph for new releases every weekday at 9” and press Enter. | “Our support team wants a daily check. Alice knows what she needs, so she can start with a sentence.” |
| 0:30–1:00 | Select **View existing check**. Show the installed and newest versions. Close the panel. | “LangGraph is already on the watchlist. Alice can inspect that check first. A separate check would create a Jira ticket. Choosing No ticket would end this proposal.” |
| 1:00–1:35 | Select **Continue with Jira**, then **9:00** when offered 9:00 or 21:00. Point to the repository, weekday schedule, Singapore time, MOCK project and **Ask an Approver**. Stop at the draft. | “The Planner asks which nine Alice means. She can still change the schedule or target. We have only drafted the workflow.” |
| 1:35–2:05 | Switch to Alice’s prepared **Software watchlist** run. Read **What will be written** and the reason she cannot approve. | “This is a separate practice run that has already found a new release. Alice started it and cannot approve her own work.” |
| 2:05–2:50 | Switch to Bob’s copy of the same run. Show **Ask an Approver** waiting and **Create Jira tickets** still pending. Inspect the title, scope, project and version. On the isolated stack only, tab to **Approve** and press Enter once. | “Bob sees the proposed change before acting. Teams carries the notice. The authenticated decision happens in the Portal.” |
| 2:50–3:30 | Show **Done**, Bob’s decision, the single MOCK key and **Details and history**. | “We can trace the source check, the reviewer and the resulting practice ticket. The generated ticket key will vary.” |

**Alternate route for questions about keyboard access.** In Bob’s Home, ask “What is waiting for my yes?” One request can open automatically. When the intended request is outside the three shown, tab to **View all … requests** and press Enter. In **Needs you**, choose the intended request. Verify **More details** points to the prepared approval ID. Do not approve by position or approve a second time.

## 3:30–7:00 • Delivery pipeline

| Clock | Open | Say |
|---|---|---|
| 3:30–4:00 | [CI definition](https://github.com/qj1e7/ai-agent-workflow-builder/blob/7505b4ed/.github/workflows/ci.yml) and [25 December run](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51719258888) | “We run automated checks for proposed changes and on main. This snapshot passed 20 of 21 jobs. The browser group caught a case worth investigating.” |
| 4:00–4:30 | [Portal](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51719258888/job/159894818993), [static checks](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51719258888/job/159894808872) and [dynamic scans](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51719258888/job/159894835890) | “4,203 Portal tests passed. Semgrep and Gitleaks reported no findings in scope. ZAP reported no new warnings or failures across three targets. Two targets have a documented exclusion each.” |
| 4:30–5:10 | [Browser job](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51719258888/job/159894771382) and the keyboard check in 08-planner-home.live.ts | “The test assumed the request was in a three-card preview. Four were waiting. We reproduced the timeout locally, followed View all when necessary and checked the approval ID before acting. Four local variations passed. The three unrelated requests remained pending in the crowded case.” |
| 5:10–5:40 | [Planner evaluation](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51649528818) | “All 26 response types matched. The judge rated 23 of 23 scored replies useful. Three UI cases were outside that score. The verifier passed 89 cases. These are fixed examples, so we still need feedback from users.” |
| 5:40–6:10 | [Load and stress results](https://github.com/qj1e7/ai-agent-workflow-builder/blob/7505b4ed/docs/evidence/load-test/2026-12-stress/README.md) | “At four times the normal read load, the run list took 537 milliseconds at the 95th percentile. Our target was 250. After cooldown it recovered to 43.1 milliseconds. That is why we test recovery separately.” |
| 6:10–7:00 | [Infrastructure checks](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/51486580254), [deployment definition](https://github.com/qj1e7/ai-agent-workflow-builder/blob/7505b4ed/.github/workflows/deploy.yml) and [historical deployment](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/43323016933) | “Infrastructure validation passed on 24 December. A person starts the Azure release. The workflow builds images, migrates the database, checks the plan, applies it and bootstraps the environment. The last deployment we verified was on 13 November at 2ea47c16. We demonstrated the December build locally.” |

## If the presentation goes off script

- **Slow or unavailable service.** After ten seconds explain what is waiting, then switch to the corresponding saved example. A GitHub attention banner in the recorded Planner example belongs to the local test connection. It does not establish a live connection.
- **Different watchlist, different draft or expired decision.** Preserve the actual state. Use the prepared example for the next step and identify the switch. If the proposed project, owner or run differs, stop before Approve.
- **Uncertain write.** Inspect the run record and destination before retrying. Never press Approve twice to get a faster response.
- **New CI result.** Give its commit and run number. Keep it separate from the historical failure and local rerun.
- **Effort question.** Use the team’s original estimates and recorded time for each sprint. The reconstructed sprint calendar needs confirmation. A commit count cannot establish hours worked.
