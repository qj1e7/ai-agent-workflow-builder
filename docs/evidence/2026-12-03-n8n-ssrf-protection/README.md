# n8n's SSRF protection, 3 Dec 2026

The evidence for ADR 0059's amendment of 3 Dec 2026: does n8n's own SSRF protection stop RSS Read reaching inside the network, and do our blocks and public hosts still work with it on?

## How it ran

`run.sh` starts a throwaway stack from `compose.yaml` under a project name of its own (`wab-ssrf-check-<random>`), from images already on the machine: our n8n image `wab/n8n:dev` (n8n 2.42.6 with our node pack, `output/image.txt`) and `node:22-alpine`. It builds and pulls nothing, and touches no other stack.

- Three stand-in servers (`server.mjs`) log every request: `inside` (172.31.250.10), `platform-api` (our API's stand-in) and `feeds` (a public feed's stand-in, which also redirects). Every address here is private, so the "on" runs let `feeds` through by its address, as a public address would be.
- Each n8n container runs `run-workflow.sh`: a listener on n8n's own host (port 8099), then `workflow.json` once through `n8n execute`, then `summarize.mjs`. The workflow runs 14 RSS Read blocks, a Hacker News block (n8n's older request helper) and our Tell block, side by side.
- `proxy.mjs` stands in for the lock-down test's egress proxy.

| Run | SSRF settings | Network |
|---|---|---|
| `n8n-on` | as `deploy/compose.yaml` sets them: on, `default` plus the checker's ranges, `platform-api` allowed | open |
| `n8n-on-default` | on, n8n's own list only, nothing allowed by name | open |
| `n8n-off` | off, n8n's default | open |
| `n8n-on-proxy` | as `n8n-on` | internal, no outside DNS, proxy for all but `platform-api` |
| `n8n-off-proxy` | off | as `n8n-on-proxy` |

At the end `run.sh` removes every container and network it started, by id, and lists what is left: nothing (`output/cleanup.txt`).

## What it showed

From `output/n8n-*.txt`. "Refused" means n8n refused the call before it left, and the target server logged nothing from that run.

| Block | on | on, n8n's list | off | on, proxy | off, proxy |
|---|---|---|---|---|---|
| 01 RSS Read, inside by its Docker name | refused | refused | **reached** | refused (no DNS) | **reached** via proxy |
| 02 RSS Read, inside by `172.31.250.10.nip.io` | refused | refused | **reached** | refused (no DNS) | **reached** via proxy |
| 03 RSS Read, inside by its address | refused | refused | **reached** | refused | **reached** via proxy |
| 04 to 06 RSS Read, a feed redirecting to 01, 03 or 02 | refused at the redirect | refused at the redirect | **reached** | refused (no DNS) | **reached** via proxy |
| 07 RSS Read, `[::ffff:172.31.250.10]` | refused | refused | fails in n8n ("Invalid port in url") | refused | fails the same |
| 08 RSS Read, n8n's own host as `0x7f000001` | refused | refused | **reached** | refused | **reached** |
| 09 RSS Read, n8n's own host as `[::]` | refused | fails ("Invalid port in url") | fails the same | refused | fails the same |
| 10 RSS Read, `100.100.0.1` (Container Apps' range) | refused | **tried** (timed out) | **tried** | refused | **tried** via proxy |
| 11 RSS Read, `168.63.129.16` (Azure's platform address) | refused | **tried** | **tried** | refused | **tried** via proxy |
| 12 RSS Read, the public feed stand-in | read | read | read | refused (no DNS) | read |
| 13 RSS Read, `platform-api` stand-in | read | refused | read | read (no proxy) | read |
| 14 RSS Read, GitHub's LangGraph release feed (public) | read | read | read | refused (no DNS) | read |
| 15 Hacker News article (public, older helper, http to https) | read | read | read | refused (no DNS) | read |
| 16 our Tell block, POST to `platform-api` | reached | refused | reached | reached | reached |

- RSS Read goes through n8n's protection: on, nothing reached `inside`, by name, public name, address or redirect.
- n8n's own list lets 100.100.0.1 and 168.63.129.16 through. The list we set refuses them.
- Our blocks need our API's name allowed (16 on vs. on with n8n's list).
- Behind a proxy with no outside DNS, as in the lock-down test, the protection refuses every public host, because n8n resolves each host itself before it calls the proxy. With the protection off there, the proxy fetched every inside address for n8n.
- `output/blocked-list.txt`: n8n parses each entry of our list without a warning, and blocks a sample address from each added range, and lets 8.8.8.8 and 2606:4700::1111 through.

## Where n8n does it (2.42.6, in `/usr/local/lib/node_modules/n8n/node_modules/`)

- Settings and n8n's default list: `@n8n/config/dist/configs/ssrf-protection.config.js`.
- The check: `@n8n/backend-network/dist/ssrf/ssrf-protection.service.js` (resolve, then refuse any blocked address; an allowed name skips the address check), `dist/http/node-agents.js` and `connection-guards.js` (the same check as it connects).
- Every request path: `dist/http/outbound-http.js` (the policy follows the switch unless a caller says `unsafe` or `enforced`), `dist/http/axios/request.js` and `legacy-request.js` (checked before the call), `dist/http/axios/utils.js` `getBeforeRedirectFn` and `redirect.js` (each redirect, and hop by hop behind a proxy).
- Blocks reach it through `n8n-core/dist/execution-engine/node-execution-context/utils/request-helpers/` (`factory.js`, `legacy-request-adapter.js`, `authentication.js`, `oauth.js`), and OAuth2's token refresh through `@n8n/client-oauth2/dist/client-oauth2.js`.
- RSS Read: `n8n-nodes-base/dist/nodes/RssFeedRead/GenericFunctions.js` fetches with `helpers.httpRequest`, then parses the text with rss-parser's `parseString`.

## Checks run on the change

- `scripts/n8n-guards.sh`: all pass (`output/check-n8n-guards.txt`). On a scratch copy with `agent-runtime` added to the allowed names, the simulation's protection off and one Terraform app without it, the three new checks failed.
- `scripts/simulation_isolation.py` and its 38 unit tests: pass (`output/check-simulation-isolation.txt`).
- `terraform fmt -check`, `terraform init -backend=false` and `validate`, and `terraform test` with mocked providers and no credentials, in `hashicorp/terraform:1.16.5` as `infra/scripts/check.sh` runs them: 9 of 9 pass (`output/check-terraform-test.txt`). On a scratch copy with the protection off, the new assertions failed. `tofu validate` was not run.

## Not shown

- n8n's Teams, Slack, Gmail, Outlook, Jira, GitHub and Google blocks: each needs a key. They use the same helpers as 14 to 16.
- The whole platform stack, the e2e suite or the lock-down test with the change. The probe used n8n's CLI, not a running platform.
- An IPv6 call actually sent: RSS Read can't call a written IPv6 address on 2.42.6.

To run it again: `bash docs/evidence/2026-12-03-n8n-ssrf-protection/run.sh`. It needs Docker, `wab/n8n:dev`, `node:22-alpine` and the internet (rows 02, 06, 14 and 15).
