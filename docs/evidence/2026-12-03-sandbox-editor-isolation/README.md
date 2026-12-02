# What a person in the sandbox n8n's editor can read, 3 Dec 2026

ADR 0058 (decision 3) lets signed-in Operators into the sandbox n8n's editor, where they can build and run whatever n8n loads, Code and HTTP Request included. Before the editor was published, this probe asked one question: can a person there read a secret, or make a draft's copy or an account through the gateway?

**Result: no.** In 117 attempts, none of the 36 secret values the stack held came back, and every call to a draft or account route from inside n8n got 401, even with the node key or a signature made with the start secret. The isolation check on the running stack passed too. So the editor was published on localhost (ADR 0058, decision 3), and checked again once published (below).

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

`deploy/compose.simulation-editor.yaml` opens the editor (`SIM_EDITOR_PORT` in `scripts/simulation.sh`). Docker publishes no port from an internal network, and every sandbox network is internal, so the overlay adds one service, `editor`, which runs platform-api's image but only `platform_api.orchestration.sandbox_editor`: it listens at its own address on a network of its own, whose port Docker publishes on 127.0.0.1 alone, and passes bytes to `n8n:5678` and nowhere else. It holds no setting, runs read-only with no capabilities, and n8n stays on its internal networks.

`editor.sh` starts the same throwaway stack with the overlay (and `compose.probe-editor.yaml`, which gives the editor this checkout's package, as `compose.probe.yaml` does the gateway), picks a free host port, and writes `output/editor.txt`:

| Check | Result |
|---|---|
| Docker's record of the editor's port | `5678/tcp -> 127.0.0.1:<port>`, and no other container publishes a port |
| From the host, `GET /healthz` and `/signin` at 127.0.0.1:`<port>` | 200, and the editor's page |
| A member made through the gateway's account route accepts the invitation and signs in at 127.0.0.1:`<port>`, then reads their own space | 200, 200, 200 `personal`. The gateway's link holds n8n's own address (`n8n:5678`), which platform-api rewrites to `SANDBOX_EDITOR_URL` |
| From n8n and the gateway, the editor at each of its addresses and by its name, on 5678 | not reached: refused on the sandbox's network, where it doesn't listen, and no route to its own |
| From n8n and the gateway, the host at each network's address on the editor's port | not reached |
| From the editor, `n8n:5678` | reached, so the probe sees a route |
| `scripts/simulation_isolation.py --project` on that stack | PASS |

## What it doesn't show

- **The browser UI itself.** The probe used n8n's REST API, which the editor uses. It did not click through the editor.
- **Python at run time.** n8n refused both Python Code runs before they ran, so the Python runner's own walls weren't reached.
- **Every block n8n loads.** It tried the ones that read the environment, files or the network, and ran our own. It did not try SSH, FTP, mail or database blocks, which need a server the sandbox doesn't reach, nor a key whose fields hold an expression.
- **Webhooks.** A member can publish a workflow with a Webhook. The editor's port serves `/webhook/` too, on 127.0.0.1 only, so anything on the laptop can call one.
- **A linked stack.** platform-api wasn't on the link here. The `simulation-link` CI job checks that.
- **n8n's own resume tokens.** Each of A's executions holds n8n's resume token for it, which A sees. It resumes only A's own runs.
