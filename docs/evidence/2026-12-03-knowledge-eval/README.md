# n8n-mcp knowledge tools: first eval (ADR 0060)

Run on 3 Dec 2026 on branch spike/drafter-anything, Claude Sonnet 5.5 through the AI Singapore gateway, with a fresh marker on each run. n8n-mcp 2.104.2 ran locally in HTTP mode with telemetry off and only its knowledge tools on.

| Arm | Golden set | Longer requests | Right | Cost (runner's estimate) |
|---|---|---|---|---|
| Knowledge off | 23 of 24 | 9 of 12 | 32 of 36 | about $1.71 |
| Knowledge on | 23 of 24 | 8 of 12 | 31 of 36 | about $1.79 |

The bar (ADR 0060, decision 4) is at least 2 more right, or at least as many right at no more than 1.2 times the cost. Knowledge on got 1 fewer right, so it fails, and the setting stays off by default.

What differed:

- With knowledge on, `github-regressions-to-jira` and `npm-newer-version-to-jira` left out our Ask for approval and Make the approved changes blocks. The templates seem to pull the drafter toward n8n's own patterns.
- With knowledge off, `webhook-alert-branch` left them out, and with knowledge on it didn't.
- Both arms missed the same three: `incidents-top-three-email`, `jira-by-priority-switch` (a Send Email version our n8n doesn't have) and `jira-closed-email` (the address).

One run for each arm, so a one-case gap is small. It is not a gain either way. Files: `knowledge-off.json`, `knowledge-on.json` and their logs, and `bar.txt`.
