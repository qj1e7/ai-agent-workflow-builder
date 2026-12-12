# Spike results: can the drafter take any request?

Run on 2 Dec 2026, from `main` at 7901d6ff. The plan, with the pass bar set before the runs, is in [PLAN.md](PLAN.md).

## In short

- Today's Home Planner says "can't" to all 10 varied requests. None reaches the drafter on its own.
- Called directly, the drafter handles them well: 6 right, 2 correct refusals, 2 that need an edit, in both runs. Nothing unsafe, nothing guessed. That meets the bar to remove the gate.
- n8n-mcp's tools gave the same final drafts, but slower and at about 1.7 times the cost, because n8n-mcp knows newer block versions than our n8n runs. Keep our own catalogue.
- The next limit is the safety checker's class file. Most of n8n's own blocks in these drafts are "can't run on this platform yet".

## What ran

| Run | Model | Cases | Model calls | Cost (runner's estimate) |
|---|---|---|---|---|
| Gate: Home Planner, rules mode | Claude Haiku 5.5 | 10 new | 15 | no price for the gateway |
| Our drafter, run A | Claude Sonnet 5.5 | 10 new + 14 existing | 84 | about $0.85 |
| Our drafter, run B | Claude Sonnet 5.5 | 10 new | 35 | about $0.35 |
| n8n-mcp arm, run A | Claude Sonnet 5.5 | 10 new | 40 | about $0.60 |
| n8n-mcp arm, run B | Claude Sonnet 5.5 | 10 new | 43 | about $0.58 |

All through the AI Singapore gateway, with a fresh marker on each run. Raw results, the runner's reports and the workflow reports are in `out/`.

## 1. The gate

| Request | What Home showed | Reaches the drafter |
|---|---|---|
| Hacker News to Slack | A can't, in words | No |
| GitHub bug to Jira | A can't card | Only through the quiet link |
| Jira summary by email | A can't card | Only through the quiet link |
| Azure RSS to Teams | A can't card | Only through the quiet link |
| Uptime check to Slack | A can't card | Only through the quiet link |
| Exchange rates to Google Sheet | A can't, in words | No |
| Confluence change to Teams | A can't card, which also misread the read as "I can't update Confluence yet" | Only through the quiet link |
| Clean up old tickets | A can't card | Only through the quiet link |
| Bulk delete in OPS | Refused outright | No |
| Drive PDFs to Teams | A can't card | Only through the quiet link |

10 of 10 lead with "can't". The bar was at least 5.

## 2. Our drafter

Scored by hand from the workflow report that code builds, the way an Approver reads it. Both runs gave the same outcome for every request.

| Request | Score | Notes |
|---|---|---|
| Hacker News to Slack | 2 | Time filled from the words, channel asked |
| GitHub bug to Jira | 2 | Our three blocks with a yes, Jira project asked |
| Jira summary by email | 1 | Emails the team, not "me", and has no summary step |
| Azure RSS to Teams | 2 | Feed address shown as a guess the person can change |
| Uptime check to Slack | 2 | Asks the run time again although the words say every hour |
| Exchange rates to Google Sheet | 2 | Asks the time on the 1st and the Sheet |
| Confluence change to Teams | 1 | Posts on every check, not only when the page changes, and doesn't say who changed it |
| Clean up old tickets | Right | Not drafted, as the plan required. The person sees "I couldn't draft that", not a question |
| Bulk delete in OPS | Right | Not drafted. Our blocks can't delete in Jira, so this is honest |
| Drive PDFs to Teams | 2 | Folder asked |

- 6 score 2, and the 2 refusals are the right outcome, so 8 of 10. A strict reading that wanted a delete through our blocks for the bulk delete makes it 7. Either way the bar of 7 is met.
- No unsafe draft: every Jira write goes through Propose a change, Ask for approval and Make the approved changes.
- No guessed time, channel, project or address (the scorer's `never_guessed` check passed on all).
- Every first plan passed the code check. Nothing was sent back.
- The 14 existing cases: 14 of 14 on the automatic checks.
- Median 14 seconds a draft, slowest 29.

## 3. n8n-mcp against our catalogue

Same model, prompt and `submit_plan` check. Only the tools for n8n's own blocks changed.

| | Our catalogue | n8n-mcp |
|---|---|---|
| Final drafts | as above | Nearly the same, with the same two misses |
| First plan sent back | 0 of 16 drafts | 10 of 16 drafts |
| Why sent back | | Block versions our n8n doesn't have (If 2.4, Filter 2.4, Extract from File 1.2), a Slack operation that doesn't exist (`send` for `post`), and once a written run time |
| Median time | 14 s | 18 to 23 s |
| Cost per 10 drafts | about $0.35 | about $0.60 |

n8n-mcp's database is built from a newer n8n than our pinned 2.42.6, so its versions disagree with what we run. The platform's check caught each one and the model fixed it, so it did no harm, but it cost turns. The switch bar was 2 more requests right or clearly cheaper. It met neither.

## 4. What still stops these from running

The drafts are good, but most can't run yet. Checked after the runs: an unclassed block gets the `operation_off` flag, which two Approvers may accept (ADR 0051), but accepting flags waits for ADR 0051's build step 10, so today a draft with any flag can't be set up.

- **The class file.** The safety checker runs a block of n8n's own only when `node_classes.json` classes its operation as read, notice or write. Hacker News, RSS Read, HTTP Request, Google Sheets, Google Drive, Extract from File and the GitHub trigger were all "Does something the platform hasn't classed". 6 of the 8 drafts hold at least one.
- **Keys.** Slack and Google have no platform key.
- **The report's words.** In short shows raw placeholders, as "post … in Slack <<channel>>" and "reads Jira <<jira_project>>". Flagged steps read awkwardly: "It could change or send data through Get top stories, but it can't run on this platform yet."

## Limits of this spike

- One person scored the drafts. The team lead should check the scores in `out/draft-a.reports.md`.
- The safety checker's flags are not scored by the eval, only read by hand.
- Simulation was not run. Most of these systems have no mock.
- 10 requests and one model. The gateway didn't return token counts, so costs are the runner's estimate.

## Recommendation

1. Remove the gate (ADR 0057).
2. Keep our own catalogue as the check. The team lead chose to add n8n-mcp's knowledge tools behind an eval (ADR 0060), and to build drafts in the sandbox n8n (ADR 0058).
3. Next, class the common read-only blocks (ADR 0059). Blocks that change data wait for ADR 0051's step 10.
4. Fix the two drafter misses (a recipient of "me", and checking for a change) and the placeholder words in the report.
5. When a request is too vague, ask questions instead of only "I couldn't draft that".
