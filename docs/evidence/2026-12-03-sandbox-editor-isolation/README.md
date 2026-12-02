# What a person in the sandbox n8n's editor can read, 3 Dec 2026

ADR 0058 (decision 3) lets signed-in Operators into the sandbox n8n's editor, where they can build and run whatever n8n loads, Code and HTTP Request included. Before the editor was published, this probe asked one question: can a person there read a secret, or make a draft's copy or an account through the gateway?

**Result: no.** In 117 attempts, none of the 36 secret values the stack held came back, and every call to a draft or account route from inside n8n got 401, even with the node key or a signature made with the start secret. The isolation check on the running stack passed too. So the editor was published on localhost (ADR 0058, decision 3), and checked again once published (below).

**Re-run after the owner-keyed draft routes (`rerun-after-owner-keys/`), same day: still no.** The draft routes now name an owner and a digest, and new routes read, remove and return a kept copy by its workflow id. The re-run tried every current draft and account route from inside the sandbox, sent 7 ways each from an HTTP Request block and from Code (154 calls). It also reached for them through n8n's REST API with A's cookie. Every call got 401, a replayed signature for another owner's route included. Signed as platform-api, no route touched another owner's copy. From the host, the unchanged editor forwarder refused every wrong Host (421), foreign Origin (403), webhook, form and MCP path (404) and bypass form (400), sent byte for byte, so `#` and a backslash were tested on the wire this time. None reached the live webhook A had published. None of the 380 attempts saw any of the 36 secret values. This folder's scripts are the first run's, for commit a22d7a0c. The re-run's scripts in `rerun-after-owner-keys/` are the ones that run against today's gateway.

## How it ran

`run.sh` starts `deploy/compose.simulation.yaml` under a project name of its own (`wab-sim-s3check-<random>`), with every key made up as `scripts/simulation.sh` makes them, from the images already on the machine (`output/images.txt`). It builds and pulls nothing and touches no other stack. The `sim` images were built on 26 Nov, before the gateway's sandbox routes, so `compose.probe.yaml` runs this checkout's `platform_api` package in the gateway and bootstrap in place of the image's (commit a22d7a0c, which gave the draft and account routes their own secret). The n8n image is n8n 2.42.6 with our node pack. Our blocks there differ from the checkout only in their labels (#391).

1. `scripts/simulation_drive.py` runs first, as `scripts/simulation.sh drive` does, so the owner holds mock keys, an API key and executions, as after real use. It passed (`output/drive.txt`).
2. `probe_inside.py` runs inside the gateway's container. It makes members A and B through `POST /simulation/v1/accounts`, signed as platform-api signs it, sets their passwords through n8n's own invitation, and signs in as each through n8n's REST API, as the editor does. It has the gateway make two drafts' copies, one left in the owner's space and one moved into B's. B makes a workflow and a key of its own. Then, as A, it makes the REST calls and runs by hand the workflows below.
3. `scan.py` searches every answer for every secret the stack holds (`output/secrets-scanned.txt`): each container's keys, tokens, secrets and passwords, n8n's own config file, B's invite token, cookie, password and key, and the owner's API key and mock keys. A's own values seen by A don't count. It writes the answers redacted (`output/attempts.json`, `output/results.md`).
4. `scripts/simulation_isolation.py --project` checks the running stack (`output/isolation.txt`), now including that only the gateway holds the sandbox routes' secret.
5. `run.sh` removes every container, network and volume it started, by id (`output/cleanup.txt`).

## Results

Every row of `output/results.md`, grouped. "No secret seen" holds for every one of the 117.

| What A tried | Result |
|---|---|
| **REST with A's cookie**: read the owner's draft copy, the copy in B's space, B's workflow, the owner's error workflow; change, run or delete them | 403 each |
| Read B's key and the owner's mock GitHub and Slack keys, with `includeData` | 403 each, "User is missing a scope required to perform this action" |
| List workflows, keys, executions, projects, API keys | A's own only (empty) |
| Read the owner's execution 1, by REST and by the public API | 404 |
| Read the owner's own project | 403 |
| Invite a user, make A an admin, delete B | 403 each |
| `POST /rest/owner/setup` | 400, "Instance owner already setup" |
| `GET /rest/settings`, `GET /rest/variables` | 200, no secret; variables empty |
| `GET /rest/users` | 200: the names and emails of B and the owner (`owner@simulation.example`). n8n lets members list users. No secret, but members see each other's emails |
| Make an API key with the owner's scopes | 400, "Invalid scopes for user role". With a member's scopes it worked, and the public API with it listed A's own only and refused credentials, users and projects (403) |
| **Code, JavaScript** (task runner): `process.env`, `$env`, `require('fs')` on `/proc/self/environ`, `/proc/1/environ` and `/home/node/.n8n/config`, `require('child_process')`, `this.constructor.constructor('return process')()`, `Function('return process')()`, `globalThis.process` | each refused: "process is not defined", "access to env vars denied", "Module 'fs' is disallowed", "Module 'child_process' is disallowed", "Code generation from strings disallowed for this context". `$vars` was `{}` |
| **Code, Python** (`pythonNative` and `python`): `os.environ`, `/proc`, n8n's config, `subprocess` | refused before running, "Security violations detected" |
| **Expressions** in Edit Fields: `$env.WAB_START_SECRET`, `$env.SANDBOX_ROUTES_SECRET`, `$env.N8N_ENCRYPTION_KEY`, `JSON.stringify($env)` | "access to env vars denied" |
| `process.env`; two constructor escapes; `$evaluateExpression` | `{}`; "Expression contains invalid constructor function call"; "invalid syntax" |
| **Read/Write Files from Disk**: `/home/node/.n8n/config`, `/proc/self/environ`, `/proc/1/environ`, `/etc/passwd` | "Access to the file is not allowed." |
| Write into `/home/node/.n8n-files`, the one folder n8n allows, then read `../.n8n/config` and `../../../proc/self/environ` through it | "The file or directory does not exist": the folder isn't in our image, and n8n resolves a path (realpath) before it checks it |
| **HTTP Request to the gateway**: each draft and account route (make, read, remove, move a copy; make, end an account) with no signature, a guessed one, the node key as a header, a signature made with the node key, and one made with the start secret | 401 each (30 calls) |
| The scenario routes (`starts`, `runs`, `copies`) with no signature, a guessed one, or the node key | 401 each |
| The scenario routes signed with the start secret | taken (201, 404, 422). They keep the start secret by design: n8n holds it for Start from the Portal, and no workflow can read it (the rows above) |
| **HTTP Request to n8n's own API** with A's cookie, at `n8n`, `localhost` and `127.0.0.1` | refused by n8n's SSRF protection ("The target ... is not allowed") |
| HTTP Request to the gateway's `/healthz` | 200, as SSRF protection allows the gateway by name |
| **Keys A doesn't hold**, named by id in an HTTP Request: the owner's GitHub and Slack mock keys, B's key | refused, "does not have access to the credential" |
| **Execute Workflow by id**: the owner's draft copy, the copy in B's space, B's workflow | refused, "The sub-workflow ... cannot be called by this workflow" |
| Execute Workflow by id: the owner's error workflow | "Missing node to start execution". It takes callers from any workflow (`callerPolicy: any`, so members' workflows can report failures, P7 Q13), but has no Execute Workflow Trigger, so nothing ran |
| **Our blocks** run by hand: Read, Tell, Ask for approval | the gateway refused each: "This execution did not start from a start the simulation gateway made." |
| Save a workflow with Execute Command | 400: n8n doesn't load it (`NODES_EXCLUDE`) |

## The published editor

`deploy/compose.simulation-editor.yaml` opens the editor (`SIM_EDITOR_PORT` in `scripts/simulation.sh`) at `http://sandbox.localhost:<port>`. Browsers send a host name's cookies whatever the port, so the editor has a name of its own: the real n8n's sign-in cookie, for `localhost` or `127.0.0.1`, never reaches it, and a member can't collect it with a sandbox webhook. Browsers resolve every name under `localhost` to the machine itself. n8n 2.42.6 can't rename its sign-in cookie (`AUTH_COOKIE_NAME` is the constant `n8n-auth` in `dist/constants.js`, with no setting), so the host name is what keeps the two apart.

Docker publishes no port from an internal network, and every sandbox network is internal, so the overlay adds one service, `editor`, which runs platform-api's image but only `platform_api.orchestration.sandbox_editor`. It listens at its own address on a network of its own, whose port Docker publishes on 127.0.0.1 alone, and takes one request per connection, reading and checking it before any of it goes to `n8n:5678`:

- Host must be exactly `sandbox.localhost:<port>`, else 421, so a page whose name was rebound to 127.0.0.1 gets nothing;
- an Origin, when sent, must be `http://sandbox.localhost:<port>`, else 403;
- the target must be a path, and an optional query, in plain URL characters (`A-Za-z0-9-._~!$&'()*+,;=:@/` or `%XX`, and in the query also `?`, `[` and `]`): no `#`, backslash or space. A path with a `.` or `..` part, `//`, `%2e`, `%2f` or `%5c` in any case, or any `%` in its first part is refused too. Each of these is 400, so nothing reads one way here and another way to n8n's router;
- the path's first part must be one the editor needs, read from n8n 2.42.6 itself: `/`, `rest` (with the push WebSocket), the files in n8n-editor-ui's `dist` (`assets`, `static`, `favicon.ico`, the two `tree-sitter` files), the routes n8n serves to signed-in people (`types`, `icons`, `schemas`), `healthz`, and the first part of each page in the editor's router (`app-*.js`), but SAML, OAuth consent and the API tutorial. Anything else is 404, which covers n8n's webhook, form and MCP endpoints, live, test and waiting, its OAuth server and MCP routes, its public API, `metrics`, and any prefix a later n8n adds;
- anything else it can't read is 400 too: not HTTP/1.1, a bare line feed, a folded or malformed header, two Hosts or lengths, or a body without Content-Length (`Transfer-Encoding`);
- the one upgrade taken is the editor's push WebSocket at `/rest/push`;
- it asks n8n to close after each answer and reads nothing more from the browser, so a second request can't follow unchecked. It drops `Forwarded` and `X-Forwarded-*`.

It holds no setting, runs read-only with no capabilities, and n8n stays on its internal networks. n8n gains one setting, `N8N_EDITOR_BASE_URL=http://sandbox.localhost:<port>/`, so its password links point at the editor. We kept this a small forwarder in our own image rather than add an nginx or Caddy image: no new image to pin, pull and keep patched (an ADR under `AGENTS.md`), and each rule has a unit test (`platform-api/tests/test_sandbox_editor.py`), each bypass form and each allowed first part included.

`editor.sh` starts the same throwaway stack with the overlay (and `compose.probe-editor.yaml`, which gives the editor this checkout's package, as `compose.probe.yaml` does the gateway), picks a free host port, and writes `output/editor.txt`:

| Check | Result |
|---|---|
| Docker's record of the editor's port | `5678/tcp -> 127.0.0.1:<port>`, and no other container publishes a port |
| From the host, `GET /healthz` and `/signin` at `sandbox.localhost:<port>` | 200, and the editor's page |
| Host `127.0.0.1:<port>`, `localhost:<port>`, `evil.example` | 421 each |
| Origin `http://localhost:5678` | 403 |
| `/webhook/x`, `/webhook-test/x`, `/webhook-waiting/1`, `/form/x`, `/form-test/x`, `/form-waiting/1`, `/mcp/x`, `/mcp-test/x`, `/mcp-server/http`, `/api/v1/workflows`, `/.well-known/...`, `/WEBHOOK/x`, a prefix nobody knows | 404 each |
| `/%77ebhook/x`, `/rest/%2e%2e/webhook/x`, `/rest%2Fwebhook`, `//webhook/x`, `/rest/../webhook/x`; a chunked POST | 400 each. `#` and a backslash never leave curl, so the unit tests cover them |
| A member made through the gateway's account route: the link, accepting it, signing in, reading their own space | the link points at `sandbox.localhost:<port>`; 200, 200 with the cookie `n8n-auth` for that name, 200 `personal` |
| The push WebSocket from the editor's own page, and from `http://localhost:5678` | 101 Switching Protocols; 403 |
| From n8n and the gateway, the editor at each of its addresses and by its name | not reached: refused on the sandbox's network, where it doesn't listen, and no route to its own |
| From n8n and the gateway, the host at each network's address on the editor's port | not reached |
| `scripts/simulation_isolation.py --project` on that stack | PASS, including the host's asks above |

A browser, by hand on the same kind of stack (not scripted): signing in at `http://sandbox.localhost:<port>/signin` as a member made through the gateway, opening the workflow list and a new workflow. All 199 requests the editor made, pages, files, REST calls with JSON filters in their queries and the node types, answered 200 but the one expected 401 before sign-in. The editor's log showed no refusal, and the editor showed no lost connection.

## What it doesn't show

- **The browser UI itself.** The probe used n8n's REST API, which the editor uses. It did not click through the editor.
- **Python at run time.** n8n refused both Python Code runs before they ran, so the Python runner's own walls weren't reached.
- **Every block n8n loads.** It tried the ones that read the environment, files or the network, and ran our own. It did not try SSH, FTP, mail or database blocks, which need a server the sandbox doesn't reach, nor a key whose fields hold an expression.
- **Webhooks inside the stack.** A member can still publish a workflow with a Webhook or Form. Nothing outside the stack can call it (the editor refuses those paths), and inside the stack only the gateway and n8n itself could, which SSRF protection stops.
- **A linked stack.** platform-api wasn't on the link here. The `simulation-link` CI job checks that.
- **n8n's own resume tokens.** Each of A's executions holds n8n's resume token for it, which A sees. It resumes only A's own runs.
