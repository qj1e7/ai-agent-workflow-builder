---
status: accepted
---

# Prometheus and Grafana show when a service is down, failing or slow, and Teams is told

**Accepted on 17 Dec 2026, before it is built.** The team lead let this run accept ADRs after an independent review. The review read this one the same day, and its points are in the text.

Nobody is told today when the API, the Portal, agent-runtime or n8n stops. The only alerts watch the Langfuse VM's CPU credits and disk. Application Insights exists on Azure, but no app sends anything to it.

The team lead chose Prometheus and Grafana for this, over Application Insights, in lane issue #521. Prometheus asks each service for its numbers every 30 seconds and keeps them. Grafana draws them and posts an alert to Teams. This ADR says where they run, what each service shows, which alerts exist, and what happens to Application Insights.

It amends ADR 0004, which names Application Insights. It changes nothing about approvals, keys in n8n or what a block may reach.

## Context

**n8n's metrics page has no lock.** We started n8n 2.42.6 with `N8N_METRICS=true`. `/metrics` answered without a sign-in, on port 5678, the port its editor uses. With the editor open on Azure (ADR 0034) and no address list, the whole internet could read it. n8n has no setting to move or lock the page (`prometheus.service.js` in the pinned image).

**A block in n8n can reach platform-api's name.** n8n's SSRF protection lets blocks call that one host, on any port (ADR 0059). So a metrics port on platform-api needs a key of its own, or a workflow could read it. ADR 0061 says a block reaches none of our services except the routes our blocks call.

**platform-api answers 502 or 503 when nothing in it is broken.** It does so on purpose in 37 places. In 22, another service is silent or the caller should ask again soon. In 15, a part isn't set up. A request that waits for Jira or an AI model can also take many seconds. If an alert counted these, Jira being down would read as platform-api failing.

**The status alone can't say whose fault it is.** A `501` to `504` is sometimes our own fault. `model_settings.py:393` and `n8n_call_service.py:1949` answer it when a part our own code needs is missing, as do `n8n_calls.py:1170-1203` and `fix_http.py:69`. Calling each one outside would hide these.

**A service that is asleep looks the same as one that is down.** On Azure, agent-runtime and the Portal run no copy while nobody uses them.

**One address hides several replicas.** Prometheus asks an app by its name, and Container Apps hands each request to one replica. With two, the counts would jump between them. Every app's limit is one replica today.

**Prometheus needs a real disk.** Its docs rule out file shares that aren't POSIX, and NFS ([storage][prom-storage]). Container Apps offers only file shares and a temporary disk that lasts as long as the replica ([storage mounts][aca-storage]).

## Decision

### 1. One app holds both, inside the Container Apps environment

| | Prometheus | Grafana |
|---|---|---|
| Image | `prom/prometheus` v3.13.7, the long-term version, supported until 31 July 2027 ([releases][prom-lts]) | `grafana/grafana` 13.4.0, the open source edition ([images][graf-image]) |
| Licence | Apache-2.0 | AGPL-3.0. We run it unmodified and add only our own files |
| Listens on | Its own localhost, port 9090. Nothing else can reach it | Port 3000 |

- **On Azure,** they are two containers in one new Container App, `service-health`, with exactly one replica, 0.5 vCPU and 1 GiB. `service_health_enabled` turns it on. It is off by default, as Langfuse is.
- **On a laptop,** they are a Compose profile, `service-health`, off by default. The two images take about 1.5 GB of Docker's disk.
- **In DevNet,** the same images and files run. Section 7 says what they need.
- **All the settings are files in git,** in `deploy/service-health/`. They go into two small images of our own, built on the pins, as n8n's is. The tag is that folder's git hash, not the commit's, so a deploy that doesn't change the folder doesn't restart the app and lose its numbers.

### 2. Each service shows its numbers on port 9464, behind a key

Each of the four answers `GET /metrics` on port 9464, and only with `Authorization: Bearer <key>`. Anything else gets Not Found. The port is open only inside the environment, as n8n's port 5679 is, and is never on a public address. Azure lets several apps share one internal port number ([ingress][aca-ingress]). With no key set, a service doesn't open the port.

There are two keys. n8n has its own, `WAB_N8N_METRICS_KEY`, because it runs people's blocks. A block can't read it, as n8n already hides its settings from blocks (ADR 0051). If it leaked all the same, it would open n8n's page and no other. platform-api, agent-runtime and the Portal share `WAB_METRICS_KEY`. Terraform makes both, Key Vault keeps them, and only Prometheus and the services that check a key read it.

The service names and the port are the same in Compose and on Azure, so one `prometheus.yml` works in both.

- **platform-api and agent-runtime** use Prometheus's own Python library, `prometheus-client` 0.27.0 (Apache-2.0 and BSD-2-Clause). platform-api already listens on two ports, so this is a third. Its door for n8n's blocks stays as it is.
- **n8n** gets a small change to our image, in the way ADR 0056 sets the request limit. It moves the page to port 9464 and adds the key. The build fails if the script can't find the place.
- **The Portal** counts requests with nginx's own JavaScript module, which is already in its image.

We tried the n8n and Portal changes on 17 Dec 2026. Each page answered on 9464 with the key, gave Not Found without it, and was gone from the public port.

### 3. Few numbers, and nothing that names a person or a workflow

| Metric | From | Labels |
|---|---|---|
| `up` | Prometheus itself | the service |
| `wab_http_request_duration_seconds`, which also gives the counts of requests and errors | platform-api, agent-runtime, the Portal | method, route, status (`2xx` to `5xx`), cause (`ours`, `outside` or `not_set_up`) |
| `wab_runs_last_day` | platform-api, read from PostgreSQL | the run's state |
| `wab_approval_requests_last_day` and `wab_runs_waiting` | platform-api, read from PostgreSQL | none |
| `wab_check_ok` | platform-api, its `/healthz/ready` checks, whether PostgreSQL answers, and each part it must have: the sealing key, the write gateway and a finished start | the check's name |
| `wab_check_not_run_yet` | platform-api. 1 while a daily check has never run and the platform began less than 26 hours ago. Platform check failing waits on it. `/healthz/ready` still says the check doesn't pass | the check's name |
| `wab_planner_offline_answers_total` | platform-api. Each Planner answer that came back as the fallback, such as a model too slow to read the task. It is a `2xx`, so the request times never show it | none |
| `wab_planner_offline_answers_total` | agent-runtime. Each Planner answer that came back as a model problem because the model's reading of the task failed, by the kind of failure. Only platform-api's counts its own 35 second limit | kind, one of the fixed words in `agent_runtime.call_failures`, such as `read_timeout`, `connect_timeout` or `rate_limited` |
| `n8n_http_request_duration_seconds` | n8n | method, status code |
| n8n's and Python's default numbers, such as memory | n8n, platform-api, agent-runtime | fixed by each library |

- **A route is its pattern,** such as `/api/v1/runs/{run_id}`, never the address someone asked for. An address that matches nothing counts as `unmatched`, and an unknown method as `other`. The Portal has three routes: page, asset and api. Health checks aren't counted.
- **The cause says whose fault an answer is.** It has three fixed values. One function in each service sets it, where the call is made, and never from the status code. The Portal has one exception, as the row for `outside` says:

  | Cause | When |
  |---|---|
  | `outside` | The request really called another service, such as Jira, Entra ID, n8n or the AI provider, and the call failed or didn't answer. On the Portal, nginx's own `502` with no address for platform-api is one too: it means the name wasn't found, and nginx leaves nothing else to tell it by |
  | `not_set_up` | The code answers that a person hasn't connected a part yet. It is no fault, and Errors never counts it |
  | `ours` | Everything else. It is the default, so a new or unknown case alerts |

  PostgreSQL and the activity log are platform-api's own stores, so waiting for them is `ours`. agent-runtime records `outside` where it calls the AI provider or platform-api, and the Portal marks every answer it passes on from platform-api under `/api/` as `outside`, because platform-api counts it. A request the Portal can't hand to platform-api is `outside` too. Anything else is `ours`.
- **n8n's numbers have no cause and need none.** They cover its editor and its API, not calls to a workflow's webhook. We tried three things against a system that was silent: a run, a key test and turning on a trigger. None added a `5xx`.
- **Never a label:** a person, an email, a workflow's name or id, a run's id, an address, or any text a person wrote. n8n's settings that add a workflow's name or id, a path or a webhook stay off. A test reads every label on each page and fails on a name that isn't on the list.
- **Run numbers come from our own records,** so they match the app. They leave out test runs, by the marks a run already carries. n8n's own count isn't used, because it includes the daily self-test, which fails on purpose.
- **A stream isn't timed.** The live activity view stays open for minutes, so its minutes never count. platform-api counts a stream when it starts. The Portal counts one when it ends, as `outside` and with no time of its own, because nginx knows a request only once it is over. So a stream that is still open isn't on the Portal's page yet. No alert needs it there.

### 4. Six service alerts

We call these service alerts, so nobody mixes them up with a Tell or a Stop card, which are about a workflow.

| Alert | Level | Fires when | For |
|---|---|---|---|
| **Service down** | Critical | platform-api, agent-runtime, n8n or the Portal doesn't answer | 2 minutes |
| **Prometheus down** | Critical | Grafana can't read Prometheus, or `up` has no data. `up` goes stale after 5 minutes without a sample, and the rule counts no data as firing | 2 minutes |
| **Errors** | Warning | Over 10 minutes, more than 5% of a service's requests got a `5xx`, and at least 5 did. Only `ours` counts | 5 minutes |
| **Slow** | Warning | Over 10 minutes, more than 5% of requests spent longer than 2 seconds of their own time on platform-api or 1 second on the Portal, and at least 5 did. Own time is the request's time less what it waited on outside calls. Only `ours` counts. For n8n, its event loop runs more than 1 second late | 5 minutes |
| **Platform check failing** | Warning | One of platform-api's own checks fails, such as the daily self-test, the sealing key, the write gateway or finishing its start. Old AI traces have their own alert | 10 minutes |
| **Old AI traces stay** | Warning | The check `old_traces` fails: platform-api didn't delete the traces older than 60 days (ADR 0050). Added 18 Dec 2026 | 10 minutes |

- **Slow leaves out agent-runtime,** whose time is the AI provider's. Langfuse already marks each slow Planner answer (ADR 0050). In the load test, the slowest measured route took 87 ms for 19 in 20 requests (`docs/evidence/load-test/2026-12-stress/`). So 2 seconds means something is wrong. The apps on Azure have less CPU than that test had, so we look at these limits again after the first week of real numbers.
- **A stopped run or a silent outside system fires nothing here.** The Stop card already tells Teams about the run and names the system. Settings and an Admin's Needs you show which connection fails.
- **All go to one Teams channel,** through a flow of their own, for whoever runs the platform. It is never the approval requests channel. Grafana posts an Adaptive Card 1.4 in the envelope ADR 0036 uses. Microsoft says a Workflows webhook takes Adaptive Cards ([webhooks][teams-webhook]) and that Teams draws them up to version 1.6 ([cards][teams-cards]). It names no version for the webhook. So step 6 looks at a real post before anyone relies on it.
- **The flow's address is a deploy setting in Key Vault, not a row on Settings.** Grafana must be able to post when platform-api and its database are down. A Viewer can read Grafana's contact points ([roles][graf-roles]), and Grafana's code doesn't mark a Teams address as secret. So this flow may do nothing but post to this channel.
- **No email from Grafana.** It needs a mail server, and we have none. Section 6 has the one email.
- **Keeping it quiet.** Each service gets one post when it starts, one when it is over, and a reminder every 12 hours. Errors and Slow stay quiet while the service behind them is down. Before planned work, a person silences the alerts in Grafana.
- **Old AI traces stay is posted once.** On Azure, Langfuse is often stopped on purpose, and nothing else depends on it. So the alert fires for the first hour only. It has no reminder and no "back to normal" post, and its words say that the app and every workflow keep working. The dashboard of platform-api shows the check for as long as it fails.
- **The words are plain,** such as "n8n is down. Live workflows don't start until it is back." They hold a service's name and numbers, nothing else.

**What we measured.** With this setup on a laptop, each container held to 0.25 CPU and 512 MB, the post came 3 minutes 9 seconds after we stopped a service. The "back to normal" post came too, but we had just restarted Grafana, so we have no fair time for it. Grafana waits up to 5 minutes between posts about one service. We also froze Prometheus. With one rule for everything, Grafana said all three services were down, which was false. With Prometheus down as its own rule, it sent that one post, 5½ minutes after the freeze. So the other rules keep their last state when Grafana can't read Prometheus.

A Prometheus that has stopped asking is harder to see. We tried that too. It still answered, and it said each service was up for about 5 minutes more, until `up` went stale. So the rule fires on no data. Step 4 times it.

### 5. Five dashboards, and who may open them

One dashboard for each service shows whether it is up, its requests, errors, times and memory. The fifth shows workflow runs in the last 24 hours: how many started, how each one stands, how many asked an Approver, and how many wait now. They are JSON files in git and can't be saved over in Grafana. A change is a pull request.

- **On Azure, Grafana signs people in with Entra ID,** which the open source edition includes ([Entra ID][graf-entra]). It gets its own Entra app, as Langfuse has, with assignment required and only the team's group. Grafana also refuses anyone without a role on that app, so a missed setting in Entra ID doesn't let the whole tenant in. Password sign-in and the built-in admin are off. The team are Editors, because a Viewer can't silence an alert.
- **Only the addresses on a list can reach it.** With no list, Grafana stays closed to the internet, as Langfuse does. Step 5 made this stricter than our first choice, which only recommended a list. Grafana's own metrics page is turned off, because it has no lock either.
- **On a laptop** it is on localhost only, with a password from `deploy/make-env.sh`.
- **The Portal never shows or calls Grafana.** It stays the product for support staff.

### 6. What is kept, and who watches the watcher

**Prometheus keeps 15 days or 500 MB, whichever comes first.** We expect under 5,000 series, which is 14 to 29 MB a day at Prometheus's 1 to 2 bytes a sample. That is an estimate.

**On Azure the numbers last only as long as the replica.** A container that restarts keeps them. A change to the app, or Azure moving it, empties them, and the graphs start again. The run numbers are right from the first reading, because PostgreSQL holds them. We accept this. Alerts need only the last few minutes, and the environment itself is taken down between test weeks.

| What breaks | Who notices |
|---|---|
| A service | Prometheus, then Grafana posts |
| Prometheus, or only its asking | Grafana posts Prometheus down |
| Grafana, or the whole app | An Azure Monitor alert on the app's replica count sends an email, as the Langfuse VM's alerts do |
| The Teams flow | Nobody. Grafana shows the failed post on its own page. So sending a test alert is a step each time the environment is brought up |

Azure's docs don't say whether a stopped app reports zero replicas or nothing. If it reports nothing, this alert reads the environment's system log instead. Step 6 below finds out before anyone relies on it. Azure checks Grafana and restarts it if it hangs. It can't check Prometheus, because Azure's checks don't reach localhost, and opening its port would let others read it. Azure still restarts a Prometheus that exits, and Grafana posts Prometheus down for one that hangs.

### 7. DevNet

Nothing here calls the internet except Entra ID's sign-in and the Teams flow. Grafana's usage reports, update checks, plugin downloads, news and Gravatar pictures are turned off. NCS needs to:

- put two more images in its registry, and register one more Entra app
- let Grafana post to a Teams flow, which is question 4 in `docs/design/devnet-move.md`
- accept AGPL-3.0 software
- watch the app itself, with Azure Monitor or its own tool.

If NCS gives us a VM, Prometheus gets a real disk and keeps its full 15 days.

### 8. Application Insights goes

We delete it and its output. It costs nothing while unused, because it bills by the data it takes in ([FAQ][ai-faq]). But it says we have monitoring that we don't. Log Analytics stays, because the apps' logs and the Langfuse disk alert use it.

## What it costs

These are list prices for Southeast Asia from the [Azure Retail Prices API][prices], fetched on 17 Dec 2026, for a month of running all the time.

| Item | USD a month |
|---|---|
| The `service-health` app. Grafana used 3% to 10% of a CPU, too much for Azure's idle rate | about 55 |
| agent-runtime and the Portal kept at one copy while service health is on | 16 if idle, up to 55 |
| The Azure Monitor alert | 0. The first 10 are free |
| **Total** | **about 71 to 110, or 2.30 to 3.60 a day** |

Azure for Students gives USD 100 a year. So it runs only in test weeks and demos, and turning it on needs the team lead's yes. Half the size would save about USD 28 a month. In our short test the two used at most 384 MiB together, and step 4 checks whether half is enough.

We keep agent-runtime and the Portal awake because the issue asks that stopping a service fires an alert. While service health is off, they sleep as they do today.

## Considered options

**Where they run on Azure**

- **A VM, as Langfuse has.** It has a real disk. But our environment has no virtual network, so a VM could reach the services only at public addresses, and the metrics pages would have to be public. The Langfuse VM's size costs USD 75 a month.
- **Azure's own Prometheus and Grafana.** There is nothing to look after, and the numbers last. But neither runs on a laptop, and we would still run a collector inside the environment. Its Grafana costs about USD 32 a month, and USD 6 more for each person.
- **Prometheus on an Azure file share.** Its docs warn that such a disk can corrupt the data for good.

**How the numbers travel**

- **Each service sends them, with OpenTelemetry.** It copes with many replicas. But n8n only offers a page to read, and we would have to guess "down" from silence. If a service needs a second replica, this choice is open again.

**Smaller choices**

- **A list, kept by hand, of the routes that wait for another service.** It would go out of date and nobody would notice. The cause comes from the call a request made, and a case nobody listed alerts.
- **Leave agent-runtime and the Portal asleep.** It saves USD 16 to 55 a month, but stopping either would fire nothing.
- **Leave n8n's page on the editor's port, behind an address list.** The team chose no list for now (ADR 0034). One changed setting would make the page public again.
- **An exporter beside the Portal's nginx.** It is one more image, and nginx's free status page has no errors or times.
- **Alertmanager.** Grafana already sends alerts, so it would be one more service.
- **Post alerts through platform-api.** It already knows the Teams flows. But it can't report that it is down.

## Consequences

- We look after two more images. Upgrades come through pull requests.
- Our n8n image changes n8n in a second place, so an n8n upgrade can fail its build until we look.
- **Not watched:** the Code block's task runner, the sandbox n8n, and Langfuse, which keeps its own alerts. PostgreSQL and Cosmos DB are watched only through platform-api's checks. Nothing here sees that the Portal can't reach a platform-api that is up, or that Entra ID is silent.
- **One wait still counts as `ours` by mistake:** a request that waits for a database row while another one holds it and asks n8n. The floor of 5 slow requests keeps a few of these quiet.
- `AGENTS.md` stops naming Application Insights when step 7 lands.

## Build order

Each step is one pull request.

1. **platform-api's page.** Check: it answers only on 9464 with the key, and gives Not Found on ports 8000 and 8001. A run's id never shows, a test run isn't counted, and the page still answers while PostgreSQL is down. `platform-api/tests/test_metrics_cause.py` holds the cause. A silent Jira counts as `outside`, and a slow Jira adds nothing to the request's own time. An unhandled error, a slow route of our own, a `5xx` we pick without a call, and a case nobody listed count as `ours`. A part nobody has connected counts as `not_set_up`, and the test holds the fixed list of places that may say so. About 17 HTTP clients are built today, so this step first finds one place to record a call that covers them all. A test fails when a new client skips it. A lost sealing key, write gateway or unfinished start fails `wab_check_ok`.
2. **agent-runtime's page.** This starts the Planner's paid check, about USD 1.79, so it stays one small pull request. Check: the same tests, and the Planner's scores are no lower than on `main`. That check only reports, so a person reads it.
3. **n8n's and the Portal's pages.** Check: the n8n build fails when the place to change is missing. Neither public port shows a metric. n8n's key doesn't open the other pages. A run that stops on a silent system adds no `5xx` to n8n's numbers, and a `5xx` the Portal passes on, or a platform-api that doesn't answer it, is `outside`.
4. **Prometheus, Grafana, the dashboards and the alerts, in Compose.** Check: stop each of the four services in turn, and each gets one post within 4 minutes and one when it is back. Freeze Prometheus, then make it stop asking, and each time only Prometheus down comes, the second time once `up` is stale. Switch the practice Jira off and keep asking it for 15 minutes, and nothing comes. CI checks the config files, and fails when a dashboard or an alert names a metric that no service shows. One day at 0.25 CPU and 512 MB in total decides the size on Azure.
5. **Terraform, off by default.** Check: `terraform test` with it off and on. Off changes nothing in the plan. On adds the app, the ports, the two keys and the email alert.
6. **Turn it on in Azure.** A person does this, after the team lead's yes to the cost. Check: stop each service, and then `service-health` itself. The posts and the email arrive, and Teams draws the card in full. A day later the dashboards show that day's traffic and errors. Save the pictures in `docs/evidence/`.
7. **Delete Application Insights.** It destroys a resource, so a person ticks `allow_destroy`. Check: the plan destroys that one resource and nothing else. This step can go at any time.

[prom-storage]: https://prometheus.io/docs/prometheus/latest/storage/
[prom-lts]: https://prometheus.io/docs/introduction/release-cycle/
[aca-storage]: https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts
[aca-ingress]: https://learn.microsoft.com/en-us/azure/container-apps/ingress-overview
[graf-image]: https://grafana.com/docs/grafana/latest/setup-grafana/installation/docker/
[graf-roles]: https://grafana.com/docs/grafana/latest/alerting/set-up/configure-roles/
[graf-entra]: https://grafana.com/docs/grafana/latest/setup-grafana/configure-access/configure-authentication/entraid/
[teams-webhook]: https://learn.microsoft.com/en-us/microsoftteams/platform/webhooks-and-connectors/how-to/connectors-using
[teams-cards]: https://learn.microsoft.com/en-us/microsoftteams/platform/task-modules-and-cards/cards/cards-reference
[ai-faq]: https://learn.microsoft.com/en-us/azure/azure-monitor/app/application-insights-faq
[prices]: https://prices.azure.com/api/retail/prices
