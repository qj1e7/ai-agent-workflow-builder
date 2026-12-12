---
status: accepted
---

# The class file classes common read-only n8n blocks, so their drafts need no flag

> Amended by ADR 0061 (3 Dec 2026): flags go, so these rows stay only as labels that say what a block reads, for the explanation and the risk notes.

On 2 Dec 2026 the team lead asked for the drafter's workflows to actually run. The spike (`docs/evidence/2026-12-02-drafter-anything-spike/`) found that 6 of 8 drafts held an n8n block the class file (`orchestration/node_classes.json`) doesn't class, so each got the `operation_off` flag. That flag needs two Approvers to accept it (ADR 0051), and accepting flags waits for ADR 0051's build step 10, so today such a draft can't be set up at all. This ADR classes the blocks whose operations only read, so the safety checker grades them as reads, with no flag, and adds two rules for a read that calls an address written in it. It changes the safety checker, so `AGENTS.md` asks for this ADR. It amends ADR 0045's allow list.

## Decision

1. **The rule for a new row.** An operation is classed `read` only when it can't change data in any system and can't send what a run read to an address the workflow doesn't write out in full. Every other operation of the same block stays `off`. A block that needs a key keeps the `no_platform_key` flag until a key exists.

2. **The blocks this ADR classes,** each for the versions the catalogue holds. The table names operations by n8n's own ids, as `orchestration/node_classes.json` does:

   | Block | Versions | Classed `read` | Stays `off` |
   |---|---|---|---|
   | Hacker News | 1 | every operation: `all getAll`, `article get`, `user get` | none |
   | RSS Read | 1, 1.1, 1.2 | reading the feed at the address written in the block | reading it with certificate checks off (decision 5) |
   | Extract from File | 1, 1.1 | every operation, which only turns a file the run already holds into data | none |
   | Google Drive | 3 | `drive get`, `drive list`, `file download`, `fileFolder search` | `drive create`, `deleteDrive` and `update`; `file copy`, `createFromText`, `deleteFile`, `move`, `share`, `update` and `upload`; every `folder` operation; every custom API call |
   | Google Drive | 1, 2 | `drive get`, `drive list`, `file download`, `file list` | `drive create`, `delete` and `update`; `file copy`, `delete`, `share`, `update` and `upload`; every `folder` operation |
   | Google Sheets | 3 to 4.7 | `sheet read` (Get Row(s)) | `sheet append`, `appendOrUpdate`, `clear`, `create`, `delete`, `remove` and `update`; every `spreadsheet` operation |
   | Google Sheets | 1, 2 | `sheet read` (Get Row(s)) | `sheet append`, `clear`, `create`, `delete`, `lookup`, `remove`, `update` and `upsert`; every `spreadsheet` operation |

   Google Sheets has no separate operation that gets a sheet: Get Row(s) is its only read. Its `lookup` in versions 1 and 2 stays off.

   **RSS Read's trigger is not classed.** The checker walks paths only from Schedule, Start from the Portal, Manual and Error. A classed trigger would start a path the checker never walks, so the blocks after it would escape the yes-before-writes and ours-first checks. Unclassed, a draft that uses it keeps the `operation_off` flag.

   The builder checks each row against the catalogue's resources and operations, and leaves out any operation the table doesn't name.

3. **What a classed read may send.** A classed read may send data from the run to the block's own service, such as a Hacker News article id or a Google Drive search taken from the run, as a Jira search by JQL does today. That is allowed because the service's address is fixed and written out, so what the run sends can reach only that service.

4. **The address a read calls.** A block that calls the address written in it (today only RSS Read, its `url`) is held to two new rules:
   - **`address_by_expression`.** The run's data picks the address. An expression there could send what a run read to any address, so the block can't run, and no Approver may accept it.
   - **`address_not_public`.** The written address must be http or https to a public host. The checker refuses an IP address in any range that isn't public (private, loopback, link-local, shared, multicast and the like), the cloud's own addresses (Azure's platform address 168.63.129.16, and 169.254.169.254), short forms that a web address parser reads as an IPv4 address (such as 127.1 or 0x7f000001), and names that mark a private network (one word such as `postgres`, a name with a part `internal`, `local` or `localhost`, or one under `arpa`). An IPv6 address that carries an IPv4 one (mapped, NAT64 or 6to4) is judged by that IPv4 address, and any other IPv6 address is public only inside 2000::/3. The checker judges the host as written and never looks a name up. The block can't run, and no Approver may accept it.

   Both rules also hold in `unchecked()`, so test runs, going live and the key sweep refuse such a version whatever the platform says.

5. **RSS Read with certificate checks off.** When `options.ignoreSSL` is on, the block is off with `operation_off`. When an expression sets it, the block is off with `picked_by_expression`. That is how the class file already treats a parameter that picks what a block does (`by`): a choice its row classes off gets `operation_off`, and an expression gets `picked_by_expression`. The row names the switch in a new field, `insecure`. A feed read with certificate checks off takes its items from any server on the way, so it isn't a plain read. As with any operation that is off, two Approvers may accept it.

6. **What this ADR does not class.**
   - **HTTP Request stays off.** It can send what a run read to any address (P6 Q5). A narrower rule for a GET whose address, query, headers and body hold no expression is a later ADR, with its own review.
   - **The GitHub trigger stays off.** Turning it on creates a webhook in the repository, which is a change in GitHub, and it needs n8n reachable from the internet.
   - **Code stays as ADR 0051 and spike P9 left it.**

7. **Tests.** Each new row gets a checker case: its read operation grades with no `operation_off`, and one of its `off` operations still gets `operation_off`. Each address form that decision 4 refuses gets a case, and so does RSS Read with `options.ignoreSSL` on or set by an expression.

## Known limit

The address check reads only the written host. A public name that leads inside the network, such as `10.0.0.4.nip.io`, or a public feed that redirects to an address inside, would still be fetched. The fix is n8n's own SSRF protection (`N8N_SSRF_PROTECTION_ENABLED`, see ADR 0051 spike P9 item 4 and ADR 0056), with platform-api's and the mocks' addresses allowed. That is a follow-up unit, with its own check on a running n8n. Until it lands, an RSS Read version still needs an Approver's set-up approval, and RSS Read must not go live in DevNet. The amendment of 3 Dec 2026 below turns it on and says what is left.

## Considered options

- **Build ADR 0051's step 10 first, so two Approvers can accept `operation_off`.** Not chosen as the first step. It is still needed for blocks that change data, but making two Approvers accept a block that only reads Hacker News is the noise principle 2 warns against. Step 10 stays in ADR 0051's order, and the sponsor hears first.
- **Class whole blocks.** Rejected. Google Drive and Google Sheets can delete and share, so only their read operations are classed.

## Amended on 3 Dec 2026: n8n's own SSRF protection is on

We read n8n 2.42.6 in our image (`wab/n8n:dev`) and ran RSS Read, Hacker News and our Tell block on a throwaway n8n from that image, with the protection on, with n8n's own list only, and off, and twice more behind a proxy on a network with no way out, as `deploy/compose.lockdown.yaml` runs n8n ([the evidence](../evidence/2026-12-03-n8n-ssrf-protection/README.md)).

What n8n does:

1. **The settings.** `N8N_SSRF_PROTECTION_ENABLED` turns it on. It is off unless set. `N8N_SSRF_BLOCKED_IP_RANGES` lists the ranges it refuses, and the word `default` in it stands for n8n's own list: the private ranges, loopback, link-local, 0.0.0.0/8, 192.0.0.0/24, 198.18.0.0/15 and the three documentation ranges, and `::1`, `fe80::/10` and `fc00::/7`. `N8N_SSRF_ALLOWED_IP_RANGES` lets addresses through, and `N8N_SSRF_ALLOWED_HOSTNAMES` lets names through (`*.` for every name under one). An allowed name skips the address check altogether. `N8N_SSRF_BLOCKED_HOSTNAMES` refuses names. (`@n8n/config` `dist/configs/ssrf-protection.config.js`, `@n8n/backend-network` `dist/ssrf/ssrf-protection.service.js`.)
2. **What it covers.** A block's calls through `helpers.httpRequest`, through the older `helpers.request`, and with a key (`httpRequestWithAuthentication`, `requestWithAuthentication`, OAuth1, and OAuth2 with its token refresh) all go through n8n's `OutboundHttp`, whose policy follows the switch (`n8n-core` `request-helpers/factory.js`, `legacy-request-adapter.js`, `authentication.js`, `oauth.js`). n8n resolves the host itself before the call and refuses it if any address it gets is in a blocked range, then checks again as it connects, so a name that changes its answer in between is caught too. On each redirect it checks the new host again: a written address at once, a name as it connects (`dist/http/axios/utils.js`, `getBeforeRedirectFn`). n8n's own calls, such as its license and telemetry, use a policy that ignores the switch.
3. **RSS Read is covered.** It fetches the feed with `helpers.httpRequest` and hands the text to rss-parser's `parseString`, which makes no call of its own (`n8n-nodes-base` `dist/nodes/RssFeedRead/GenericFunctions.js`). With the protection on, RSS Read refused a server inside the network by its Docker name, by a public name that resolves to it (`172.31.250.10.nip.io`), by its address, as an IPv4-mapped IPv6 address, n8n's own host written `0x7f000001`, and a feed that redirected to each of the first three. The inside server got no request. With it off, all six reads of that server reached it.
4. **n8n's own list misses ranges the checker refuses.** With it alone, n8n tried `100.100.0.1`, inside the range Container Apps keeps for itself, and Azure's platform address `168.63.129.16`.

What we chose:

- **The protection is on** for the platform's n8n and the simulation n8n, in `deploy/compose.yaml` (so also in the e2e and lock-down stacks laid over it), `deploy/compose.simulation.yaml`, and both n8n apps in Terraform. The blocked list is `default` plus what decision 4's checker also refuses: `100.64.0.0/10`, `168.63.129.16/32`, `224.0.0.0/4`, `240.0.0.0/4`, `::/128`, `ff00::/8`, `64:ff9b::/96` and `2002::/16`. With it, n8n refused both addresses of item 4.
- **Each n8n allows by name only the hosts its blocks must call, and nothing by range.** The platform's n8n allows our API's host (`platform-api` locally, `WAB_API_URL`'s host on Azure). The simulation n8n allows the gateway and mock GitHub, and in compose also `slack.com`, which mock Slack answers to there. The e2e stack allows `platform-api`, `mock-github` and `slack.com`. Our Tell block reached the stand-in for our API with its name allowed, and was refused without it. An n8n key pointed at another service on the stack (`N8N_KEY_GITHUB_URL`, `N8N_KEY_JIRA_URL`) needs that service's name added.
- **Public hosts still work.** With the protection on, RSS Read read GitHub's release feed for LangGraph, and Hacker News, which uses the older helper and is redirected from http to https, read its article. Teams, Slack, Gmail, Outlook, Jira, GitHub and the Google blocks call public hosts through the same helpers, so they should pass the same way. The probe ran none of them, since each needs a key.
- **The setting can't drop silently.** `scripts/n8n-guards.sh` (in CI) checks that every compose stack and Terraform keep it on with one blocked list, and that each n8n allows only its API's host and its own stack's mocks. `scripts/simulation_isolation.py` checks the simulation's allowed names are its own hosts. Terraform's tests check both apps.

What is left:

- **An allowed name passes on every hop.** A public feed that redirects to our API's address reaches it, without the node key our blocks send. On Azure that address is public already. Locally and in DevNet it is not.
- **DevNet.** Behind a proxy, n8n still resolves each host itself before it calls the proxy. The lock-down network has no outside DNS, so there every public call by n8n's own blocks failed, while our blocks still reached our API. With the protection off behind the same proxy, the proxy fetched every inside address for n8n. So DevNet must give n8n DNS for public names, and RSS Read must still not go live in DevNet until that is checked there.
- **ADR 0056's redirect case is now live behind a proxy.** With the protection on and a proxy set, n8n follows redirects itself, one hop at a time, so the GET that follows a POST's 303 gets the 30 s read limit, as ADR 0056's note of 25 Nov said. Our blocks follow no redirect, and n8n's notice blocks send through the older helper, which follows none after a POST (ADR 0056). A classed block that writes through `helpers.httpRequest` could still meet it. We did not check each one. Only the lock-down stack and DevNet set a proxy.
- **A written IPv6 address** fails in RSS Read on 2.42.6 with or without the protection ("Invalid port in url"), so the probe could not show such a call being attempted.
- **The bootstrap does not check this setting** on the running n8n, as it checks the guards of ADR 0051. The checks above read the files, not the running n8n.
- **Azure gets it with the next deploy,** which the team lead approves. This amendment does not change what an RSS Read version needs before it is set up. The team lead decides that.

## Amended on 3 Dec 2026 (DG-NET): n8n calls our API at a door of its own

This replaces the allowed name in the list above. The allow list made every route of platform-api reachable from any block, with any header, which locally and in e2e meant acting as any person with `X-Dev-User`.

- **The door.** n8n's `WAB_API_URL` and platform-api's are the same address, and platform-api also listens on its port. A request there gets only `/internal/v1/n8n/` and the practice Jira's REST API, which n8n's own Jira block reads with its browse-only key, and Not Found for the rest. The door goes by the address and port the connection reached, never the Host header, which n8n lets a block write and SSRF protection never reads (`platform_api/n8n_door.py`).
- **Compose.** n8n calls `http://blocks-api:8001`. `blocks-api` is platform-api's alias on the `blocks` network, which only the two sit on and which has no way out, so every port at that address is the door. `WAB_API_OWN_NETWORK=true` stops platform-api's start when the name finds no address of its own. n8n allows only `blocks-api`, and no longer `platform-api`. `scripts/n8n-guards.sh` checks all of it.
- **Azure.** n8n calls `http://platform-api:8001`, a port opened inside the environment alone, as n8n's broker is, in plain HTTP inside the environment. Container Apps has no network the two share alone, and its ingress picks the app by the Host header, so a block can reach any app with ingress, platform-api's public listener included. So every such app must refuse a caller without its own key, and `infra/envs/dev/tests/n8n.tftest.hcl` fails until a new app says how in `callers_need_a_key`.
- **What is left.** Blocks that aren't HTTP, such as Postgres, are outside SSRF protection, and n8n shares the default network with the platform's PostgreSQL. `platform_addresses.py` lists the platform's own addresses for DG9 and DG10 to stop them, and nothing calls it yet.
