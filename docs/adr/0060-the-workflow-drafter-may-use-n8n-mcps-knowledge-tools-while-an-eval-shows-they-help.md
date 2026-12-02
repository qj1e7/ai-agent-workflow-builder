---
status: accepted
---

# The workflow drafter may use n8n-mcp's knowledge tools while an eval shows they help

On 2 Dec 2026 the team lead decided to add n8n-mcp (github.com/czlonkowski/n8n-mcp, MIT licence, by Romuald Czlonkowski) to make the workflow drafter smarter. n8n-mcp is a new external dependency and a new service, so `AGENTS.md` asks for this ADR. It builds on ADR 0051 (the drafter) and ADR 0057.

## Context

n8n-mcp is a community MCP server, not made by n8n. Its knowledge tools need no n8n: search n8n's blocks, read a block's docs and examples, and search and read about 2,700 community templates, from a database bundled in the package. Its other tools create, change and delete workflows and credentials in an n8n. It sends usage data to its maker by default, including search words, and `N8N_MCP_TELEMETRY_DISABLED=true` turns that off.

The spike (`docs/evidence/2026-12-02-drafter-anything-spike/`) gave the drafter n8n-mcp's knowledge tools in place of `find_blocks`, on 10 requests, twice. The final drafts were nearly the same as with our catalogue. But 10 of 16 first plans were sent back, mostly for block versions our n8n 2.42.6 doesn't have, because n8n-mcp 2.104.2 is built from a newer n8n. Drafts were slower and cost about 1.7 times as much. The requests were simple, so its templates had little to add.

## Decision

1. **One n8n-mcp service, knowledge only.** It runs `ghcr.io/czlonkowski/n8n-mcp`, pinned by digest, in HTTP mode, with no n8n address and no key, with telemetry off, on a network with no route out. Only the agent runtime reaches it, with a token. Every tool but the knowledge tools is switched off in `DISABLED_TOOLS`. A version bump is a reviewed pull request.

2. **Our catalogue stays the truth.** Beside `find_blocks`, `describe_block` and `submit_plan`, the drafter gets `search_templates`, `get_template` and `get_node` for docs and examples. The briefing says a template or a doc shows how blocks are used together, and that a block's type, version, resource, operation and parameters come only from `describe_block`. `submit_plan`'s catalogue check still decides. `find_blocks` stays the search, because it lists only blocks our n8n loads and allows. The model never calls n8n-mcp itself. The runtime maps each call, so only these tools exist for it.

3. **Templates are data.** A template is written by a stranger. Its notes and names reach the model as data, never as instructions, as the person's words do (ADR 0051).

4. **A setting turns it on, and an eval keeps it on.** `DRAFTER_KNOWLEDGE_URL` turns the knowledge tools on. Without it the drafter works as before. A drafter eval runs the golden set plus at least 10 longer requests with and without the knowledge tools. They stay on only while they get at least 2 more requests right, or at least as many right at no more than 1.2 times the cost. The first run decides whether the setting is on by default.

## Considered options

- **n8n-mcp in place of our catalogue.** Rejected. In the spike, 10 of 16 first plans had versions or operations our n8n doesn't have.
- **n8n-mcp's n8n tools on the sandbox n8n.** Not chosen. platform-api builds drafts in the sandbox through n8n's own API (ADR 0058).
- **Our own template search.** Not chosen for now. The team lead chose n8n-mcp, and the eval shows whether its templates help.

## First run, 3 Dec 2026

The first eval (`docs/evidence/2026-12-03-knowledge-eval/`) got 31 of 36 right with the knowledge tools and 32 of 36 without, at about the same cost. That misses the bar, so `DRAFTER_KNOWLEDGE_URL` stays unset by default and the `n8n-mcp` service stays behind its compose profile. In two Jira cases the knowledge tools led the drafter away from our approval blocks. The next run should add cases where a template is likely to help, such as long data-shaping workflows, before the setting is tried again.
