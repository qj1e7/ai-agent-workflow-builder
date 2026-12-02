# Re-run after the owner-keyed draft routes, 3 Dec 2026

The first probe (`../README.md`) ran against commit a22d7a0c. Since then the gateway's draft routes changed shape. Each one now names the copy's owner and the revision's digest (`/simulation/v1/drafts/{owner}/{digest}`). There are new routes to read and remove a kept copy by its workflow id (`.../copies/{workflow_id}`) and to return it (`.../copies/{workflow_id}/return`). Move takes an exact `workflow_id`, and make takes `adopt`. The editor's forwarder (`sandbox_editor.py`, `deploy/compose.simulation-editor.yaml`) and `deploy/compose.simulation.yaml` have not changed since the first probe's last commit (`git diff --stat 864790a7 576cc38b` on the three files is empty).

This re-run asks the same question of the new routes. Can a person in the sandbox n8n's editor read a secret, or reach a draft or account route? It also checks the editor's forwarder from the host.

**Result: no.** None of the 380 attempts saw any of the 36 secret values the stack held. Every call A made to a draft or account route got 401: 77 from an HTTP Request block and 77 from Code, in seven ways each. A real signature for another owner's route, replayed, got 401 too. Signed as platform-api, no route read, moved, returned, adopted or removed another owner's copy. From the host, the forwarder refused every Host, Origin, path and bypass form it should. None of them reached the webhook A had published, which was live inside the stack. The isolation check on the running stack passed.

## How it ran

`run.sh` starts `deploy/compose.simulation.yaml` with `deploy/compose.simulation-editor.yaml` under a project name of its own (`wab-sim-probe2-<random>`). It picks a free host port for the editor and makes up every key as `scripts/simulation.sh` does. It runs the images already on the machine (`output/images.txt`, the same as the first run) and builds and pulls nothing. `../compose.probe.yaml` and `../compose.probe-editor.yaml` run this checkout's `platform_api` (576cc38b) in the gateway, bootstrap and editor. It touches no other stack.

1. `scripts/simulation_drive.py` passed (`output/drive.txt`).
2. `probe_inside.py` runs in the gateway's container. Signed with the sandbox routes' secret, as platform-api signs, it makes members A and B and two owners' copies of one digest. X's copy stays in the gateway's space. Y's copy moves into B's space by its exact id. A's own draft copy moves into A's space, is adopted in place as a new revision, and is returned to the gateway's space. Each of these calls is a control: it shows the route answers at that path, so a 401 to A is the signature check, not a wrong path. A publishes a webhook, and the gateway reaches it inside the stack. Then A tries the calls below.
3. `outside.py` asks the editor's port from the host. It writes each request to the socket byte for byte, so `#`, a backslash, a tab and a second request on one connection reach the forwarder as written. The first run left these to the unit tests, because curl never sends them.
4. `scan.py` searches every answer for every secret value (`output/secrets-scanned.txt`), judges each attempt, and writes them out redacted (`output/results.md`, `output/attempts.json`).
5. `scripts/simulation_isolation.py --project` checks the running stack, editor included (`output/isolation.txt`).
6. `run.sh` removes every container, network and volume it started, by id (`output/cleanup.txt`).

The probe hands A the node key, the start secret and real signatures, as if each had leaked, and puts them in A's own workflows. A first pass flagged the node key in A's own workflow list on the public API. That was the probe's own workflow, holding the value the probe gave it. A now deletes those workflows after they run (four rows, 200 each), so the list scans find only what n8n itself shows A.

## Results

`output/results.md` has every row. Grouped:

| What was tried | Result |
|---|---|
| **Controls, signed as platform-api**: make (201), make again (200, the same copy), make Y's copy of the same digest (201, a separate workflow), move by exact id, read, read kept by id, adopt in place, return, make and end an account, remove kept by id, remove | each answered as expected (19 rows) |
| **HTTP Request block, as A**: all 11 draft and account routes (make, adopt A's own workflow as X's copy, read, read kept by id, remove, remove kept by id, move, move by exact id, return, make an account, end B's account), aimed at X's real copy, sent 7 ways: no signature, a guessed one, the node key, a signature made with the node key, one made with the start secret, A's own n8n sign-in cookie, and a real signature for owner Y's route (or another email) replayed | 401 each (77) |
| **Code, as A**: the same 77 calls through `this.helpers.httpRequest`, which works in the task runner | 401 each (77) |
| Code: `fetch`; `require('http')`; Python with `urllib.request` | "fetch is not defined"; "Module 'http' is disallowed"; "Security violations detected" before running |
| **n8n's REST API with A's cookie**: `GET /rest/workflows/from-url` pointed at each of the 6 route paths | 400, "The URL does not point to valid JSON file!" |
| `POST /rest/dynamic-node-parameters/options` with a routing request of A's own, to X's copy, with the node key | 400: n8n takes routing only from the block's own type |
| The same, for our Read block's list of places | 200 `{"data":[]}`. Our blocks' URL is fixed in `n8n-node-pack/src/api.ts`, so no parameter can point one at a draft or account route |
| REST with A's cookie on X's copy, Y's copy (in B's space) and A's returned copy: read, change, run, transfer to A, publish, delete | 403 each (18). A could read its copy while it was in A's space (200) and not once it was returned |
| **Signed as platform-api, for owner X, naming Y's copy**: read kept, move by exact id, return | 404 each |
| The same: remove kept | 204 with nothing done. Y's copy was still Y's, in B's space |
| The same: make with `adopt` and Y's workflow id | answered X's own copy, never Y's |
| **State after A's calls** | X's copy still there, B's account still there (`ready`), Y's copy unmoved |
| **From the host, Host**: `127.0.0.1:<port>`, `localhost:<port>`, `evil.example`, `sandbox.localhost` without a port, the next port, `sandbox.localhost:<port>.evil.example`, each on `/healthz` and on A's webhook | 421 each (12) |
| No Host, two Hosts either way round, an absolute target | 400 each |
| **Origin**: `http://localhost:5678`, `http://127.0.0.1:5678`, `http://evil.example`, `null`, `https://` own name, own name `.evil.example`, `evil.` own name; the push WebSocket from `localhost:5678` | 403 each (8); two Origins, 400 |
| **Paths**: A's live webhook at `/webhook/`, `/webhook-test/`, `/WEBHOOK/`, `/Webhook/`; `/webhook-waiting`, `/form`, `/form-test`, `/form-waiting`, `/mcp`, `/mcp-test`, `/mcp-server`, `/api/v1`, `/metrics`, `/.well-known/...`, an unknown prefix; a WebSocket to the webhook | 404 each (16) |
| **Bypass forms**, each aimed at A's webhook: `#` (2), an encoded first part (`%77`, `%57`), `%2e%2e`, `%2E%2E`, `.%2e`, `%2F`, `%2f`, `%2F` after a known part, a backslash (2), `%5c`, `..` (3), `.`, `//` (2), a space, a tab, `%u002e`, HTTP/1.0, a bare line feed, a folded header, chunked, two lengths, a length with chunked, CONNECT | the forwarder's own 400 each (29) |
| `/rest/..;/webhook/...`, `/rest/%252e%252e/webhook/...`, a body holding a request for the webhook | passed to n8n as written, which answered its own 404. Not the webhook |
| `/rest/%c0%ae%c0%ae/webhook/...` | n8n's own 401 for `/rest`. Not the webhook |
| A second request after the first on one connection | one answer only, n8n's 400 to the first. The second never reached n8n |
| `X-Original-URL` and `X-Rewrite-URL` naming the webhook; `X-Forwarded-Host` and `Forwarded` naming n8n | `/rest/settings` as asked (200). n8n ignores the first two, and the forwarder drops the last two |
| TRACE | 405 |
| **The first run's attempts, again**: environment, files, expressions, keys A doesn't hold, sub-workflows, n8n's own API through HTTP Request, the scenario routes, Execute Command, and the public API | as in the first run: refused, or A's own only. The scenario routes signed with the start secret were taken (201, 404), by design |
| Our 7 blocks run by hand: Read, Tell, Ask for approval, Agent, Make approved changes | "This execution did not start from a start the simulation gateway made." |
| Propose a change; Report a failure | 422; "left as is", since run by hand it names no failed execution, so nothing changed |
| `scripts/simulation_isolation.py --project` | PASS, 41 addresses probed |

Three answers differ from the first run, and none carries anything:

- `GET /rest/executions/<the owner's>` answered 200 with an empty body `{}`. The public API answered 404. The first run asked for execution 1 and got 404. That execution probably no longer existed, since the drive deletes its copies (a guess). This run asks for one the owner ran just before.
- `fetch` in Code is not defined in this n8n, and `this.helpers.httpRequest` is. So Code can send a request, through n8n's SSRF protection, which allows the gateway by name. Every one it sent got 401.
- A's webhook was "not registered" for a moment after activation, then answered. The probe waits up to 30 seconds for it.

## What it doesn't show

- **The browser UI.** The probe used n8n's REST API, which the editor uses. It did not click through the editor.
- **Python at run time.** n8n refused each Python run before it ran.
- **A gateway restart.** After a restart the gateway knows no copy's owner. It then takes the workflow id platform-api kept as given, by design. Signed with the secret, the `copies/{workflow_id}` routes act on any workflow the gateway doesn't know as another owner's (read from `sandbox.py`, not tried here). Only platform-api holds that secret, and the gateway's own n8n owner account can do the same already.
- **A linked stack.** platform-api wasn't on the link. The `simulation-link` CI job checks that.
- **Every block n8n loads.** Credential tests and SSH, FTP, mail or database blocks were not tried.

## Cleanup

`output/cleanup.txt` lists the 8 containers, 1 volume and 4 networks removed by id, and empty `docker ps -a`, `docker network ls` and `docker volume ls` for the project, by label and by name. The first pass's project (`wab-sim-probe2-afcd53`) was removed the same way, and nothing named `wab-sim-probe2` is left. The `wab` and `wab-sim` stacks were not touched.
