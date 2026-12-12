# n8n-mcp knowledge tools: second eval, with the database matched to our n8n (ADR 0060)

Run on 3 Dec 2026, Claude Sonnet 5.5 through the AI Singapore gateway, with a fresh marker on each run. n8n-mcp ran our own image (`wab/n8n-mcp:dev`), whose database is rebuilt from our pinned n8n 2.42.6's node packages, in HTTP mode with telemetry off.

| Arm | Golden set | Longer requests | Right | Plans sent back | Cost (runner's estimate) |
|---|---|---|---|---|---|
| Knowledge off | 22 of 24 | 10 of 12 | 32 of 36 | 3 | about $1.75 |
| Knowledge on, matched | 23 of 24 | 9 of 12 | 32 of 36 | 3 | about $1.64 |

The bar (ADR 0060, decision 4) is at least 2 more right, or at least as many right at no more than 1.2 times the cost. The matched knowledge tools pass: as many right at 0.93 times the cost.

What changed from the first eval (`../2026-12-03-knowledge-eval/`): the stock database's newer block versions sent plans back; the matched one sends back no more than the drafter alone.

What differed between the arms:

- With knowledge on, `webhook-alert-branch` left out our Ask for approval and Make the approved changes blocks, as two Jira cases did in the first eval. Templates still pull the drafter toward n8n's own patterns now and then. The platform's plan check still sends back a write by n8n's own Jira or Confluence block.
- With knowledge off, `access-change` left a text setting unfilled.
- Both missed `incidents-top-three-email`, `jira-by-priority-switch` and `jira-closed-email`.

One run each, so the one-case swings either way are noise. Files: `knowledge-off.json`, `knowledge-on.json`, their logs and `bar.txt`.
