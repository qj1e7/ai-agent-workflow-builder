# What the deploys confirmed, and what is still open

Issue #518, item 2. `infra/README.md` lists what each deploy "must confirm". This page says, for each, what the repo's evidence shows as of 17 Dec 2026. It uses the records in this folder and the GitHub Actions logs of all 24 runs of `deploy.yml`, read on 17 Dec 2026. It did not ask Azure anything. The first deploy was on 31 Oct 2026 and the last one was on 12 Nov 2026, so a check that needed a later deploy is open.

## Confirmed

| What | Seen | Where |
|---|---|---|
| PostgreSQL 17 can be created in the first deploy's region, East Asia | 31 Oct 2026, run 41185568874 passed every step | [first-deploy.md](first-deploy.md) |
| The Azure admin role is not a superuser, and `db-init`'s grant lets it hand the databases over | 31 Oct 2026. The handover worked. Run 41183017526 failed first on a missing firewall rule, and run 41184007065 on n8n's schema permission, which `db-init` now grants | [first-deploy.md](first-deploy.md) |
| A free-tier Cosmos DB account may need another region | 31 Oct 2026. East Asia refused it, and `COSMOS_LOCATION=koreacentral` worked | [first-deploy.md](first-deploy.md) |
| Azure makes an express Container Apps environment unless told otherwise | 31 Oct 2026. Fixed with the azapi PATCH | [infra/README.md](../../../infra/README.md#what-to-watch-on-the-first-deploy) |
| The plan guard saw no destroy or replace in any of the first seven runs | 31 Oct 2026 | [first-deploy.md](first-deploy.md) |
| The plan guard stops a deploy that would replace something | 7 Nov 2026. It stopped two deploys before the apply, over one replaced role wait. The next one ran with `allow_destroy` ticked. The guard has counted such a wait as a change since 18 Nov (#323) | runs [42388173935](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42388173935), [42389408570](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42389408570) and [42390033264](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42390033264) |
| `az acr import` keeps an image's digest | 31 Oct 2026. `db-init` pulls PostgreSQL from our registry by the digest in `public-images.json`, and it has succeeded since run 41184007065 | run [41184007065](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/41184007065) |
| n8n's editor opens, with no address list | 1 to 12 Nov 2026. 11 deploys logged "n8n's editor open: true", applied it and then ran `bootstrap` with success, so the bootstrap reached n8n at its public address. In each, `N8N_EDITOR_ALLOWED_IPS` was empty, the last one included. **So from 1 Nov on, while `dev` is up, every address can reach n8n's sign-in page** | runs [41277334606](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/41277334606), [41287353369](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/41287353369), [41319499973](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/41319499973), [42390033264](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42390033264), [42399309619](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42399309619), [42438291258](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42438291258), [42476402258](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42476402258), [42491780504](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42491780504), [42508780826](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42508780826), [42522694867](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/42522694867), [43323016933](https://github.com/qj1e7/ai-agent-workflow-builder/actions/runs/43323016933) |
| The live view reconnects after platform-api restarts and shows every event once | 31 Oct 2026, lane 8 | `p14-restart.png` |

## Still open

Neither this repo nor the deploy logs show these on Azure. They stay on the list in `infra/README.md`.

| What | Why it is open |
|---|---|
| n8n's editor with an address list: a listed address, an unlisted one, and the platform's own calls | No deploy has had a list. A person sets one before the next deploy ([infra/README.md](../../../infra/README.md#steps), step 8) |
| n8n's editor: the gate on a new environment | The switch was first on after a bootstrap had succeeded, so the gate has only ever said yes |
| n8n's editor: the owner signs in, and a test run completes | The logs don't show either |
| n8n's task runner: no identity inside it, it reaches the broker, who else reaches the broker | Never on Azure. The task runner's own app came on 18 Nov, after the last deploy. Spike P9 ran locally |
| Langfuse's first apply | Never applied. It is off |
| The simulation n8n's first apply | Never applied. It is off |
| Southeast Asia offers PostgreSQL 17 | Never tried. The subscription's policy refuses that region |
| The live view keeps up after Container Apps ends a request at 240 seconds | Lane 8 tested a restart, not a 4 minute stream |
| The RBAC waits (90 seconds) are long enough | No failure recorded in the seven runs, but no measurement either |
| Whether `dev` is up now | Not in the repo. A person who can sign in to Azure answers it |
