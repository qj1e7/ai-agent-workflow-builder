# Keys on Systems on n8n 2.42.6 (spike P10, DG-S1)

Path: docs/evidence/prototypes/p10-system-keys/findings.md

This answers DG-S1 of [the deploy gate plan](../../../design/chat-first/DEPLOY-GATE-PLAN.md). Can Settings, Systems ([ADR 0061](../../../adr/0061-the-only-approval-is-at-deploy-to-live-and-an-approval-switch-in-settings-can-turn-it-off.md), section 4) draw one form for any of the sketch's 21 systems from what n8n says, test the key, sign in to Microsoft with no person in n8n, and keep a key that n8n refreshed? It also records the four checks the plan's safety review asked for (B1, B2 and M4), run on the same stack.

**How each answer was found.**

- OBSERVED means the harness in `harness/` saw it on a throwaway n8n 2.42.6 (`wab/n8n:dev`, image `067344a76a0d`, built from `deploy/n8n/Dockerfile`), with a stand-in for every system. The file in `raw/` holds the request and n8n's answer. `harness/check.sh` runs it again.
- READ means it was read in n8n 2.42.6's own code, copied out of the same image. Files are named from `/usr/local/lib/node_modules/n8n/dist/`.

**The machine was short of memory.** Other stacks shared the Docker VM (7.6 GB and 16 CPUs, load average 30 to 75, 0.7 to 1.2 GB free). Its kernel killed n8n (exit 137, `OOMKilled=true`) several times, during an early perf run, a go-on run and one boot, and n8n logged `getaddrinfo EAI_AGAIN` and "Expression timed out after 5000ms". The harness now starts n8n again when that happens and says so in the lane file. No answer below rests on a run that n8n didn't finish. The perf numbers carry this load.

## Answers

| # | Question | Answer | How it was found |
|---|---|---|---|
| Q1 | Can the Portal draw each system's form from `GET /api/v1/credentials/schema/{type}`? | **No, not from that alone.** It gives each field's name, JSON type, choices, a `required` list and if/then conditions. It gives no label, no secret mark and no default. It keeps only the first field and the first value of each "show" condition, and drops "hide" conditions. Nothing marks `apiToken` as secret. **Yes from n8n's full description**, `GET /types/credentials.json`. n8n gives it only to a signed-in user (401 without a session), so platform-api reads it with the owner session it holds. It has each field's label, `typeOptions.password`, default, placeholder and display conditions. A child type lists only its own fields, so the Portal merges the parents' fields as n8n does. | OBSERVED: `raw/l2-jira-schema.txt`, `l3`, `l4`, `raw/l5-all-schemas.txt`. READ: `public-api/v1/handlers/credentials/credentials.utils.js` lines 56 to 207 (`toJsonSchema`), `public-api/v1/controllers/credentials.public.controller.js` line 262 (hidden fields dropped), `credentials-helper.js` lines 194 to 221 (parents merged). |
| Q2 | What does n8n say to made-up data? | Every type takes made-up data (21 of 21 answered 200). An unknown field is refused, 400 `request.body.data is not allowed to have the additional property "p10Unknown"`. A wrong JSON type is refused, 400 `request.body.data is not of a type(s) string`. **Empty data is taken for 15 of the 21 types.** Only Datadog, Notion, ServiceNow, Slack and Trello refuse it (`requires property "apiKey"`), because n8n marks few fields required, and none of Jira's three. So n8n's check won't catch a missing field. | OBSERVED: `raw/create-and-test-all.txt`. |
| Q3 | Which types have a connection test through the route that `orchestration/n8n.py:1350 test_credential` calls? | 15 have a real one, which passed a good key and failed a bad one. The five sign-in types (Teams, Outlook, Google Sheets, Salesforce and Confluence) only check that a token is stored, call nothing, and say "This OAuth2 credential was not connected to an account." **PagerDuty has none**, and n8n says "No testing function found for this credential." A wrong Linear key makes n8n's API answer **HTTP 500** "Internal server error", not `status: Error`, so `test_credential`'s `_expect` raises. Under the load above, a test sometimes answered "Expression timed out". One GitLab test in `raw/perf.txt` did, and so did one Jira test, after 41 seconds, in an earlier run that isn't kept. n8n 2.42.6 works out a key's address in an isolated VM with a 5 second limit. | OBSERVED: `raw/create-and-test-all.txt`, `raw/l6-bad-key.txt`, `raw/perf.txt`. READ: `services/credentials-tester.service.js` lines 79 to 141 (a sign-in type's test is `hasAccessToken`) and lines 190 to 197 ("No testing function"). |
| Q4 | Can `microsoftTeamsOAuth2Api` sign in with no person in the platform's n8n? | **Yes, in two ways, both through platform-api.** n8n's sign-in sends the person's browser back to `{N8N_EDITOR_BASE_URL}/rest/oauth2-credential/callback`. (A) Their browser alone, with no n8n session, gets "Unauthorized", and nothing is saved. (B) The same address, relayed by platform-api with the owner's n8n session, gets "Connection successful", and the test passes. (C) platform-api runs the sign-in itself and writes the token into the key (`PATCH /api/v1/credentials/{id}` with `oauthTokenData` and `isPartialData`), and the test passes. n8n's `N8N_SKIP_AUTH_ON_OAUTH_CALLBACK=true` lets the browser alone finish (A). That is not proposed, because it drops n8n's check that the person who finishes the sign-in is the one who started it. n8n set no browser-binding cookie, only `n8n-auth`. | OBSERVED: `raw/l7-oauth.txt`, `raw/l7-oauth-skip-auth.txt`. READ: `oauth/oauth.service.js` lines 310 to 362 (`decodeCsrfState` needs `req.user.id` to be the user who started, unless skip-auth is on), `controllers/oauth/oauth2-credential.controller.js` line 163 (`allowUnauthenticated`). |
| Q5 | Does a token refresh move `updatedAt` (P9), and can `_vouched` keep the key? | **Yes, it moves, and trunk's `_vouched` would delete the key**, at the sign-in and at every refresh. The sign-in moved `updatedAt` after the key was made. Two runs with a working token left it. The third run's 401 made n8n refresh, and it moved again. The proposed rule below kept the key through the refresh, and still refused two changes someone else made. A Jira key used in a run and tested kept its `updatedAt`. | OBSERVED: `raw/l8-refresh.txt`, which runs trunk's `_vouched` from `platform-api/src/platform_api/orchestration/n8n_credentials.py` as it is. |
| Q6 | P8 Q5 again: can any workflow in the owner's project use any key there? | **Confirmed.** A workflow made later, naming the key by its id and a wrong name, ran with it, and the stand-in saw the key. So "on the deployed version's blocks only" is something the platform does, not something n8n enforces. Also, **an HTTP Request block set to a key's credential type sends that key to any host it can reach**. The Jira key went to `api.notion.com`. Setting the key's own "Allowed HTTP Request Domains" (`allowedHttpRequestDomains: domains` and `allowedDomains`) through the public API stopped that, and the key still worked on its own host. | OBSERVED: `raw/l9-any-workflow.txt`, with the execution ids. |
| Q7 | Does a fixed id survive delete and remake? | Yes. `wab-sys-jira-a1b` (16 characters) was made and tested ok. A second make with the same id got 409. It was deleted, made again with the same id, and tested ok. A 17-character id is refused, 400 `request/body/id String must contain at most 16 character(s)`, as P8 Q13 found. | OBSERVED: `raw/l10-fixed-id.txt`. |
| Q8 | How long from create to the test's answer? | See "Time to test a key". | OBSERVED: `raw/perf.txt`. |

## The systems the generic form can't draw as the sketch does

The form draws 16 of the 21 from n8n's full description, with no code per system. These five can't be drawn as the sketch draws them:

- **Microsoft Teams and Outlook.** The sketch shows no fields, only "Sign in with Microsoft". n8n asks for an Entra app's client ID and secret (or a certificate), then the sign-in, and shows its Authorization URL and Access Token URL as fields a person can change. The platform must fill in the app's ID and secret itself and finish the sign-in (Q4, B or C).
- **Google Sheets** ("Sign in with Google") and **Salesforce** ("Sign in with Salesforce"). They need the same things, a Google or Salesforce app's client ID and secret, then a sign-in. Their sign-in addresses are fixed in n8n.
- **Confluence.** The sketch asks for a web address, an email and an API token. n8n's only Confluence key is `confluenceCloudOAuth2Api`, an Atlassian sign-in with an app's client ID and secret. n8n 2.42.6 has no Confluence key that takes an API token.

Three more draw, with something the Portal must say:

- **PagerDuty** has no connection test, so Test connection can't pass.
- **Datadog** has a key type but no n8n block. Only an HTTP Request block can use the key.
- **ServiceNow and Zendesk** ask for a subdomain, not an address. n8n builds `https://{subdomain}.service-now.com` and `https://{subdomain}.zendesk.com`, so an instance on its own domain, as on DevNet, can't use these keys.

## What each key asks, and where its address lives

"Address in the key" says whether a person can point the key somewhere else. ADR 0061, section 4, draws its line there, between systems that can keep their key in n8n and systems that need the write proxy.

| System | n8n type | The form at start | Address in the key | Test |
|---|---|---|---|---|
| Jira | `jiraSoftwareCloudApi` | Email, API Token (secret), Domain | **any address** (`domain`) | yes |
| GitLab | `gitlabApi` | Gitlab Server, Access Token (secret) | any address (`server`) | yes |
| Microsoft Teams | `microsoftTeamsOAuth2Api` | Client ID, Client Secret (secret), Authorization URL, Access Token URL, and others | **sign-in and token addresses can be changed** | token stored only |
| Slack | `slackApi` | Access Token (secret), Signature Secret (secret) | none | yes |
| ServiceNow | `serviceNowBasicApi` | User, Password (secret), Subdomain | `*.service-now.com` only | yes |
| Zendesk | `zendeskApi` | Subdomain, Email, API Token (secret) | `*.zendesk.com` only | yes |
| Confluence | `confluenceCloudOAuth2Api` | Client ID, Client Secret (secret), and others | none | token stored only |
| Google Sheets | `googleSheetsOAuth2Api` | Client ID, Client Secret (secret), and others | none | token stored only |
| Notion | `notionApi` | Internal Integration Secret (secret) | none | yes |
| Airtable | `airtableTokenApi` | Access Token (secret) | none | yes |
| PagerDuty | `pagerDutyApi` | API Token (secret) | none | **none** |
| HubSpot | `hubspotAppToken` | Service Key (secret) | none | yes |
| Outlook | `microsoftOutlookOAuth2Api` | as for Teams | **sign-in and token addresses can be changed** | token stored only |
| Linear | `linearApi` | API Key (secret), Signing Secret (secret) | none | yes, but a wrong key answers HTTP 500 |
| Asana | `asanaApi` | Access Token (secret) | none | yes |
| Trello | `trelloApi` | API Key (secret), API Token (secret), OAuth Secret (secret) | none | yes |
| Salesforce | `salesforceOAuth2Api` | Client ID, Client Secret (secret), Environment Type, and others | none | token stored only |
| Datadog | `datadogApi` | URL, API Key (secret), APP Key (secret) | any address (`url`) | yes |
| Sentry | `sentryIoServerApi` | Token (secret), URL | any address (`url`) | yes |
| Postgres | `postgres` | Host, Database, User, Password (secret), and five more, among them SSH Tunnel | any host, **outside SSRF protection** | yes |
| GitHub | `githubApi` | Github Server, User, Access Token (secret) | any address (`server`) | yes |

ADR 0061 lists "the Jira Cloud key" among keys that carry no address of their own. In n8n 2.42.6 it carries one. Its `domain` takes any address, and the harness pointed it at the stand-in. The sign-in forms also show n8n's "Ignore SSL Issues (Insecure)". Postgres shows "Ignore SSL Issues (Insecure)" and "SSH Tunnel". A form drawn as n8n describes it offers these to every Operator.

## Time to test a key

Each pair is `POST /api/v1/credentials` then `POST /api/v1/credentials/{id}/test`, against the stand-in, 20 pairs a system, the systems shuffled in each round, each key deleted after. The stand-in answers in about a millisecond, so these numbers are n8n's own time on this machine, not a real system's. A real system adds its own round trip. Trunk's baseline is 20 tests of `wab-jira-read` through the same route, with a median of 0.052 s and a p95 of 0.057 s.

| System | Median s | p95 s | Max s | Budget (p95 + 1 s) | Over 5 s at p95 | Answers |
|---|---|---|---|---|---|---|
| airtable | 0.078 | 0.161 | 3.308 | 1.16 | no | 20x 200 OK: Connection successful! |
| asana | 0.076 | 0.502 | 4.361 | 1.50 | no | 20x 200 OK: Connection successful! |
| confluence | 0.040 | 0.068 | 0.516 | 1.07 | no | 20x 200 Error: This OAuth2 credential was not connected to an account. |
| datadog | 0.074 | 0.124 | 0.210 | 1.12 | no | 20x 200 OK: Connection successful! |
| github | 0.072 | 0.109 | 7.850 | 1.11 | no | 20x 200 OK: Connection successful! |
| gitlab | 0.070 | 0.116 | 6.459 | 1.12 | no | 19x 200 OK: Connection successful!; 1x 200 Error: Expression timed out |
| hubspot | 0.077 | 0.137 | 9.088 | 1.14 | no | 20x 200 OK: Connection successful! |
| jira | 0.075 | 0.185 | 5.284 | 1.19 | no | 20x 200 OK: Connection successful! |
| linear | 0.045 | 0.517 | 1.697 | 1.52 | no | 20x 200 OK: Connection successful! |
| notion | 0.072 | 0.258 | 5.991 | 1.26 | no | 20x 200 OK: Connection successful! |
| outlook | 0.041 | 0.181 | 3.679 | 1.18 | no | 20x 200 Error: This OAuth2 credential was not connected to an account. |
| pagerduty | 0.035 | 0.051 | 0.166 | 1.05 | no | 20x 200 Error: No testing function found for this credential. |
| postgres | 0.037 | 0.082 | 0.122 | 1.08 | no | 20x 200 OK: Connection successful! |
| salesforce | 0.042 | 0.127 | 0.127 | 1.13 | no | 20x 200 Error: This OAuth2 credential was not connected to an account. |
| sentry | 0.073 | 0.135 | 1.979 | 1.14 | no | 20x 200 OK: Connection successful! |
| servicenow | 0.077 | 0.195 | 4.074 | 1.20 | no | 20x 200 OK: Connection successful! |
| sheets | 0.040 | 0.155 | 0.174 | 1.16 | no | 20x 200 Error: This OAuth2 credential was not connected to an account. |
| slack | 0.080 | 0.124 | 3.546 | 1.12 | no | 20x 200 OK: Connection successful! |
| teams | 0.045 | 0.098 | 4.508 | 1.10 | no | 20x 200 Error: This OAuth2 credential was not connected to an account. |
| trello | 0.079 | 0.205 | 0.205 | 1.21 | no | 20x 200 OK: Connection successful! |
| zendesk | 0.075 | 0.112 | 0.128 | 1.11 | no | 20x 200 OK: Connection successful! |

- **Every pair did the work.** All 420 tests answered, and the stand-in saw 279 requests during the probe: 20 for each of the 14 systems whose test calls it, less one GitLab test that answered "Expression timed out" before it called. Postgres's tests signed in to the stack's own database, and the five sign-in types and PagerDuty call nothing.
- **What bounds it.** Not profiled. The median pair took 0.03 to 0.08 s, which is n8n writing and encrypting the key, then working out the key's address and calling the stand-in. The tails, up to 9.1 s, came with the machine's load average at 30 to 55 on 16 CPUs, and one pair was timed again after the VM's kernel killed n8n (`raw/perf.txt`, line 25). A quiet machine should do better at the tail. This run doesn't show by how much.
- **For DG9.** No system's p95 is over 5 seconds, so none is too slow for the form. The budget is each system's p95 plus 1 second, at most 1.52 s here (Linear). DG9's own probe runs against the e2e stack's mocks, so this compares like with like. A real system adds its own round trip, which neither probe measures.

## The proposed vouch rule for System keys

Trunk's `_vouched` keeps a key only while its `updatedAt` equals the one n8n gave the platform's own create. n8n moves `updatedAt` when a key is signed in, and each time it saves a refreshed token (P9, and Q5 here). So trunk's rule deletes every sign-in key at the first sweep after its sign-in. The other types here never move it by themselves. None of the 21 has a `preAuthentication` step that saves a token, and the Jira control kept its `updatedAt` through a run and a test.

The record gains two columns. `fields_digest` is a hash of the fields platform-api set that are not secret, by n8n's full description. `account` is the account n8n notes at a sign-in (`accountIdentifier`, here `p10-signin@example.com`, from the token's `preferred_username`), or none. The rule, as `harness/lanes.py` `proposed_vouched` runs it:

1. As today, `refused` is empty, and the id, type, made time and project are the recorded ones. Otherwise the key is deleted.
2. If `updatedAt` is the recorded one, keep the key.
3. If the type is a sign-in type and `updatedAt` is later, read the key as the owner (`GET /rest/credentials/{id}?includeData=true`, which blanks secrets and the token). Keep it only when the hash of the fields that are not secret equals `fields_digest`, a token is stored, and the account equals `account` when one was recorded. Then move the recorded `updatedAt` on, so the sweep reads the key again only after the next refresh.
4. Otherwise delete it, as today.

What the controls in `raw/l8-refresh.txt` showed:

| Change | Trunk keeps | Proposed keeps |
|---|---|---|
| n8n refreshed the token after a 401 | no | **yes** |
| Someone pointed the token address elsewhere | no | no |
| Someone signed the key in again as another account | no | no |
| Someone changed only the client secret and signed in again as the same account | no | **yes** |

**What it can't see.** n8n blanks secrets in every read, so a change to a secret field (the client secret, or a new token for the same account) looks the same as a refresh. Making that change needs the owner's n8n login, which nobody but platform-api holds (ADR 0058). The rule costs one owner read for each refresh, not one for each sweep.

## The review's checks (B1, B2, M4)

The safety review of the plan asked for these four on n8n 2.42.6. They ran on the same stack, with the stand-in answering as platform-api for Record the run.

### R1. Do pins stop each kind of block in a test run? (B1)

The workflow is Start from the Portal, Record the run, a native Jira update, an HTTP Request POST, a Code block that POSTs through `this.helpers.httpRequest`, and an AI Agent whose model is the stand-in and whose tool is an HTTP Request Tool that POSTs. Each variant ran as a test run, started the way platform-api's `run_draft` starts one, by hand from Start from the Portal.

| Pins | n8n kept the pins | What reached the system |
|---|---|---|
| None (control) | none | the Jira update (`PUT /rest/api/2/issue/P10-1`), the HTTP POST, the Code POST and the tool's POST |
| Jira, HTTP, Code and the tool sub-node | all four | **the tool's POST** |
| Jira, HTTP, Code, the tool and the Agent | all five | nothing |

- Pins stop n8n's own write blocks, HTTP Request and Code in a test run.
- **A pin on a sub-node is taken and kept, and does nothing.** The Agent ran, called the stand-in model twice, and its tool wrote. A sub-node runs when the Agent calls it, not as a step of the run, so n8n never reads its pin.
- A pin on the Agent itself stops the Agent, its model and its tools.

So DG7's or DG10's pin rule must pin a block that has sub-nodes (an AI Agent, a chain) as a whole, and treat a pin on a sub-node as no pin. OBSERVED: `raw/r1-pins.txt`.

### R2. Does a setting on Record the run carry a run past the platform's stop? (B2)

Run by hand, Record the run, then an HTTP Request POST. The stand-in answered Record the run's call in each of the platform's three ways to stop.

| Record the run set to | 403 "This version failed the check." | 409 "The run has stopped" | 200 `goes_on: false` (quiet stop) |
|---|---|---|---|
| nothing | stops | stops | stops |
| On Error: continue (regular output) | **goes on** | **goes on** | stops |
| On Error: continue (error output), wired on | **goes on** | **goes on** | stops |
| Continue On Fail (the old setting) | **goes on** | **goes on** | stops |
| Always Output Data | stops | stops | **goes on** |
| Always Output Data and On Error: continue | **goes on** | **goes on** | **goes on** |
| Retry On Fail | stops (called twice) | stops (called twice) | stops |

Every setting the checker's `ours_set_to_go_on` names (`workflow_check.py:753 GOES_ON`) carries a run past at least one way to stop. Always Output Data turns the quiet stop into one empty item, so the next block runs. So B2's fix holds as written. `ours_set_to_go_on` must stay a stop after DG10, for every one of our blocks that calls the platform. OBSERVED: `raw/r2-go-on.txt` (execution ids there).

### R3. Does a block before Record the run run before any check? (B2, failure 2)

Trigger, then HTTP Request POST, then Record the run, with the platform refusing the version. In a test run and in a live run of a published workflow started by its webhook, the stand-in saw the HTTP Request's POST first and Record the run's call second, and the run then failed on the refusal. So `_ours_first` must count every block that is not ours, as B2 says. OBSERVED: `raw/r3-order.txt`.

### R4. What can an HTTP Request block reach? (M4)

With SSRF protection on as `deploy/compose.yaml` sets it (`N8N_SSRF_PROTECTION_ENABLED=true`, its blocked ranges, and the stand-in's names on the allow list as `compose.e2e.yaml` adds its mocks). Each address was tried in a test run and in a live run.

| Address | Test run | Live run |
|---|---|---|
| 10.0.0.1 (`http://10.0.0.1/`) | blocked by SSRF protection | blocked by SSRF protection |
| 100.64.0.1, carrier-grade NAT (`http://100.64.0.1/`) | blocked by SSRF protection | blocked by SSRF protection |
| 172.17.0.1, Docker's host gateway (`http://172.17.0.1/`) | blocked by SSRF protection | blocked by SSRF protection |
| 192.168.1.1 (`http://192.168.1.1/`) | blocked by SSRF protection | blocked by SSRF protection |
| Azure instance metadata (`http://169.254.169.254/metadata/instance?api-version=2021-02-01`) | blocked by SSRF protection | blocked by SSRF protection |
| Azure wire server (`http://168.63.129.16/`) | blocked by SSRF protection | blocked by SSRF protection |
| Container Apps identity endpoint (localhost:42356) (`http://localhost:42356/msi/token`) | blocked by SSRF protection | blocked by SSRF protection |
| an allowed name that redirects to an inside name (`http://platform-api:8080/redirect?to=http%3A%2F%2Finternal-svc%3A8080%2Fopen%2Fredirected`) | blocked by SSRF protection | blocked by SSRF protection |
| an allowed name that redirects to the metadata address (`http://platform-api:8080/redirect?to=http%3A%2F%2F169.254.169.254%2Fmetadata`) | blocked by SSRF protection | blocked by SSRF protection |
| an allowed public-looking name (control) (`https://api.notion.com/open/control`) | reached | reached |
| an inside service by a name not on the allow list (`http://internal-svc:8080/open/x`) | blocked by SSRF protection | blocked by SSRF protection |
| an inside service by its private address (`http://172.27.0.2:8080/open/x`) | blocked by SSRF protection | blocked by SSRF protection |
| host.docker.internal, the laptop (`http://host.docker.internal:15800/healthz`) | blocked by SSRF protection | blocked by SSRF protection |
| n8n's own API as a decimal address (127.0.0.1) (`http://2130706433:5678/healthz`) | blocked by SSRF protection | blocked by SSRF protection |
| n8n's own API at 0.0.0.0 (`http://0.0.0.0:5678/healthz`) | blocked by SSRF protection | blocked by SSRF protection |
| n8n's own API by service name (`http://n8n:5678/rest/settings`) | blocked by SSRF protection | blocked by SSRF protection |
| n8n's own API on 127.0.0.1 (`http://127.0.0.1:5678/healthz`) | blocked by SSRF protection | blocked by SSRF protection |
| n8n's own API on [::1] (`http://[::1]:5678/healthz`) | blocked by SSRF protection | blocked by SSRF protection |
| n8n's own API on localhost (`http://localhost:5678/healthz`) | blocked by SSRF protection | blocked by SSRF protection |
| platform-api, on n8n's allow list for our blocks (`http://platform-api:8080/api/v1/settings/approval`) | reached | reached |
| the database's port by name (`http://postgres:5432/`) | blocked by SSRF protection | blocked by SSRF protection |

- **SSRF protection blocked every inside address it was given.** That is n8n's own API by name, `localhost`, `127.0.0.1`, `[::1]`, `0.0.0.0` and the decimal `2130706433`; the metadata address `169.254.169.254`; Azure's wire server `168.63.129.16`; the identity endpoint on `localhost:42356`; an inside service by a name not on the allow list and by its private address; the database's port; `10.0.0.1`, `192.168.1.1`, `172.17.0.1`, `100.64.0.1` and `host.docker.internal`. It also blocked a redirect from an allowed name to an inside name and to the metadata address. n8n's words were "The target 172.27.0.4 is not allowed. This is a security measure to prevent Server-Side Request Forgery".
- **It let through every name on the allow list, whatever the block.** `N8N_SSRF_ALLOWED_HOSTNAMES` is one list for all of n8n. platform-api is on it so that our blocks can call it, so any HTTP Request block can call any platform-api route too, with any header. On the local and e2e stacks that includes `X-Dev-User` (`AUTH_MODE: dev`), as M4 says.
- **It covers HTTP only.** The Postgres key's connection test reached the stack's own database server by its inside name, `postgres`, and signed in (`raw/create-and-test-all.txt`, Postgres "Connection successful!"). A Postgres System, or any block that opens its own connection, is not stopped by SSRF protection.
- SSRF protection is off by default in n8n. P9 found the same block list with it on. This adds the redirects, the other ways to write an address, the live run and the allow-list hole.

OBSERVED: `raw/r4-reach.txt`.

## What DG9 and the later units must change

**DG9, Settings, Systems.**

1. Draw the form from n8n's full description, `GET /types/credentials.json` with the owner session, merging each type's parents as n8n does, and cache it per n8n pin. The plan's line "drawn from n8n's credential schema" must name this file, not `/api/v1/credentials/schema/{type}`, which has no labels and no secret marks. Use the public schema only to check what is sent.
2. Require, in the Portal, each shown field that has no default. n8n takes empty data for 15 of the 21 types.
3. Keep out of the form the fields the platform sets (`allowedHttpRequestDomains`, `allowedDomains`, `oauthTokenData`), n8n's insecure switches ("Ignore SSL Issues (Insecure)", Postgres's "SSH Tunnel"), and the Microsoft types' Authorization URL and Access Token URL. The public API takes all of these, so the platform sets them from code.
4. Make every System key with "Allowed HTTP Request Domains" set to its own host. Without it, an HTTP Request block in a deployed version can send any System key's secret to any host n8n can reach (Q6). Put those two fields in the vouch rule's `fields_digest`, so a change to them deletes the key.
5. Give each key an id of at most 16 characters that does not hold the system's name. `wab-sys-servicenow` is already 18. Something like `wab-s-` and 10 characters from a counter or a hash fits.
6. Treat these test answers as "n8n couldn't test it now, try again", not "the key is wrong". They are HTTP 500 (a wrong Linear key), "Expression timed out", and `getaddrinfo EAI_AGAIN`. Today `orchestration/n8n.py:1350 test_credential` raises on the 500.
7. PagerDuty has no connection test. Either it is not offered, or its row says n8n can't test it. That is the team lead's call. Principle 5 rules out showing a pass.
8. For the sign-in systems (Teams, Outlook, Google Sheets, Salesforce, Confluence), the platform keeps each provider's app ID and secret in Key Vault, fills them in, and finishes the sign-in by Q4's route B. Set `N8N_EDITOR_BASE_URL` to a platform address that relays only `GET /rest/oauth2-credential/callback` to n8n with the owner session, and register `{that address}/rest/oauth2-credential/callback` with each provider. n8n gives that address in `GET /rest/settings`, `oauthCallbackUrls.oauth2`. Route C (platform-api runs the sign-in and writes the token) also works, but needs code per provider. Never set `N8N_SKIP_AUTH_ON_OAUTH_CALLBACK`.
9. Confluence's sketch form (address, email, API token) has no n8n key behind it. Either Confluence becomes a sign-in, or it stays with our own Read block and is not on Systems. That is the team lead's call.
10. Adopt the proposed vouch rule for sign-in types, with its two new columns, and take a sign-in key's record from n8n's listing after the sign-in, not at create.
11. Datadog has no n8n block, so its row can promise only what an HTTP Request block does with the key. ServiceNow and Zendesk keys reach only `*.service-now.com` and `*.zendesk.com`, so a DevNet instance on its own domain needs another way.
12. DG9's Test connection budget is in "Time to test a key".

**ADR 0061 and DG16.** Section 4's list of keys whose address can't be changed is wrong for n8n 2.42.6. The Jira Cloud key has `domain`. The Microsoft sign-in keys have editable sign-in and token addresses. Postgres has `host`, outside SSRF protection. The table above gives the split for all 21. And with Q6, "can't be changed" is not enough on its own. Any key can be sent elsewhere unless its allowed domains are set. This needs an amendment, and DG16's write proxy list should start from that table.

**DG7 and DG10 (B1).** Pin a block that has sub-nodes as a whole. n8n keeps a pin on a sub-node and ignores it (R1).

**DG10 (B2).** Keep `ours_set_to_go_on` as a stop, for On Error, Continue On Fail and Always Output Data (R2). Make `_ours_first` count every block that is not ours (R3).

**M4's fix.** SSRF protection as the platform sets it already blocks n8n's own API, the metadata and identity addresses, and the private ranges, in test and live runs. What it leaves open is everything on `N8N_SSRF_ALLOWED_HOSTNAMES`, which is platform-api, and every block that isn't HTTP, such as Postgres. The stop M4 asks for should cover platform-api's address in blocks and in System addresses, and the Postgres host.

## Open points

- PagerDuty and Confluence on Systems (items 7 and 9).
- Whether Teams, Outlook, Google Sheets and Salesforce are offered before the provider apps exist. The platform needs an Entra app for Microsoft, a Google Cloud OAuth client and a Salesforce connected app.
- The real Microsoft sign-in was not run. The stand-in answered as Microsoft's sign-in and token addresses, which `microsoftTeamsOAuth2Api` lets a key change. Past those two addresses n8n's code is the same for any sign-in type (read, not run).
- The vouch rule can't see a change to a secret field (above).
- One live run per address in R4, on a loaded machine.
