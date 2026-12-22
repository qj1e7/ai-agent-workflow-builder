# Running the stack

Everything runs from this folder with Docker Compose.

```sh
deploy/make-env.sh                       # once: writes deploy/.env with random dev secrets
docker compose -p wab -f deploy/compose.yaml up --build --wait
docker compose -p wab -f deploy/compose.yaml down -v   # stop and delete the data
```

`make-env.sh` never changes a value in an existing `.env`, because `N8N_ENCRYPTION_KEY` must not change while the volumes exist. When a change adds a new key, run it again and it adds only the missing keys. After `down -v` you may run `make-env.sh --force` to replace the file.

### Local HTTPS

To open the Portal over local HTTPS, install [mkcert](https://github.com/FiloSottile/mkcert), then run the commands for your shell once on your machine.

PowerShell:

```powershell
mkcert -install
New-Item -ItemType Directory -Force deploy/local-certs
mkcert -cert-file deploy/local-certs/localhost.pem -key-file deploy/local-certs/localhost-key.pem localhost 127.0.0.1 ::1
```

POSIX shell (Linux, macOS, or Git Bash):

```sh
mkcert -install
mkdir -p deploy/local-certs
mkcert -cert-file deploy/local-certs/localhost.pem -key-file deploy/local-certs/localhost-key.pem localhost 127.0.0.1 ::1
```

`mkcert -install` adds a local development certificate authority to your system trust store. The generated certificate and private key stay under the ignored `deploy/local-certs/` directory. Start the stack with the HTTPS overlay:

```powershell
docker compose -p wab -f deploy/compose.yaml -f deploy/compose.https.yaml up --build --wait
```

Or run `scripts/up.sh`; it automatically includes the overlay when both certificate files exist and are valid (falling back to HTTP with a notice if only one file exists or the certificate is invalid or expired). Set `PORTAL_HOST_PORT` (HTTP, default `8080`) and `PORTAL_HTTPS_HOST_PORT` (HTTPS, default `8081`) in `deploy/.env` if either port is taken. Open `https://localhost:<PORTAL_HTTPS_HOST_PORT>` for HTTPS or `http://localhost:<PORTAL_HOST_PORT>` for HTTP. To stop the manually started stack without deleting its data, use `docker compose -p wab -f deploy/compose.yaml -f deploy/compose.https.yaml down`. When certificates are absent or invalid, `scripts/up.sh` removes any running `portal-https` container so switching back to HTTP stops listening on `PORTAL_HTTPS_HOST_PORT`. Running `scripts/local-up.sh` afterwards starts the HTTP stack without the HTTPS overlay and flips generated links back to HTTP (`http://localhost:<PORTAL_HOST_PORT>`). The overlay publishes both listeners on loopback and terminates browser TLS at a second loopback-only Nginx proxy.

To sign in for real against a mock identity provider instead of the dev user switcher, add `compose.oidc.yaml`. It runs `navikt/mock-oauth2-server` with the users alice, bob and carol, sets `AUTH_MODE=oidc`, and publishes no host ports, because the provider's address only resolves inside the compose network. It removes those ports with the `!reset` tag, so it needs Docker Compose 2.24.0 or later. `E2E_AUTH=oidc scripts/e2e.sh` uses it. [docs/auth/entra-setup.md](../docs/auth/entra-setup.md) covers the real provider in Azure.

| Service                               | Host port                                                                  |
| ------------------------------------- | -------------------------------------------------------------------------- |
| Portal HTTP                           | `PORTAL_HOST_PORT`, default 8080                                           |
| platform-api                          | `PLATFORM_API_HOST_PORT`, default 8000                                     |
| Portal HTTPS                          | `PORTAL_HTTPS_HOST_PORT`, default 8081 when local certificates are present |
| n8n                                   | `N8N_HOST_PORT`, default 5678                                              |
| Langfuse, with the `langfuse` profile | `LANGFUSE_HOST_PORT`, default 3000, on localhost only                      |
| Grafana, with the `service-health` profile | `GRAFANA_HOST_PORT`, default 3001, on localhost only                  |

n8n runs our own image, `deploy/n8n/Dockerfile`: the pinned n8n with our node pack, `n8n-node-pack/`, built in. `scripts/pack-smoke.sh` checks that n8n loads it. The n8n editor is at http://localhost:5678. Sign in with `N8N_OWNER_EMAIL` and `N8N_OWNER_PASSWORD` from `deploy/.env`, once `bootstrap` has created the owner.

n8n loads every built-in block but those that reach its own secrets, disk or host, which `NODES_EXCLUDE` leaves out ([ADR 0051](../docs/adr/0051-a-workflow-drafter-may-propose-any-n8n-block-code-explains-every-workflow-and-an-approvers-yes-sets-up-a-flagged-workflow.md)). So its port is published on the laptop only, as anyone who reaches n8n can call a Webhook a member published. Code, AI Transform, the Code Tool, Sort and Item Lists run their code in `n8n-runners`, n8n's external task runner, which holds none of n8n's secrets and shares a network with n8n alone. n8n's broker listens only on its address on that network, so no other service reaches port 5679. Both read `N8N_RUNNERS_AUTH_TOKEN`, which `deploy/make-env.sh` adds to an older `deploy/.env`. To change the token, delete its line from `deploy/.env`, run `deploy/make-env.sh`, and run `docker compose -p <project> -f deploy/compose.yaml up -d n8n n8n-runners`. The block `x-n8n-guards` holds the settings that keep a workflow's code and files away from n8n's secrets. n8n and `bootstrap` both get it, and bootstrap fails the start unless each holds. `scripts/n8n-guards.sh` checks this file.

On the team's dev machine port 8000 is taken, so set `PLATFORM_API_HOST_PORT=18000` in `deploy/.env`.

The activity log's readers read a copy in the Cosmos DB emulator, service `cosmos` (ADR 0031). Its image is about 600 MB to download and 1.6 GB on disk. It has no host port. To see one run's events, run:

```sh
docker compose -f deploy/compose.yaml exec cosmos cosmoshell.sh -c \
  "query \"SELECT * FROM c WHERE c.runId = '<run id>' ORDER BY c.seq\" --database=activity --container=run_events"
```

Set `ACTIVITY_READER=postgres` in `deploy/.env` to read from PostgreSQL instead, as a DevNet without Cosmos DB would. The copy goes on either way. `docker compose stop cosmos` and `start` keep its data, and `down` deletes it. PostgreSQL keeps every event, so after a `down` without `-v` the copier fills the new emulator again from the start.

The copier checks the copy every 5 seconds, even when nothing new is logged. If the emulator, its database or its container is made again while platform-api runs, the copier fills it again within seconds. Until it has, readiness says the copy is behind, and the live view and the AI troubleshooter read PostgreSQL.

At each start, the emulator's own start script upgrades its packages from packages.microsoft.com (`tdnf distro-sync`). That needs the internet, which DevNet does not have. It also writes about 585 MB into the container, and it means the image digest no longer pins what runs. So compose points packages.microsoft.com at 127.0.0.1 for the `cosmos` service (`extra_hosts`). The upgrade then finds nothing to do, and the emulator runs exactly the pinned image. CI's emulator gets the same mapping.

## Planner memory

By default the Planner keeps one current task per chat. Ask a side question and then say “Actually, Mondays” to change just the day. **New chat** starts fresh. After two hours of inactivity, the next message starts a new task. The database row can remain after that cutoff. A chat message cannot grant approval or put a workflow live.

When upgrading, run `scripts/up.sh` from the repository root to apply builder migrations 0075 and 0076 and rebuild the Portal, platform-api and agent-runtime. Both services use `PLANNER_TASK_STATE`. Leaving it unset or blank enables memory. An existing explicit `off` still takes precedence. To disable memory, set `PLANNER_TASK_STATE=off` in `deploy/.env` and rerun `scripts/up.sh`. This keeps saved work and revisions intact. The Planner mode is independent and still defaults to `rules`.

## Upgrading to DG13 (builder 0044)

Builder migration 0044 describes Jira again on every deploy record that names it, now that Jira has two identities: Jira, where our reads and n8n's Jira blocks go, and "Jira, for approved changes", the `JIRA_` account. It keeps every other system at the place the record named. [ADR 0061](../docs/adr/0061-the-only-approval-is-at-deploy-to-live-and-an-approval-switch-in-settings-can-turn-it-off.md) has the full note.

- Don't change `JIRA_` or `N8N_KEY_` settings in the same restart as this upgrade.
- First check the keys an Operator added for Jira or GitHub, which our reads use since DG13. Remove or accept each row:

  ```sh
  docker compose -f deploy/compose.yaml exec postgres psql -U postgres -d platform -c \
    "SELECT system, address FROM orchestration.system_keys WHERE source = 'operator' AND system IN ('jira', 'github')"
  ```

- A deploy that waited for an Approver at the upgrade stays off. Press Deploy to live again.

## The simulation n8n

The simulation n8n (ADR 0054) is a second n8n where a workflow version will be tried against mock systems before its test run. `compose.simulation.yaml` runs it as a stack of its own, never as part of the platform's:

- its own PostgreSQL, in memory, so it keeps nothing after it stops;
- our n8n image and its task runner, with the platform n8n's guards and bootstrap, its own encryption key, node key and start secret, and only mock keys;
- the simulation gateway, which our blocks there call in place of platform-api;
- mock GitHub, and mock Slack under the name `slack.com`, as in `compose.e2e.yaml`.

Every network in it is internal and nothing publishes a port, unless you open the sandbox n8n's editor (below), so nothing in it reaches the internet, the host or the platform's stack. The gateway also sits on `link`, a network that only platform-api joins, and only when you link the two stacks (below). The platform's n8n can never reach the gateway.

```sh
scripts/simulation.sh up      # makes up every key, starts it and waits for bootstrap
scripts/simulation.sh check   # checks it holds no real key and reaches only the mocks
scripts/simulation.sh drive   # runs our blocks through the gateway, one scenario at a time
scripts/simulation.sh logs    # prints its logs
scripts/simulation.sh down    # removes its containers, networks and volumes
```

### The simulation gateway

Our blocks in the simulation n8n call `http://gateway:8600` (ADR 0054, section 3). The gateway is its own service. It runs platform-api's image, but only its own app (`platform_api.orchestration.simulation_gateway`), and mounts platform-api's own router for our blocks, so each block gets the same answers, refusals and checks as from platform-api. It answers them from the simulated run's scenario:

- Read gets recorded items, mock GitHub's releases, or a source that is not found or does not answer in time.
- Agent gets a recorded reply. The gateway calls no model. As from platform-api, the Version checker's answer also says whether it found a newer release (`newer` when the reply proposes a change) and the newest release the run read, so the release check's Newer? block goes on to Ask for a yes.
- Ask for a yes gets the scenario's yes, no or no answer, and asks nobody. Only the simulation n8n is woken.
- Every write is refused with 403 "A simulation never writes.", as the write gateway refuses a test run's write. The gateway keeps how many of the changes proposed it would have made.
- Tell answers `would_have_sent` and sends nothing.

It holds only the simulation's node key and start secret, the simulation n8n's owner, and mock GitHub's address and mock Slack's made-up key. It has no database and no real Jira, Teams, Slack or model key. It keeps its simulated runs in memory, at most 200 and at most 256 KB of record each, so a restart forgets them, as the simulation's in-memory PostgreSQL forgets its n8n.

The simulation's driver uses four more routes, each signed with the simulation's start secret. `POST /simulation/v1/simulations` runs a whole simulation (ADR 0054, section 5): it takes a workflow version, and scenarios or none, which runs code's six templates, and recorded samples, which it scrubs first. It runs each scenario on a copy of its own, steers mock GitHub for it, grades it from the gateway's record and n8n's, then deletes the copy and sets mock GitHub back. It answers each verdict in plain words, what no scenario reached and what was not tried. `POST /simulation/v1/copies` takes a workflow version and makes its copy in the simulation n8n (ADR 0054, section 4): n8n's own GitHub and Slack blocks get mock keys that point at the mocks, Teams, Outlook, Gmail and (until a mock Jira runs here) Jira get pinned output, and a block the class file doesn't turn on is refused, with nothing made. It answers how each block runs, and lists the pinned ones as not tried. `POST /simulation/v1/starts` takes a workflow id and a scenario and answers the start item for n8n's run by hand. `GET /simulation/v1/runs/{nonce}` answers that run's record for the grader: each call in order, what was proposed, what Ask for a yes got, and how much the write would have made. The signature is in the module's docstring. `scripts/simulation_drive.py` uses all four, from inside the gateway's container. Its caller deletes a copy `/copies` made, as the drive does.

The builder uses nine more routes for drafts built in the sandbox n8n (ADR 0058, decision 3 and points 1 to 3 and 7). They are signed with their own secret, `SANDBOX_ROUTES_SECRET`, which only platform-api and the gateway hold, never the sandbox n8n or its task runner, as people sign in to its editor. Each refuses the start secret and the node key, and a gateway without the secret refuses them all. Each draft route names the copy's owner and the revision's digest. The owner is an opaque key the caller names, such as `drafted:<drafted_id>`, in lower-case letters, a colon, and up to 64 letters, digits, `_` or `-`. Two drafted workflows with the same plan share a digest, so the gateway keeps copies by owner and digest and acts only on the owner's own copy. `POST /simulation/v1/drafts/{owner}/{digest}` takes the revision's document and makes its copy for editing, once for each owner and digest: it keeps every block n8n loads, drops every key reference and the platform's settings, takes no pinned output, and is never run. The gateway reads it back and compares it with the revision in sandbox form, and removes it when n8n kept something else. `GET` and `DELETE /simulation/v1/drafts/{owner}/{digest}` read it as n8n holds it now and remove it. `GET` and `DELETE /simulation/v1/drafts/{owner}/{digest}/copies/{workflow_id}` do the same for the copy the builder kept, by its id, so they still work after the gateway restarts and no copy is left behind. `POST /simulation/v1/drafts/{owner}/{digest}/move` moves it into an Operator's own space for Edit in n8n. When the Operator presses Done, the builder keeps what they made as a new revision, and `POST /simulation/v1/drafts/{owner}/{digest}` with `adopt` changes their copy in place to that revision, so each drafted workflow keeps one copy. `POST /simulation/v1/drafts/{owner}/{digest}/copies/{workflow_id}/return` then moves it back to the gateway's own space, so the Operator can't keep changing a copy the platform no longer tracks. No route reads, adopts, moves or removes a workflow the gateway knows as another owner's copy. `POST /simulation/v1/accounts` makes an Operator's member account by email, or answers the one there with n8n's password link while it waits, and `POST /simulation/v1/accounts/end` ends it. The gateway keeps which copy and account it made in memory. When the sandbox n8n restarts, each is made again the next time it is asked for. No new network or port comes with them.

The simulation n8n's own environment holds the start secret too, because Start from the Portal checks a start with it. A workflow there can't read it: n8n keeps expressions from reading its environment, Code runs in the task runner, which holds none of n8n's settings, and the copies route refuses HTTP Request and Code. A draft's copy keeps them, but nothing runs it. A probe of what a person in the editor can read found none of the stack's secrets, and no way to the draft or account routes ([the evidence](../docs/evidence/2026-12-03-sandbox-editor-isolation/README.md)).

platform-api drives the gateway only when `SIMULATION_URL` and `SIMULATION_START_SECRET` are set (ADR 0054, PR 7). Then it tries each drafted revision with nothing still needed, and the drafted card shows the result. `SIMULATION_MODEL=on` lets the model write the cases and explain each failure, which are paid calls, so it stays off until the team lead sets a budget. Set it in `deploy/.env`. With it on and a model connected, an Operator can also press Refine it on a drafted card whose Check failed a case or reached no case at a block (ADR 0054, section 7), and Fix it for me on a change whose practice cases failed (ADR 0055, amended 9 Dec). A refinement has a fix's caps: $2 in the runtime, and 3 Scenario writer calls and 4 explainer calls in platform-api. Only a stack linked to the simulation sets the first two (below). Anywhere else the card says simulation isn't available here.

`FIX_MODEL=on` lets an Operator ask for Fix it for me on a stopped run (ADR 0055). Each fix makes paid calls, so it stays off until the team lead sets a budget. The cap has two parts. In the agent runtime, the coordinator counts every call it makes, with the AI troubleshooter's and the Fix drafter's, and stops the fix at $2. It also counts each call it asks platform-api to make at that call's most. In platform-api, each fix may ask the Scenario writer 3 times, once for its first cases and twice to reach blocks no case reached, and the explainer at most 4 times, whatever the runtime says. A fix proves its change on the simulation, so it needs the stack linked to the simulation too.

`FIX_REAL_READS=on`, the default in `compose.yaml`, lets a fix's practice runs replay what the stopped run read, with names, emails, links and written text removed (ADR 0072). Off, they play made-up data alone. Set it off in DevNet until NCS agrees to what is kept.

`scripts/simulation.sh` makes up each key with `openssl` at every start and never writes one to a file. It reads `deploy/.env` only for the start secret of a linked simulation. The compose project is `wab-sim` unless `SIM_PROJECT` names another, and `SIM_BUILD=0` starts from the images an earlier start built. It builds the platform's images from the same sources under their own tag, `sim`, so starting it never replaces an image the platform's stack runs. Docker shares the layers that match, so the extra disk is mostly what differs between the two builds.

`scripts/simulation_isolation.py` is the check. It reads this file and `compose.simulation-link.yaml` as compose renders them, and, with `--project`, the running stack: each service's settings against an allow list, the keys n8n holds, the routes out of n8n and the gateway, and who sits on its networks. It compares every value with the platform's keys in `deploy/.env`. With `--platform` too, it probes the linked platform from inside both stacks' containers (below). CI runs it in the `checks` job, starts the stack, runs it and drives the gateway in the `simulation` job, and runs it on both linked stacks in the `simulation-link` job.

### Linking platform-api to the gateway

On a laptop and in CI, platform-api can drive the gateway, so the Check card shows a real result, such as "Tried 6 cases on practice systems: 6 passed." (ADR 0054, "What the link chose"). Azure stays unlinked.

- The simulation makes `link`, its network for the gateway alone. `compose.simulation-link.yaml` joins platform-api to it, gives platform-api `SIMULATION_URL=http://simulation-gateway:8600`, and changes nothing else. The platform's n8n, PostgreSQL and agent runtime never join it, and the simulation n8n never leaves its own networks.
- The start secret and the sandbox routes' secret are the values both stacks hold. `deploy/make-env.sh` adds `SIMULATION_START_SECRET` and `SANDBOX_ROUTES_SECRET` to `deploy/.env`, 64 characters each. The link file gives both to platform-api, and `SIM_LINK=<platform's project> scripts/simulation.sh up` gives the start secret to the simulation n8n and the gateway, and the sandbox routes' secret to the gateway alone. Nothing prints them. platform-api and the gateway refuse either one shorter than 32 characters, and the two being the same.
- `SIMULATION_MODEL` stays off unless `deploy/.env` turns it on, so code's six templates run and no model is asked.

To link the team lead's `wab` stack, run these from the checkout it runs from, once this change is in that checkout:

```sh
deploy/make-env.sh                         # adds the two shared secrets to deploy/.env, once
SIM_LINK=wab scripts/simulation.sh up      # starts wab-sim, with the link wab-sim_link
docker compose -p wab -f deploy/compose.yaml -f deploy/compose.simulation-link.yaml \
  up --detach --no-deps --build platform-api
SIM_LINK=wab scripts/simulation.sh check   # proves the link from inside both stacks
```

The third command builds platform-api from the checkout and starts it again on the link. The rest of `wab` keeps running. To unlink, start platform-api again without the link file first, because the simulation can't remove its link while platform-api sits on it. `scripts/simulation.sh down` stops and names this command when it finds platform-api still on the link:

```sh
docker compose -p wab -f deploy/compose.yaml up --detach --no-deps platform-api
scripts/simulation.sh down
```

`scripts/up.sh` also starts platform-api without the link, so run the third command again after it. To start the simulation again, unlink, then run the link commands again from the second. A simulation project other than `wab-sim` has the link `<project>_link`, which the link file reads from `SIMULATION_LINK_NETWORK`.

With `SIM_LINK` set, `check` adds `--platform`. From inside the simulation n8n it tries every address of the platform's platform-api, PostgreSQL, n8n and agent runtime, and from inside the gateway every address but platform-api's. Each must fail. platform-api must reach the gateway by its name on the link, and the platform's n8n and agent runtime must reach none of the gateway's addresses. Each container that probes must reach a service of its own stack, so a blind probe can't pass. It allows the start secret only as the start secret of the simulation n8n and the gateway, and only the named platform's platform-api on the link. Linked or not, `check` also tries the host from inside the simulation n8n and the gateway, at the address each simulation network gives it, on ports 8000, 5678 and 5432 and each port a linked platform publishes. Each must fail. The name `host.docker.internal` never resolves on an internal network, so that name alone proves nothing.

`E2E_SIMULATION=on scripts/e2e.sh` does all of this on stacks of its own, as the `simulation-link` CI job runs it: it starts the simulation, then the platform with the link file, drafts the release check with the mock model, waits for the card's result, runs the check on both stacks, and removes both, the platform first.

### The sandbox n8n's editor

To run this checkout locally with the sandbox and its editor, use `scripts/local-up.sh` (`--dry-run` prints the steps, `--check-env` only checks `deploy/.env`). It does the three commands below and more. First it refuses to start anything unless `deploy/.env` holds `SIMULATION_START_SECRET` and `SANDBOX_ROUTES_SECRET` (32 characters or more, and different), a `SANDBOX_EDITOR_URL` that platform-api accepts, and `N8N_MCP_AUTH_TOKEN` when `DRAFTER_KNOWLEDGE_URL` is set. `deploy/make-env.sh` writes `SANDBOX_EDITOR_URL=http://sandbox.localhost:5690` and fills it in an old `.env` that holds it blank. Then it starts the stack, links platform-api, runs `scripts/simulation.sh check`, and fails when a smoke check misses: the Portal and `/healthz` answer 200, the editor answers 200 at `/signin` and 421 for a wrong Host, platform-api holds the same `SANDBOX_EDITOR_URL` as `deploy/.env`, and, with knowledge on, the agent runtime holds `DRAFTER_KNOWLEDGE_URL` and n8n-mcp's telemetry is off. It ends by listing which Operators can edit in the sandbox, and says to give an Operator n8n access on Settings, People when none can. platform-api also logs a warning at start when `SIMULATION_URL` is set and `SANDBOX_EDITOR_URL` is empty.

People edit drafts in the sandbox n8n, never in the platform's (ADR 0058, decision 3). On a laptop its editor opens on one port, at its own host name:

```sh
# In deploy/.env, set SANDBOX_EDITOR_URL=http://sandbox.localhost:5690
SIM_LINK=wab SIM_EDITOR_PORT=5690 scripts/simulation.sh up
docker compose -p wab -f deploy/compose.yaml -f deploy/compose.simulation-link.yaml \
  up --detach --no-deps --build platform-api
```

- `SIM_EDITOR_PORT` lays `compose.simulation-editor.yaml` over the stack. Without it the sandbox publishes no port. CI's `simulation` job opens it, so its check covers it.
- Open it at `http://sandbox.localhost:5690`. Browsers send a host name's cookies whatever the port, so the editor has a name of its own, and the real n8n's sign-in, for `localhost` or `127.0.0.1`, never reaches it. n8n 2.42.6 can't rename its sign-in cookie (`n8n-auth`), so the name is what keeps the two apart. Don't change it to `localhost` or an address, and if anyone overrides the host name, don't open the sandbox editor and the real n8n in one browser profile. platform-api refuses a `SANDBOX_EDITOR_URL` at `localhost` or an IP address.
- Docker publishes no port from an internal network, so a small forwarder, the `editor` service, sits on the sandbox's network and on one of its own, published on 127.0.0.1 alone. It runs platform-api's image with only `platform_api.orchestration.sandbox_editor`, holds no setting, and takes one checked request per connection: Host must be `sandbox.localhost:<port>` (421 otherwise), an Origin its own (403), the path's first part one the editor needs (404 otherwise, so n8n's webhooks, forms, MCP and public API are never reached from a browser), and anything it can't read is 400. The sandbox n8n stays on its internal networks and reaches nothing outside its stack.
- Settings shows each Operator with n8n access their account there. Asking makes it through the gateway, by their email, and the password link is sealed in `orchestration.sandbox_accounts` and shown at `SANDBOX_EDITOR_URL`. An account whose person loses access is ended within 15 seconds. `SANDBOX_EDITOR_URL` needs `SIMULATION_URL` and `SETTINGS_ENCRYPTION_KEY`.
- Where no sandbox editor is linked, as on Azure today, nobody edits in n8n, and Settings says so.
- Nobody edits a draft or a live workflow in the platform's own n8n, and only the platform's own account works there (ADR 0058, decision 5). The platform makes no staff account there and opens no workflow there for anyone. What staff access left from before, a workflow held in someone's space or a staff account, is taken back and ended at start and each minute after by `platform_api/legacy_n8n_drain.py`, which logs "the legacy n8n drain has nothing left" and stops once it is done.

## Langfuse

The agent runtime traces each Planner turn and agent task in Langfuse, which we host ourselves (ADR 0050). Langfuse is off by default, behind the `langfuse` profile. Its images are about 2.6 GB on disk, and the profile peaked at 3.3 GiB of memory beside the stack's 1.3 GiB, so check `docker system df` first.

```sh
deploy/make-env.sh                       # adds the Langfuse passwords and keys to an old .env
# In deploy/.env, set LANGFUSE_BASE_URL=http://langfuse-web:3000
docker compose -f deploy/compose.yaml --profile langfuse up --build --wait
```

- Tracing stays off until `LANGFUSE_BASE_URL` is set. The project keys follow it, so the agent runtime and platform-api get all three Langfuse settings or none.
- Open http://localhost:3000 and sign in with `LANGFUSE_INIT_USER_EMAIL` and `LANGFUSE_INIT_USER_PASSWORD` from `deploy/.env`. On Azure only the team's Entra group can sign in.
- `langfuse-db` makes Langfuse's role and database in our PostgreSQL, on a new volume or an old one. It runs once per start and stops.
- Azurite stands in for Azure blob storage, as in Langfuse's own Azure setup. `langfuse/blob-container.js` makes the blob container, which Langfuse does not make itself.
- ClickHouse is capped at 1.5 GiB and uses `langfuse/clickhouse.xml`. The Azure VM uses the same cap and file, and `infra/scripts/check-langfuse-images.sh` fails when the VM's images or this file differ from here.
- Telemetry to Langfuse is off. Langfuse's update check, a GitHub badge and onboarding videos still reach the internet.
- `docker compose -f deploy/compose.yaml --profile langfuse down -v` deletes the traces with the rest.

## Service health

Prometheus asks platform-api, agent-runtime, n8n and the Portal for their numbers every 30 seconds. Grafana draws them and tells Teams when a service is down, failing or slow ([ADR 0073](../docs/adr/0073-prometheus-and-grafana-show-when-a-service-is-down-failing-or-slow-and-teams-is-told.md)). Both are off by default, behind the `service-health` profile. Their images take about 1.7 GB of Docker's disk, so check `docker system df` first. The two may use up to 768 MiB of memory.

```sh
deploy/make-env.sh    # once: adds the two metrics keys and Grafana's password to an old .env
docker compose -f deploy/compose.yaml --profile service-health up --build --wait
```

- Open http://localhost:3001 and sign in as `admin` with `GRAFANA_ADMIN_PASSWORD` from `deploy/.env`. The folder Service health holds five dashboards: one for each service, and one for workflow runs.
- To send the alerts to Teams, set `SERVICE_ALERTS_WEBHOOK_URL` to the address of a Teams flow that only posts to the channel of whoever runs the platform. Don't use the approval requests channel. While it is empty, alerts show in Grafana alone.
- To keep an alert quiet during planned work, add a silence under Alerting in Grafana.
- On a new platform, the daily self-test and the key sweep haven't run yet. Platform check failing waits 26 hours for their first run, then it fires. Old AI traces stay waits for its first try in the same way.
- The settings, rules and dashboards are files in `service-health/`. Grafana can't save over them. Change the file, then run the command above again.
- `python3 -I -B scripts/service_health.py` checks all of it on a stack of its own. `--made-up` starts only Prometheus and Grafana and reads made-up pages. `--drill services` and `--drill prometheus` stop each part and time the posts.

| Alert | Level | What it means |
| --- | --- | --- |
| Service down | Critical | A service didn't answer for 2 minutes |
| Prometheus down | Critical | Grafana can't read Prometheus, or Prometheus has stopped asking |
| Errors | Warning | More than 5 in 100 of a service's requests failed by its own fault, and at least 5 did |
| Slow | Warning | More than 5 in 100 requests took over 2 seconds on platform-api or 1 on the Portal, or n8n starts its work more than 1 second late |
| Platform check failing | Warning | One of platform-api's own checks has failed for 10 minutes |
| Old AI traces stay | Warning | Traces older than 60 days weren't deleted, often because Langfuse is stopped. Posted once, with no reminder |

Each post says what is wrong and what to do next. A Jira that doesn't answer never causes one.

## n8n-mcp for the workflow drafter

The workflow drafter may read n8n's community templates and block docs through n8n-mcp's knowledge tools (ADR 0060). It is off by default, behind the `knowledge` profile.

```sh
deploy/make-env.sh                       # adds N8N_MCP_AUTH_TOKEN to an old .env
# In deploy/.env, set DRAFTER_KNOWLEDGE_URL=http://n8n-mcp:3000/mcp
docker compose -f deploy/compose.yaml --profile knowledge up --build --wait
```

- The drafter keeps its own three tools until `DRAFTER_KNOWLEDGE_URL` is set. The token follows it, so the agent runtime gets both or neither.
- `n8n-mcp` runs our image, `wab/n8n-mcp`, in HTTP mode with telemetry off, no n8n address and no key. `DISABLED_TOOLS` turns off every tool but the seven knowledge tools, and it answers only with the token.
- `deploy/n8n-mcp/Dockerfile` rebuilds n8n-mcp's database from the blocks of our pinned n8n, so it gives the drafter the block versions our n8n runs. `scripts/check-n8n-mcp-matches.sh` fails when the two disagree, and CI runs it. The agent runtime also keeps the knowledge tools off when n8n-mcp gives other versions of a few blocks than its catalogue.
- It sits on the `knowledge` network alone with the agent runtime. The network is internal, so it has no way out, and nothing publishes its port.
- Its file system is read-only. The image's start script copies its database of about 45 MB into a memory-backed folder at each start.
- A knowledge call that fails or takes over 10 seconds comes back to the drafter as "Not used", and the draft goes on with our catalogue.
- Azure doesn't run it yet.
