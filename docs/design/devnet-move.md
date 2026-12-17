# Moving the app into DevNet

CODESparks works inside DevNet, NCS's private network, where the company's GitLab, Jira, Confluence and Azure live. We build and prove the app on the open internet first (ADR 0005), so the move into DevNet comes later. This note lists what each part of the app needs in DevNet, the questions only NCS can answer, the choices we hold to now so the move stays small, and how we test the move before we have DevNet access.

It was first written on 29 Oct 2026 from a check of the repo at commit `9ab68f5`. It was brought up to date on 16 Dec 2026 from `main` at `4ea51a6b` (issue #518). [What changed since 29 Oct](#what-changed-since-29-oct) lists the differences.

## What each part needs in DevNet

| Part | In DevNet | What it needs |
|---|---|---|
| Portal, platform-api, agent runtime, n8n, PostgreSQL | Moves as is | Each is a container pinned by digest (ADR 0006). The Portal serves its own fonts and code (ADR 0014). NCS needs an internal registry for our images, and https certificates, because sign-in needs https (ADR 0018). |
| n8n's task runner | Moves as is, gains a fence | Code blocks run in `n8n-runners`, which holds none of n8n's secrets (ADR 0051). On Azure today it has open egress, because the Container Apps environment has no virtual network. Inside DevNet's network it should reach only n8n's broker. |
| Sign-in | Moves with settings | NCS IT registers our app in NCS's Entra tenant (ADR 0018). The Admin, Operator and Approver roles live in our People list, and the first deploy names the first Admins, Operator and Approvers (ADR 0030, ADR 0069). Act as must stay off: platform-api refuses it unless the Portal's host is a listed test host (ADR 0069). |
| Jira | Moves with settings | One adapter speaks Jira's REST API, Data Center (v2) or Cloud (v3), and the practice Jira speaks the same API (ADR 0035). The move sets `JIRA_BASE_URL`, `JIRA_API_FLAVOR` and a token, and the contract suite runs against the real Jira first. It fails 5 tests against Jira Cloud today (issue #341). Data Center has not been tried for real. On Settings, Systems an Admin adds a Data Center key, a personal access token, which our reads and n8n's Jira block use (ADR 0079). Our own ticket write still uses `JIRA_BASE_URL` and `JIRA_API_TOKEN`. |
| Confluence | Moves with settings | An adapter reads pages and checks that a page or space a workflow writes to still exists (`orchestration/confluence_rest.py`, ADR 0067). Cloud and Data Center share its API. Signing in from our app, not with a pasted key, is lane 1's ADR 0071 (issue #514). |
| GitLab | Moves with settings, needs a real test | GitLab is one of the 21 systems on Settings, Systems, as an n8n key with its own server address. Its key form, connection test and n8n's block work against a stand-in with a company certificate (`scripts/company-certificates/check.py`). Nothing has run against a real self-managed GitLab yet. |
| Company certificates | Moves with a setting | `COMPANY_CERTIFICATES` gives platform-api and n8n the certificates of NCS's own authority, on top of the public ones (ADR 0071). No setting skips the check. The agent runtime doesn't get it, because it calls only public sites and platform-api. It needs it too if NCS's proxy opens traffic, or if a watchlist source or the AI model moves to a server with a company certificate. |
| Systems n8n's own blocks call | Needs routes | n8n's own Jira, GitHub, Slack and other blocks call each system directly with the key on Settings, Systems (ADR 0045, ADR 0061). Each key may reach only its own system's host. Inside DevNet, n8n needs a route to every system a live workflow uses, and each system's host name in `PRIVATE_SYSTEM_HOSTS`, which platform-api and n8n both read. |
| Live checks | Moves with settings | Once a day and before each run, the platform asks each system whether a live workflow's writes still fit, as the account that writes (ADR 0067). It only reads, but it needs the same routes as the workflow. |
| Azure | Needs Terraform work | Our Terraform opens PostgreSQL to Azure's services (`infra/modules/postgres/main.tf`), and gives Key Vault, Cosmos DB and the registry no network filter. NCS will very likely require a private network, with private endpoints for each service. The Container Apps environment can't join a virtual network after it is made, so the move makes a new environment, with new app addresses (`infra/README.md`, "Known risk"). |
| Cosmos DB | Likely fine, with a fallback | NCS's Azure must allow it on a private endpoint. If it does not, set `ACTIVITY_READER=postgres`, and the app reads its activity log from PostgreSQL, which keeps every event (ADR 0031). The restore drill showed the copier fills an empty Cosmos DB container again from PostgreSQL by itself ([evidence](../evidence/restore-drill/README.md)). |
| AI model | Must change | The Planner runs on Claude Sonnet 5.5 through the AI Singapore gateway, on the public internet (ADR 0048). Which provider after handover is still open (ADR 0032, proposed). Azure OpenAI in NCS's own Azure is the likely choice. |
| Teams | Half works | Approval cards and Tell notices go out through the team's own Power Automate flows, whose hosts are listed in `TEAMS_FLOW_HOSTS` (ADR 0036, ADR 0063). That needs only calls out from DevNet to Power Automate. The card's button opens our approval page, where the Approver decides under their own sign-in (ADR 0009). Approve buttons that call back into our app would need Microsoft to reach an address inside DevNet. |
| Software watchlist sources | Needs a route out | GitHub, Maven Central, the npm registry, NVD, OSV, endoflife.date and CISA's list are public sites (ADR 0025). Maven, npm, OSV and NVD each read their address from a setting (`MAVEN_REPO_BASE`, `NPM_REGISTRY_BASE`, `OSV_API_BASE`, `NVD_API_BASE`), so an internal mirror can stand in. Our address guard ignores proxies today (ADR 0022). |
| Langfuse | Needs a VM | We host Langfuse ourselves, so traces stay inside (ADR 0050). On Azure it runs on one small VM with its own disk, because ClickHouse needs one. Its sign-in needs its own Entra app. Its judge calls an AI model, as the Planner does. It is off on Azure today. |
| The simulation n8n | Moves with the network | It tries each workflow on mock systems in a second n8n, in its own virtual network, holding no real key (ADR 0054). It is off on Azure today. In DevNet it needs Azure's own service tags for images, identities and logs, as `infra/envs/dev/simulation.tf` lists them, and no route to any real system. |
| Code and CI | Moves at handover | The code is on GitHub with GitHub Actions. NCS uses GitLab, so the pipeline becomes GitLab CI. Every scan already runs in a container, so the jobs carry over. |

## What NCS needs to answer

Each answer settles one or more rows above. The sponsor can forward the questions to NCS IT. None was answered as of 18 Dec 2026.

1. Can we run containers in NCS's Azure inside DevNet? Does it allow PostgreSQL and Cosmos DB on private endpoints? This settles Azure and Cosmos DB.
2. Which AI model service may DevNet call, and with which data? This settles the AI model.
3. Are Jira, Confluence and GitLab the self-hosted editions? Can a service account get a token for each, and do they use company certificates? If they do, we need:
   - one PEM file with the authority's root certificate and every certificate between it and the servers, but no private key;
   - the date each one ends, and who gives us the next one. Settings, Systems warns an Admin from 14 days before one ends. An expired one doesn't stop the platform, but calls to each system that needs it fail until the file is replaced and both services restart;
   - whether each server sends the certificates in between, and whether the root says which key signed it and what it may sign, because platform-api refuses one that doesn't;
   - each system's whole host name, with its port.

   This settles Jira, Confluence, GitLab and the systems n8n's blocks call.
4. Can an app in DevNet call Power Automate? Can Microsoft reach an address inside DevNet? This settles Teams.
5. Is there a proxy out to the internet, and could it allow the watchlist's sources? Does the proxy keep its own allow list? Does it open https traffic and sign it again with a company certificate? Must calls to systems inside DevNet go round it? We build nothing for the proxy until this is answered. This settles the watchlist sources and the address guard.
6. Is there an internal container registry and a package mirror for Python and npm? This settles how images get into DevNet.
7. Who registers Entra apps for us, the platform's and Langfuse's, and can we have one group for the people who may sign in (ADR 0029)? This settles sign-in and part of Langfuse.
8. Which AI model may Langfuse's judge call? It is the same answer as question 2. This settles part of Langfuse.
9. May we run one Linux VM with its own disk inside DevNet? This settles the rest of Langfuse.
10. Where does the code live after handover, and who owns it? This is already open with the sponsor, and it settles code and CI.

## Choices we hold to now

These keep the move small, whatever NCS answers. [The rebuild plan](rebuild-plan.md) carries each one.

1. **A Teams message with a link is the baseline.** Every approval request in Teams links to the run page, where the Approver decides under their own sign-in (ADR 0009). Approve buttons inside Teams are an extra that can wait for NCS's answer to question 4.
2. **Every outside address is a setting.** New code reads each host from a setting and never writes one into the code. Today the agent runtime reads `GITHUB_API_BASE`, `AGENT_MODEL_BASE_URL`, `PLATFORM_JIRA_URL` and the four watchlist source addresses, platform-api reads `JIRA_BASE_URL` and `CONFLUENCE_BASE_URL`, each system's address is on Settings, Systems, and sign-in reads the `OIDC_*` settings. Two places name a host on purpose. The known AI providers are a list in git that a PR reviews (ADR 0022). The watchlist links each row to its public GitHub releases page. Teaching the address guard to use a proxy waits for the answer to question 5, because a proxy with its own allow list needs a different guard from one without.
3. **The PostgreSQL reader keeps working.** A setting picks whether the activity log's readers use Cosmos DB or PostgreSQL. CI tests both.
4. **Every CI step runs in a pinned container.** Then each job carries over to GitLab CI unchanged.
5. **n8n makes no call of its own to the internet.** `N8N_DISABLED_MODULES=mcp-registry` stops its call to `api.n8n.io`, and `docs/evidence/devnet/n8n-proxy.test.sh` checks that n8n starts and stays healthy with no network (issue #86).

## Test the move before we have DevNet access

The lock-down test runs the stack with no route to the internet except a proxy that allows only the listed hosts. Then it records what still works and what breaks. It needs no DevNet access, only room on the Docker disk. It ran on 31 Oct 2026, and the result is in [docs/evidence/devnet/](../evidence/devnet/lockdown.md):

- The Software watchlist check ran to Done through the proxy, and every call to a host off the list was refused.
- Connecting the AI model broke, even though its address was on the list.
- n8n's own Node code ignores the proxy settings, so a call from n8n to an outside host got no answer. Any n8n block that calls a system outside DevNet needs a direct route, not the proxy.

The allow list starts with the hosts the app calls today:
- Entra ID sign-in;
- GitHub's API;
- the AI model's address.

The watchlist's other sources join when they are built.

**The test is out of date.** Since 31 Oct, n8n's own blocks call systems directly (ADR 0045), live checks call each system (ADR 0067), Teams goes through Power Automate (ADR 0063), and the task runner, Langfuse and the simulation n8n were added. Run the lock-down test again with these, and add Power Automate's host to the allow list.

## The move itself

Each step starts once NCS answers the question it depends on.

- Copy our images and n8n's into NCS's registry, and build from NCS's package mirror (question 6).
- Change the Terraform to a private network with private endpoints, in a new Container Apps environment (question 1).
- Register the Entra apps in NCS's tenant and get https certificates (question 7).
- Point the AI model at the service NCS allows (question 2).
- Point Jira, Confluence and GitLab at NCS's own, with their settings and keys, and run the Jira contract suite against it first (question 3).
- Give n8n a route to each system a live workflow uses. Set `PRIVATE_SYSTEM_HOSTS` to their names and `COMPANY_CERTIFICATES` to the company's certificates (question 3).
- Set the proxy and the address guard for the watchlist's sources (question 5).
- Move the code to GitLab and the pipeline to GitLab CI (question 10).

## What changed since 29 Oct

- **New rows:** n8n's task runner, the systems n8n's own blocks call, live checks and the simulation n8n.
- **Confluence:** from "no code yet" to an adapter that reads and checks.
- **GitLab:** from "new work" to a system on Settings, Systems that nobody has tried against a self-managed server.
- **Teams:** from a bot to Power Automate flows, which need only calls out.
- **AI model:** the Planner now runs on Claude Sonnet 5.5 (ADR 0048). The handover choice is still open.
- **Sign-in:** the Admin role and Act as (ADR 0069).
- **Choice 5:** n8n makes no call of its own.
- **The lock-down test:** its result and what it now misses.
