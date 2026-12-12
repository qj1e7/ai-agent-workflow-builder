---
status: proposed
---

# Practice runs read the real systems, and every write and failure stays simulated

On 5 Dec 2026 the team lead decided "real reads, fake writes" for practice runs. In a simulation, a read goes to the real system, or its test account, with the key live reads use and the live read's own rules, so the real Jira checks a query at Done. Writes, and the cases Source can't be found and Source too slow, stay simulated. Only the sponsor's tools read for real: Jira, Confluence, Teams, GitLab and Entra. Any other n8n step is not tried on practice systems. The sandbox n8n stays cut off from the internet, and only the gateway reaches out.

It amends ADR 0054, which says nothing in a simulation can reach a real system, so `AGENTS.md` asks for this ADR. It builds on ADR 0055 (a fix is proven by simulation), ADR 0058 (the sandbox n8n), ADR 0059 (n8n's SSRF protection and n8n's door) and ADR 0061 (DG13's read identity). It changes no write rule. A simulation still never writes, and Deploy to live still runs the real test run.

## Context

**What went wrong.** The Approver's page for "Post stale open Jira tickets" said "Practice run: all 4 cases passed". After Bob approved, run `run_01M92ECMX2R6ABHDRH43BWFXX5` stopped at its Read: "Jira refused to read MOCK (400)". That stack's Jira was the practice Jira, which then didn't read dates such as `-3d` (fixed in cd426243). No practice case could have caught it.

**Why practice can't catch it today.**

- The gateway answers our Read block from the scenario and asks no system. The query is recorded, never checked.
- No allow list covers our Read's Jira tickets, so Normal run serves no tickets at all, and the rest of the workflow runs on nothing.
- n8n's own Jira block is pinned, since no mock Jira runs in the sandbox.
- Only the real Jira knows its JQL: its fields, its custom fields and what the key can see. A parser of our own would differ from each site.

**What a live read does.** Our Read block reads through platform-api. For Jira, the place must be a project key. `scoped()` holds the query inside that project, as `project = "P" AND (<query>)`, and refuses brackets that don't match, an open quote or a backslash outside quotes before Jira is asked. Jira parses the rest. A refusal reads in our own words, since Jira's can name projects, fields or people. Only the project's tickets pass on, at most 100. The read uses Jira's System key, which DG13 keeps apart from the `JIRA_` writer account: `N8N_KEY_JIRA_`, an Operator's key, or on a laptop the practice Jira's browse-only account. Only that last one is known to only read. A stack with no Jira key at all reads as the writer, inside platform-api. Confluence reads a page by id with `CONFLUENCE_API_TOKEN`, a normal token, and the platform never writes Confluence. No list of allowed places limits a read since ADR 0061: the key decides.

**Where each sponsor system stands today.**

| System | Our Read block | n8n's own block in a simulation | Key on Settings, Systems |
|---|---|---|---|
| Jira | Reads tickets | Pinned | Any key, which may write |
| Confluence | Reads a page | Pinned | Signs in, can't be set up yet |
| GitLab | None | Pinned, no class row | Has a form, and may write |
| Entra | None | Pinned, no class row | Not offered |
| Teams | None | Its post pinned, its reads classed off | Signs in, can't be set up yet |

**The network today.** The sandbox n8n and the gateway sit only on internal networks. n8n's SSRF protection lets the sandbox n8n call only the gateway, mock GitHub and `slack.com` by name. The gateway holds no real key. It shares the link with platform-api alone, and makes no call to it (ADR 0054, What the link chose).

## Decision

### 1. Which cases read for real

- **Normal run and An Approver says no read for real.** A read with the same source, place and query is asked once in a simulation, and its answer is kept for the rest of that simulation. Both cases see the same data, and the system is asked once.
- **The other four stay simulated.** Nothing new to report, Source can't be found, Source too slow and Unusual data play as today, and never reach a real system.
- **A fix's replay of the stop is a Normal run** (ADR 0055), so it reads for real, and a stop the real system caused plays again.
- **The real answer plays as a live run gets it,** through the same `read_answer`. A refusal or "not found" fails the case in the live run's words. That is the check this ADR adds.
- **A read that finds nothing.** The query was checked, so the case goes on with made-up items, and the rest of the workflow is still tried.

### 2. Our Read block reads through platform-api

The gateway asks platform-api for the read, over the link, at one new route. Platform-api makes it with the same readers and rules a live run uses (`ReadSources.read`), and answers what it got. It reads through an adapter with no writer fallback: no key means no call. The gateway plays the answer with `read_answer`. Practice and live can then differ only in the day's data.

- **Jira.** A project key, `scoped()`, the real Jira's own JQL parse, only the project's tickets, at most 100, and our words for a refusal.
- **Confluence.** A page by id or by a listed title, read by the reader that never writes. It brings back up to 8 KB of the page's text.
- **GitHub releases keep mock GitHub,** as today. GitHub is not one of the sponsor's tools.

### 3. Which key, and what keeps it to reading

- **Jira.** Jira's System key: whatever key the team put on Settings, Systems. It may be able to write. Only the practice Jira's browse-only account is known to only read. Never the `JIRA_` writer account.
- **Confluence.** `CONFLUENCE_API_TOKEN`, a normal token that may be able to write. Only the reader holds it, and nothing in the platform writes Confluence.
- **What keeps Jira and Confluence to reading** is not the key. It is platform-api's reader, which has no write path (our Read only searches or reads a page), and the read door's allow list of exact path shapes (section 4), behind the class file's pin.
- **Settings, Systems says so** in one line under each key: "Practice runs read with this key too. A key that can only read is safest."
- **GitLab.** A second, optional key on Settings, Systems, for practice reads. At save, platform-api reads the token's own scopes from GitLab and refuses one with a write scope. GitLab's System key may write, so a practice read never uses it. Until the read key is added, GitLab steps are not tried.
- **Entra, Teams, and n8n's own Confluence block.** None yet. They sign in through a provider's app, which Settings, Systems can't set up yet, and Entra isn't offered there at all (ADR 0061, section 4). Their steps say "Not tried on practice systems." until a later ADR adds them.
- **Every key stays in platform-api.** None goes into the sandbox stack, as ADR 0061 says.

### 4. n8n's own read blocks go through a read door

- **The class file decides first.** Only an operation it classes `read`, for a system with a read key, reads for real. Any other operation of the same block stays pinned, so it never runs. GitLab gets class rows for its read operations, since it has none.
- **The copy's key points at the gateway's read door** for its system, `http://gateway:8600/practice-reads/<system>`. Its secret is a token the gateway makes for that copy alone, and it ends when the copy is deleted. A key a person adds in the sandbox editor at the same address reads nothing. The door's host is never a mock host: an HTTP Request or Code block written out to it stays pinned or gets 401.
- **The door passes only the path shapes the classed read operations make,** each a full match: for Jira `/rest/api/{2|3}/search`, `/search/jql`, `/issue/<key>`, `/issue/<key>/comment`, `/issue/<key>/changelog`, `/issue/<key>/transitions`, `/attachment/<id>`, `/user`; for GitLab the list PR 4 adds with its class rows. It is an allow list. Only a search may be a POST. GitLab's list never holds a path that returns keys, such as a project's CI variables, triggers or hooks. Anything else gets 403 "A simulation never writes."
- **The request is data, never an address.** The gateway sends platform-api the method, path, query and body as data. Platform-api refuses a path with `.` or `..` parts, `//`, `%`, `\` or `;`, builds the address from the key's own address, follows no redirect, sends none of the caller's headers, and caps the answer's size.
- **A refusal's body is replaced** with our own words and its status, since the system's words can name projects, fields or people. Its own words go only to the platform team's log.
- **What stands in a change's way.** For Jira, two things: the class file's pin and the door's allow list, since the key may be able to write (section 3). For GitLab, a key that can only read is a third.
- **Every other system's step is pinned** and says "Not tried on practice systems." Mock GitHub and mock Slack still stand in for GitHub's and Slack's blocks.

### 5. When the system is down, or the key is missing

- **Down, busy or slow.** A practice read asks the same reader for one attempt, of at most 10 seconds. A 5xx, a 429 or no answer means the case goes on with made-up items, and the block is listed as not checked, with why. The case doesn't fail for it, since nothing was learned about the workflow.
- **No read key, or past a limit (section 7).** No call, and the same.
- **A refusal is a finding, never a fallback.** A 400, a 401, a 403 or not found fails the case, as a live run would fail (section 1).

The words, for each block on the card:

- "Checked on Jira." or "Checked on the practice Jira."
- "Not checked on Jira: it didn't answer."
- "Not checked on Jira: no read key."
- "Not checked on Jira: this try reached its limit."
- "Jira found nothing, so this case used made-up tickets."
- "Not tried on practice systems."

The Approver's page adds one line under the practice result: "Reads checked on Jira." or "Some reads weren't checked." Each names its own system.

### 6. The network

- **The sandbox n8n doesn't change.** Internal networks only, and SSRF lets it call only the gateway, mock GitHub and `slack.com`. Every real read goes through the gateway.
- **The gateway keeps its networks,** `sim` and `link`, both internal, and still holds no real key. It now calls platform-api on the link at two routes, the read and the read door, signed with a new secret, `PRACTICE_READS_SECRET`. Only platform-api and the gateway hold it. The gateway still reaches nothing outside, and `scripts/simulation_isolation.py` keeps proving it. So the gateway is still the only part of the sandbox stack that reaches out, and it reaches only platform-api.
- **Platform-api serves the two routes at a host name of their own on the link,** which answers nothing else, as DG-NET did for n8n's door. Each route checks the secret and an allowance that platform-api issued with the simulation: the version's digest, the limits and an end time.
- **A read must be the version's own.** Platform-api holds the version by its digest. A read whose block writes its source, place and query out must match them exactly. A read whose place or query comes from earlier data is allowed, counted, and logged as picked by the run.
- **Platform-api reaches each system as a live read does,** with an Operator's key through the vetted transport.
- **Azure** has no sandbox yet (`enable_simulation = false`), so nothing changes there.

### 7. Cost and limits

- **No model cost is added.** Agent blocks in a simulation still get recorded replies. The scenario writer and the explainer don't change.
- **Limits.** At most 20 distinct reads of our Read block in a simulation, and 50 read door requests. Past either, no call, and the block says "Not checked on Jira: this try reached its limit." Platform-api counts both against the allowance. These are starting values.
- **A fix or a refinement** runs a few simulations within ADR 0055's round limit, each with its own limits.
- **Time.** One attempt of at most 10 seconds for each call, so each case's 2-minute wait holds.
- **Rate limits.** Practice reads share the key's limit with live runs. A busy system answers 429, which falls back (section 5).

### 8. Data: what people and the model see

- **Where read data sits.** In platform-api, as for a live read, then in the sandbox stack for a short time: the gateway's memory, and the copy's executions, which n8n deletes with the copy after grading. The gateway drops a run's record when the run is graded, and a simulation's kept answers when its last case is graded or its allowance ends, whichever is first, on a timer of its own. At each start and every 10 minutes, the gateway deletes every simulation copy older than the longest simulation, with its executions, so a crash leaves no real text behind.
- **n8n's own words are held back.** In a case that made a practice read, n8n's own words for a failed block of n8n's are never shown on a card or page, and never sent to a model: the explainer, the drafter or the fix coordinator. The card and every prompt get "It failed at “<block>”. Its own words are in the platform team's log." Only our blocks' words, which code writes, and the live read's refusal words pass. The same holds for an address a failed block names.
- **The model never sees what was read.** Agent blocks get recorded replies. The scenario writer sees only scrubbed samples, and a practice read is never kept as a sample. The explainer sees code's facts: block names, how each case ended, and only the stop words the point above lets pass.
- **People see** counts, block and place names, and our own words. Never a ticket's or a page's text.
- **Mock Slack.** It keeps every message and shows its record to any block (`/_sent`), so a draft that posts what it read to Slack would leave it there for anyone in the sandbox editor. Before real reads turn on, mock Slack keeps no text in memory or in its log.
- **The record.** Platform-api keeps each practice read in a table of its own: who started the simulation, or the fix or refinement that did, the system, the place, the digest, the status and the count. Never the items. The settings history, under Systems, shows it. It is not in the activity log, since a simulation is not a run.
- **NCS data.** Until the DevNet move, read keys reach only open-internet systems and the practice Jira, so no NCS data enters the sandbox (ADR 0050). After it, NCS data would sit in the sandbox for a short time, and the rules above still keep it from people and the model.

### 9. What stays the same

- No write in a simulation: 403 "A simulation never writes.", Tell sends nothing, and Ask an Approver asks nobody.
- A failed case doesn't block Deploy to live (ADR 0054, section 1). A refused read leads the card and the Approver's page.
- One try for each digest. Try again reads again.
- The real test run at Deploy to live stays the final check.

## What this amends

- **ADR 0054.** "Nothing in a simulation can reach a real system" becomes "Nothing in a simulation can write to a real system." Section 3: our Read block gets the real answer in Normal run and An Approver says no. Section 4 and PR 4's note: n8n's own Jira and GitLab read operations go through the read door, not a pin. Section 6: a practice read is never a recorded sample. What the link chose: the gateway now calls platform-api, at two signed routes.
- **ADR 0058, Consequences.** "A sandbox run proves the workflow on mock systems only" now holds for writes only. Reads of Jira, Confluence and GitLab are proven on the real system once each has a read key.
- **ADR 0061** stands: real keys never go into the sandbox, and the key a practice read uses is the one live reads use, never the `JIRA_` writer.
- It replaces follow-up 5 of the 5 Dec hand check, which asked to check a Read's query in practice.

## Risks

This weakens ADR 0054's rule that nothing in a simulation can reach a real system.

1. **Reads happen before anyone approves.** Any Operator's draft reads the real system at Done, before Deploy to live and with no Approver. Example: Carol drafts a Read of Jira project HR, which she can't open in Jira, and presses Done. The practice run reads HR's tickets with the team's key. What still holds: nothing she or the model sees carries a ticket's or a page's text (section 8), a simulation makes at most 20 reads, the settings history shows who read HR and when, and DG13 already lets her read HR once the workflow is deployed.
2. **A draft can choose its own failure words.** Example: Carol's draft reads HR, then a Stop and Error block fails with `{{ JSON.stringify($input.all()) }}`, or a Code block throws a ticket's title. What still holds: in a case that made a practice read, n8n's own words never reach a card, a page or a model (section 8).
3. **A wrong read rule lets a change through.** Jira's and Confluence's keys may be able to write. Example: a ticket key of `../../x` takes the door's request outside its rule, and the key writes. What still holds: two guards, which must fail together. The class file pins every operation it doesn't class `read`, and the door's allow list matches full path shapes and refuses dots, `%` and redirects. Our Read's reader has no write path at all. GitLab adds a key whose scopes can only read.
4. **A new secret opens real reads.** Anything that holds `PRACTICE_READS_SECRET` reads what the keys read. What still holds: only platform-api and the gateway hold it, the isolation check proves that, each call needs a live allowance within its limits, and a written-out read must match its version's block.
5. **Practice now leans on a real system.** A practice run is slower, by up to 10 seconds for each read, and shares the key's rate limit with live runs, so a busy hour of drafts can slow a live read. What still holds: one attempt, limits for each simulation, and a fallback that never fails the case.
6. **Results change with the day.** The same version can pass today and fail tomorrow, as its data changes. What still holds: one try for each digest, Try again reads again, and the real test run is still the final check.
7. **Real text can sit in the sandbox.** Example: a draft posts the tickets it read to Slack, and anyone in the sandbox editor reads them from mock Slack's open record (`/_sent`). Or platform-api stops mid-case, and the copy, with its executions, stays in the sandbox n8n. What still holds: before real reads turn on, mock Slack keeps no text in memory or in its log, the gateway drops records and kept answers on a timer of its own, and old copies are deleted every 10 minutes (section 8).

## Considered options

- **Keep fully simulated (today).** No real system is touched, and practice costs nothing. But a query the real system refuses passes practice and fails only after the Approver's yes, as `run_01M92ECMX2R6ABHDRH43BWFXX5` did. Running the practice Jira's parser on the query (follow-up 5) helps only where the live Jira is the practice Jira.
- **Record and replay.** Replay a real run's answer in later simulations. No real call for each simulation, and the same answer every time. But a new draft has no real run, so its query is never checked. A recording proves a query only as it was when recorded. And ADR 0054's allow lists drop most fields, so a scrubbed replay can't check a query anyway. Rejected.
- **Real reads, fake writes (chosen).** The real system checks the query, the key and the place, with the live read's own rules, before anyone approves. Against: the risks above, and a new route and a new secret to guard.

## Tests the build must add

1. **The case that went wrong.** A drafted Read of the practice Jira with a JQL it refuses fails Normal run at Done, before Deploy to live, in the live run's words ("Jira refused to read MOCK (400)…"). The same draft with a valid JQL passes, and the card says "Checked on the practice Jira."
2. **Same rules as live.** A place that isn't a project key, brackets that don't match, an open quote and a backslash outside quotes each fail practice with the live words, and Jira gets no call.
3. **One call.** Normal run and An Approver says no ask platform-api once for each distinct read. The other four cases never ask.
4. **Fallbacks and limits.** Jira down, a 429, a reply past 10 seconds, no read key, the 21st distinct read and the 51st door request each give made-up items, the block's "Not checked" words, a case that doesn't fail for it, and one attempt at most.
5. **Never the writer.** With `JIRA_` set and no Jira System key, a practice read makes no call, and the writer's adapter is never asked. The same when the key is removed between the check and the read.
6. **The route.** Platform-api refuses a practice read with no secret, with the start secret or the node key, with no allowance, with an allowance ended or past its limits, for GitHub's source, and for the watchlist's place. A read whose written-out source, place or query differs from the version's block is refused. One whose place comes from earlier data is allowed, counted and logged as picked by the run. The routes answer only at their own host name, and n8n's door answers 404 for both.
7. **The read door.** In one copy, a Jira getAll reads through the door, and a Jira create stays pinned. At the door, a Jira POST to `/issue` gets 403, a GitLab POST gets 403, and a request with no token, an ended token, or a key a person made at the same address gets 401. An `issueKey` of `../../x`, an encoded `%2e%2e`, a GitLab `/projects/1/variables`, a 302 from Jira, and an HTTP Request written out to the door are each refused, followed nowhere, or pinned. A caller's header never reaches Jira. A Jira refusal's body holds our words, not Jira's.
8. **Not tried.** Entra's, Teams' and Confluence's own blocks, and any system with no read key, are pinned and say "Not tried on practice systems."
9. **No text leaves.** A practice read whose ticket title, or page text, holds a marker string. Drafts of Read then Stop and Error with `{{ $json.title }}`, and of Read then a Code block that throws the title. The marker is in no result, no card, no page, no prompt of the explainer, the scenario writer, the drafter or the fix coordinator, and not in platform-api's or the gateway's log. Stop platform-api mid-case, wait past the allowance, and find no answer in the gateway and no copy in the sandbox n8n.
10. **Mock Slack.** It holds no message text in memory or in its log, and a block in the sandbox reads none from it.
11. **Isolation.** `scripts/simulation_isolation.py` still proves the sandbox n8n and the gateway reach nothing outside, and that only platform-api and the gateway hold `PRACTICE_READS_SECRET`.
12. **GitLab's key.** A GitLab read key with a write scope is refused at save, and one with read scopes only is kept. The spike first checks that GitLab's `GET /api/v4/personal_access_tokens/self` gives a token's scopes.
13. **The record.** Each practice read is a row with who started it, the system, the place, the digest, the status and the count, and no items. The settings history under Systems shows it.
14. **CI.** The `simulation-link` job drafts the stale-tickets workflow with a refused JQL, presses Done, and sees the failed Normal run on the card. With a valid JQL it sees "Checked on the practice Jira."

## Pull requests, in order

1. Platform-api's read route at its own host name, the allowance with its limits and the match to the version, the gateway's call, the two cases that read for real, the fallbacks, made-up items for our Read's Jira tickets, n8n's own words held back, the table of practice reads, the gateway's timer and its sweep of old copies, and mock Slack keeping no text (`orchestration`).
2. The card's and the Approver's page's words, the settings history's rows, and the line under each key on Settings, Systems (`builder`, Portal).
3. The read door and its allow list, for n8n's own Jira block (`orchestration`).
4. GitLab: its class rows, its read key with the scope check at save, and its path list (`orchestration`, Portal).

## Decided on 6 Dec 2026

The team lead settled the draft's eight open points:

1. **Platform-api makes the real read** when the gateway asks, over the link. That is what "only the gateway reaches out" meant. No key enters the sandbox stack, and the gateway's networks stay internal. Not chosen: the gateway holding its own keys and a way out, or platform-api reading before the simulation starts, which can't follow a place an earlier block sets.
2. **Jira with no read key** makes no practice read. The case uses made-up tickets and says "Not checked on Jira: no read key." The `JIRA_` writer account never reads in practice.
3. **GitLab reads only with a second key that can only read,** added on Settings, Systems, whose scopes platform-api checks at save. Until then, GitLab steps are not tried.
4. **A system that is down or busy** doesn't fail the case. The case goes on with made-up items, and the block says it wasn't checked.
5. **A real read that finds nothing** gives Normal run made-up items, and the card says so, so the rest of the workflow is still tried.
6. **n8n's own read blocks** go through the read door, for Jira and then GitLab, built after our Read block.
7. **GitHub keeps mock GitHub.** It isn't a sponsor tool.
8. **A refused read doesn't block Deploy to live.** It leads the card and the Approver's page, as any failed case does. So a gap in the practice Jira's own parser, like the one cd426243 fixed, can't block a good query.

After the safety review the same day, the team lead added:

9. **Jira and Confluence need no second key.** Their keys may be able to write, so platform-api's reader and the read door's allow list keep a practice read to reading, and Settings, Systems advises a key that can only read.
10. **n8n's own words are held back** in a case that made a practice read, from every card, page and model.

## Proposed glossary lines

For `GLOSSARY.md` once this is accepted. Not placed yet.

- **Practice read** (new): A read in a simulation that reaches the real system, or its test account, through platform-api, with the key live reads use and the live read's own rules. Only Normal run and An Approver says no make one, once for each read in a simulation, and at most 20 in one. What it brings back stays in the sandbox for a short time, and never reaches a person or the model. The settings history shows each one (ADR 0062). _Avoid_: live read, real run.
- **Read door** (new): The address on the simulation gateway where n8n's own read blocks in a simulation reach a real system. It takes only a token made for one copy, and passes on only the path shapes on its allow list to platform-api, which sends them with the system's key (ADR 0062).
- **Read key** (new): The key a practice read uses: Jira's System key or Confluence's token, which may be able to write, or GitLab's second key, whose scopes platform-api checks at save so it can only read (ADR 0062).
- **Simulation gateway** (changed): add "Its reads of the sponsor's systems go to platform-api, which reads the real system. It still holds no real key (ADR 0062)." Change "recorded or mock reads" to "recorded, mock or real reads".
- **Scenario** (changed): add "Normal run and An Approver says no read the sponsor's systems for real (ADR 0062)."
- **Mock setup** (changed): add "n8n's own read operations for Jira and GitLab go through the read door (ADR 0062)."

## Checked in code

The lead strips this list before committing. Paths are under `platform-api/src/platform_api/` unless named.

- The gateway answers our Read from the scenario, asks no system: `orchestration/simulated_calls.py:8-9`, `:566-584`.
- Agent blocks get recorded replies, no model: `orchestration/simulated_calls.py:10-12`, `:586-613`.
- Every write refused with "A simulation never writes.", Tell sends nothing: `orchestration/simulated_calls.py:91`, `:559-564`.
- A call not from a gateway start is refused, so a hand run in the sandbox editor reads nothing: `orchestration/simulated_calls.py:510-535` (`:521-522`).
- The gateway keeps what each block sent (Agent inputs, proposals, Tell) and each answer, up to 200 runs, and a run may make 1,000 calls: `orchestration/simulated_calls.py:110-121`, `:461-470`, `:677`; runs are forgotten only when a start fails: `orchestration/simulations.py:184-188`.
- Copies deleted after grading, n8n deletes their executions; a failed delete is only logged: `orchestration/simulations.py:12-19`, `:194-223`.
- Normal run has no play of its own; our Read's Jira tickets have no allow list, so they are served no items: `orchestration/scenarios.py:94-99`, `:345-361`, `:541-555`; `orchestration/recorded_samples.py:307-311`.
- Samples never from NCS data: `orchestration/recorded_samples.py:30-31`.
- Live read and the shared `read_answer`: `orchestration/n8n_call_service.py:1251-1253`; `orchestration/n8n_calls.py:107-112`, `:547-570`, `:793-807`.
- Jira read rules, `scoped()`, refusal words, project filter: `orchestration/jira_tickets.py:1-8`, `:37-53`, `:66-98`, `:128-147`.
- Jira's key is any key, with the writer when there is none: `orchestration/system_jira.py:1-14`, `:75-80`; `wiring.py:339-354`.
- Settings, Systems already warns a key reads for anyone, and checks no scope: `orchestration/system_catalogue.py:121-124`, `:151-156`.
- Jira and Confluence readers try 3 times: `orchestration/jira_rest.py:36-37`, `:200-210`; `orchestration/confluence_rest.py:37-38`.
- Confluence read with settings token, never writes, gives up to 8 KB of text: `orchestration/confluence_rest.py:1-9`, `:296-318`.
- Practice Jira's browse-only key given to n8n: `wiring.py:1239-1250`; reader may only GET or search: `practice_jira/http.py:60-80`, `:83-84`, `:104-105`; JQL refused as 400: `practice_jira/http.py:221-229`, `practice_jira/jql.py:1-10`.
- Jira timeout 10 s: `wiring.py:277`.
- Read sources wired: `wiring.py:706-708`.
- Gateway settings hold no real key; MOCK_JIRA_URL unset so Jira is pinned: `orchestration/simulation_gateway.py:161-185`, `:1225-1243`; any block can call the gateway by name: `:58-66`.
- Mock keys only for GitHub, Jira (when a mock runs) and Slack; Code runs, HTTP Request runs when written out to a mock host: `orchestration/mock_setup.py:202-227`, `:303-310`.
- Class rows: Stop and Error classed read; Jira `simulated: mock jira`; Teams pinned with reads off: `orchestration/node_classes.json:103`, `:129-131`, `:178-190`; no GitLab or Entra row (grep finds none).
- Systems: Jira and GitLab forms, Teams and Confluence sign in, no Entra: `orchestration/system_catalogue.py:25-47`, `:151-159`, `:184`.
- Draft copies name no key: `orchestration/sandbox.py:5-9`.
- Grades put n8n's own words for a failed block in what happened, and the explainer gets them cut at 2,000: `orchestration/scenario_grades.py:184-215`; `orchestration/simulation_model.py:155-158`; `orchestration/agents.py:979`.
- Networks internal; gateway on `sim` and `link`; n8n SSRF allows gateway, mock-github, slack.com: `deploy/compose.simulation.yaml:93`, `:99`, `:198-202`, `:256-265`; platform-api joins the link: `deploy/compose.simulation-link.yaml:12-26`.
- Isolation check probes the internet from n8n and the gateway: `scripts/simulation_isolation.py:43-47`, `:327`.
- Mock Slack's record is open to any caller: `e2e/mock_slack/server.py:164-170`.
- Each case waits 120 s: `orchestration/scenario_grades.py:66`.
- The 5 Dec facts (run id, cd426243, follow-up 5, the decision): `.audit/handoff-drafter-anything.md:109-111`.
- The safety review: `.audit/adr-0062-0063.fable.review.md:9-98`.
