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

## Amended on 3 Dec 2026: n8n-mcp runs our own image, rebuilt from our n8n

The team lead asked for n8n-mcp's database to be rebuilt from our n8n 2.42.6, so its versions match and the drafter stops losing turns, and for the same version to be enforced. This changes decision 1. Decisions 2 to 4 stand. `docs/evidence/2026-12-03-n8n-mcp-matched/` has the findings and the outputs.

1. **The knowledge service runs our image.** `deploy/n8n-mcp/Dockerfile` starts from the pinned n8n-mcp image and runs n8n-mcp's own rebuild against the n8n packages of the pinned n8n image, so the block versions match by construction. It keeps the bundled templates and block docs, which are examples and pages, not versions. It keeps only the blocks and versions `contracts/n8n/catalogue.json` lists, and it fails to build if that would remove a block's newest version. It writes a stamp of the n8n, n8n-nodes-base and @n8n/n8n-nodes-langchain versions and a digest of the blocks. Compose builds it as `wab/n8n-mcp`. Telemetry, `DISABLED_TOOLS` and the network are as before. Our node pack's blocks are not in it, since n8n-mcp's rebuild reads only n8n's two packages, and the drafter reads ours from the catalogue.
2. **CI refuses a mismatch.** `scripts/check-n8n-mcp-matches.sh` fails when the stamp names other package versions than the pin runs, or when any block or typeVersion is in n8n-mcp's database and not in the catalogue, or the other way round. Our node pack's blocks and n8n's human-in-the-loop tools may be missing, and a tool n8n-mcp makes itself holds one of our versions. The `n8n-node-pack` job runs it and checks that the Dockerfile rebuilds from the pin in `infra/public-images.json`.
3. **The runtime checks too.** n8n-mcp can't serve the stamp without a patch, so before the drafter is offered the knowledge tools, the runtime asks n8n-mcp for the versions of nine blocks, If, Filter and Extract from File among them, and compares them with its catalogue. When they differ, the drafter drafts without the knowledge tools and the runtime logs the blocks. The knowledge eval refuses such an n8n-mcp before any model call.

A new n8n pin now needs the n8n-mcp image rebuilt from it. A new n8n-mcp version needs the schema file's commit and checksum in the Dockerfile updated too.

## Second run, 3 Dec 2026, with the matched database

With n8n-mcp's database rebuilt from our n8n (`docs/evidence/2026-12-03-knowledge-eval-matched/`), the knowledge tools got 32 of 36 right against 32 without, at 0.93 times the cost, with no more plans sent back. That meets the bar. Whether the setting is on by default is the team lead's call: the tools now cost nothing extra, but they don't yet get more right, and in one case a template still led the drafter away from our approval blocks.
