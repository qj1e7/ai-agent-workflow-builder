# AI agent workflow builder

NUS-ISS MTech SE final year project, sponsored by CODESparks (NCS).

Support staff describe a repetitive Jira or Confluence task in plain English. A Planner agent brings in the specialist agents it needs, and the work runs with human approval in Microsoft Teams before any write action.

## Start here

- [CHECKPOINTS.html](CHECKPOINTS.html): every school milestone and what it needs, so nobody has to open the briefing slides. Download it and open it in a browser, or use the [shared page](https://claude.ai/artifact/4LsDyqMZGqaT63UWwpbxio), where the team ticks items and adds owners
- [CONTRIBUTING.md](CONTRIBUTING.md): set up your machine, and how we work day to day
- [AGENTS.md](AGENTS.md): team rules for humans and AI agents
- [GLOSSARY.md](GLOSSARY.md): the names we use
- [docs/adr/](docs/adr/): decisions we made, and why

## Run it locally

You need Docker Desktop running. Then, from the repository root:

```sh
scripts/up.sh
```

The first run writes `deploy/.env` with random dev secrets and builds the images, so it takes a few minutes. Later runs take under a minute. When it finishes you have:

| What | Where |
|---|---|
| Portal, the page a person opens | http://localhost:8080 |
| Portal over local HTTPS, when mkcert files are present | https://localhost:8081 |
| platform-api, with its OpenAPI page | http://localhost:8000/docs |
| n8n editor | http://localhost:5678 (sign in with `N8N_OWNER_EMAIL` and `N8N_OWNER_PASSWORD` from `deploy/.env`) |

`scripts/up.sh` automatically adds the HTTPS overlay when both files in `deploy/local-certs/` are present. It prints both Portal addresses in that case. Without those files, it starts HTTP only and uses `PORTAL_HOST_PORT` (default 8080). See [deploy/README.md](deploy/README.md#local-https) to set up a local certificate.

[Planner memory](deploy/README.md#planner-memory) is on by default. You can ask a question about a plan and then change a detail without repeating the task. Start a new chat to work on something else.

If a port is already taken on your machine, change it in `deploy/.env` and run `scripts/up.sh` again. The settings are `PORTAL_HOST_PORT`, `PLATFORM_API_HOST_PORT` (try `18000` when 8000 is taken) and `N8N_HOST_PORT`.

On Windows, if postgres stops with `init.sh: cannot execute: required file not found`, your copy of the repo has Windows line endings. `.gitattributes` prevents this for a new clone. To fix a copy you already have, commit or stash your changes first, then run these from the repository root, then `scripts/down.sh` and `scripts/up.sh`:

```sh
git rm -r --cached --quiet .
git reset --hard
```

New to the Portal? Press Help and tour, the flag at the foot of the left rail. A guided tour walks you through every part of the app, one step at a time, and each step ticks itself off when you really do it.

There is no sign-in yet. In the Portal, press the person at the foot of the left rail and pick a dev user. The dev users are examples for trying the app, not real people. For plain API calls, send the header `X-Dev-User` with one of them: `alice` (Operator and Approver), `bob` (Approver) or `carol` (Operator). Dev mode also makes `alice` and `bob` Admins, so both can change Settings and, while Act as is on, act as someone else. An Approver can never approve a run they started, so start runs as `alice` and approve them as `bob`.

The Planner's software search reads the real public GitHub API with no token. Workflows read GitHub through platform-api with GitHub's key on Settings, Systems.

To stop everything and delete its data:

```sh
scripts/down.sh
```

`scripts/e2e.sh` runs the end to end tests against the whole stack with a fake GitHub, first the API tests and then the same product in a real browser through the Portal. It tears everything down afterwards. See [e2e/README.md](e2e/README.md).

`scripts/dast.sh` scans the running stack with OWASP ZAP, and `scripts/load.sh` load tests it with k6. Each starts its own stack with no host ports, prints PASS or FAIL, and tears the stack down. The ZAP rules and their reasons are in `dast/`. The k6 load test is `load/team.js`. `scripts/load.sh stress` runs the stress test, `load/stress.js`, which steps the load up until the stack stops keeping up and then checks that it recovers. Both write an HTML report. The latest results are in `docs/evidence/dast/` and `docs/evidence/load-test/`.
