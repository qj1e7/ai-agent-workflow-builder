# What the deploys confirmed, and what is still open

Issue #518, item 2. `infra/README.md` lists what each deploy "must confirm". This page says, for each, what the repo's evidence shows as of 17 Dec 2026. It uses only the records in this folder. It did not ask Azure anything. The first deploy was on 31 Oct 2026 and the last one on record was on 12 Nov 2026, so a check that needed a later deploy is open.

## Confirmed

| What | Seen | Where |
|---|---|---|
| PostgreSQL 17 can be created in the first deploy's region, East Asia | 31 Oct 2026, run 41185568874 passed every step | [first-deploy.md](first-deploy.md) |
| The Azure admin role is not a superuser, and `db-init`'s grant lets it hand the databases over | 31 Oct 2026. The handover worked. Run 41183017526 failed first on a missing firewall rule, and run 41184007065 on n8n's schema permission, which `db-init` now grants | [first-deploy.md](first-deploy.md) |
| A free-tier Cosmos DB account may need another region | 31 Oct 2026. East Asia refused it, and `COSMOS_LOCATION=koreacentral` worked | [first-deploy.md](first-deploy.md) |
| Azure makes an express Container Apps environment unless told otherwise | 31 Oct 2026. Fixed with the azapi PATCH | [infra/README.md](../../../infra/README.md#what-to-watch-on-the-first-deploy) |
| The plan guard saw no destroy or replace in any of the seven runs | 31 Oct 2026 | [first-deploy.md](first-deploy.md) |
| The live view reconnects after platform-api restarts and shows every event once | 31 Oct 2026, lane 8 | `p14-restart.png` |

## Still open

Each of these has no record in this repo of being tried on Azure. They stay on the list in `infra/README.md`.

| What | Why it is open |
|---|---|
| n8n's editor: open with no list, the gate on a new environment, a listed and an unlisted address, the platform's own calls with a list | No record of a deploy with `N8N_EDITOR_EXTERNAL` on |
| n8n's task runner: no identity inside it, it reaches the broker, who else reaches the broker | No record of a check on Azure. Spike P9 ran locally |
| Langfuse's first apply | Never applied. It is off |
| The simulation n8n's first apply | Never applied. It is off |
| Southeast Asia offers PostgreSQL 17 | Never tried. The subscription's policy refuses that region |
| `az acr import` keeps each image's digest | No record either way |
| The live view keeps up after Container Apps ends a request at 240 seconds | Lane 8 tested a restart, not a 4 minute stream |
| The RBAC waits (90 seconds) are long enough | No failure recorded in the seven runs, but no measurement either |
| Whether `dev` is up now | Not in the repo. A person who can sign in to Azure answers it |
