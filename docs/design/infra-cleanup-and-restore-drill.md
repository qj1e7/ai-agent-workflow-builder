# Terraform cleanup and the restore drill: plan for review

Issue #518, first deliverable. Written on 16 Dec 2026 from `main` at `9f5957db`.

**Status, 17 Dec 2026.** Part 1 is done in code, with nothing applied to Azure. Part 2's Stage A is done, and Stage B is written as [a runbook](../evidence/restore-drill/azure-runbook.md) that a person has not run yet. The four questions at the end were decided or left open as the section at the end of this file says.

This note lists what the Terraform cleanup would change and how we would run a backup and restore drill for PostgreSQL and Cosmos DB. Nothing here has been applied. Nothing in it changes cloud resources until a person says yes (AGENTS.md, What always needs a human).

## Where things stand

- **Offline checks pass.** The `infra` workflow ran green on `main` on 16 Dec 2026 (run 49747653940): fmt, validate under Terraform and OpenTofu, `terraform test`, tflint, Checkov and actionlint.
- **The saved IaC evidence is old.** `docs/evidence/iac/` was last refreshed on 8 Nov 2026. DAST evidence is from 15 Dec, load test from 1 Dec.
- **The last deploy was 12 Nov 2026.** Whether the `dev` environment is still up, or was destroyed to save credit, is not in the repo. The drill needs to know (question 1 below).
- **Backups today.** PostgreSQL keeps 7 days of Azure's automatic backups, locally redundant (`modules/postgres/main.tf`). Cosmos DB has no `backup` block, so it has Azure's default: periodic, every 4 hours, 2 copies kept. A periodic backup can only be restored through an Azure support ticket.

## Part 1. The Terraform cleanup

Each item says what changes in Azure when it is applied. Only item 3 destroys anything.

| # | Change | Files | What a plan shows |
|---|---|---|---|
| 1 | **Fix the README's stale and conflicting lines.** It says "Nothing here has been applied yet", but the first deploy was 31 Oct. The gate section says the repository is private, and step 7 says it is public. It is public today. It asks the first deploy to check PostgreSQL 17 in the region, which that deploy settled. | `infra/README.md` | No change |
| 2 | **Record what the first deploys confirmed.** Turn each "What the deploy must confirm" list into what was seen, with the date, or mark it still open. | `infra/README.md`, `docs/evidence/deploy/` | No change |
| 3 | **Remove the unread GitHub token.** agent-runtime has not read `GITHUB_TOKEN` since DG13. Remove the `github_token` variable, its Key Vault secret, its app setting and the deploy's `TF_VAR_github_token` line. The README already lists this as "left for later". | `envs/dev/main.tf`, `envs/dev/variables.tf`, `.github/workflows/deploy.yml`, `infra/README.md` | Destroys the `github-token` secret, only where `GH_RELEASE_TOKEN` is set. agent-runtime updates in place. The plan guard stops, so the deploy needs `allow_destroy`. Key Vault keeps the deleted secret 7 days |
| 4 | **Write Cosmos DB's backup policy in the code,** so it shows in review and in Checkov. Which policy is question 3 below. | `modules/cosmos/main.tf`, `modules/cosmos/variables.tf` | Periodic, as today: no change. Continuous: an in-place update. Azure allows periodic to continuous on a live account but not back, so going back replaces the account |
| 5 | **Wire the Langfuse and simulation switches into the deploy,** with their defaults off. The README says "a follow-up adds these lines". | `.github/workflows/deploy.yml` | No change while the variables stay unset |
| 6 | **Decide on two settings that were never wired:** `TEAMS_REQUESTS_WEBHOOK_URL` and `NVD_API_KEY`. Either wire each as an optional secret or drop its row from the README table. | `envs/dev/*.tf` or `infra/README.md` | No change while unset |
| 7 | **Refresh the IaC evidence.** Run `infra/scripts/check.sh docs/evidence/iac/2026-12` and save each tool's output. | `docs/evidence/iac/` | No change |

What the cleanup leaves alone:

- No module is renamed or moved, so no `moved` blocks and no state surgery.
- The accepted Checkov and tflint skips stay as they are. Most wait for a virtual network, which comes with DevNet (ADR 0005).
- Narrowing the deploy identity's Contributor role stays with the Langfuse work.

How each item is checked: `infra/scripts/check.sh` passes locally and in the `infra` workflow, and `terraform test` still passes for Langfuse on and off and for the simulation on and off. For item 3, a test asserts that agent-runtime gets no `GITHUB_TOKEN`.

## Part 2. The restore drill

### What it must show

1. We can bring back PostgreSQL to a point in time, and the app's data is whole.
2. We can bring back the activity log in Cosmos DB.
3. How long each takes (recovery time) and how much data we would lose (recovery point). These are the numbers the rubric asks for.

### Two things that shape the plan

- **n8n's data needs its key.** The `n8n` database holds every n8n credential, encrypted with `N8N_ENCRYPTION_KEY` in Key Vault. A restored database is useless without that exact key. Key Vault has purge protection and 7 days of soft delete, so the drill must also show the key can be read back.
- **Cosmos DB is a copy.** PostgreSQL keeps every event, and the copier fills an empty Cosmos DB container by itself (ADR 0031). When the container has no generation marker, `CosmosLog.ensure()` writes a new one, and the copier sends every run's events again. So restoring Cosmos DB means refilling it from PostgreSQL, not restoring a Cosmos DB backup.

### Stage A. Local drill (no cloud, can start now)

Run on the Compose stack (`deploy/README.md`), with the Cosmos DB emulator.

1. Load a known data set: run the release check a few times so there are workflows, runs, approvals and events.
2. Count rows in the main tables of the `platform` and `n8n` databases, and items in `run_events`. Save the counts.
3. Back up with `pg_dump` for each database, then drop and recreate both databases, and restore with `pg_restore`. Time each step.
4. Start the stack again with the same `N8N_ENCRYPTION_KEY`. Check the counts match, a test run completes, and n8n can still decrypt its credentials.
5. Delete the `run_events` container in the emulator. Restart platform-api, and time how long the copier takes to fill it back to the saved count.
6. Save the counts, timings and logs in `docs/evidence/restore-drill/2026-12-local/`.

This proves the method and the scripts. It does not prove Azure's backups.

### Stage B. Azure drill (needs a person and Azure access)

Every step here changes cloud resources, so a person with Azure access runs it after the team lead says yes.

1. **PostgreSQL point-in-time restore to a new server.** Azure Flexible Server always restores to a new server, so the live one is never touched. Restore `psql-wab-dev-<suffix>` to `psql-wab-dev-drill` at a time about 1 hour back: `az postgres flexible-server restore --source-server ... --restore-time ...`. Time it from the request until the server is ready.
2. **Check the restored copy.** Connect with the admin password from Key Vault. Compare table row counts with the live server, as of the restore time. Check the newest row's time against the restore time to get the recovery point.
3. **Check the n8n key.** Read `n8n-encryption-key` from Key Vault and decrypt one n8n credential row from the restored `n8n` database with it. This shows the backup and the key belong together.
4. **Cosmos DB.** Do not touch the live container. Instead, point the restored copy at the emulator, or reuse Stage A's timing. If the team chooses continuous backup (question 3), also run a point-in-time restore of the account to a new account, and compare the item counts.
5. **Clean up.** Delete `psql-wab-dev-drill` and any restored Cosmos DB account the same day. A B1ms server for a few hours costs well under USD 1.
6. Save the commands, timings, counts and screenshots in `docs/evidence/restore-drill/2026-12-azure/`.

### What the evidence holds

For each store: the backup type and retention, the commands run, the time to restore, the recovery point found, the row or item counts before and after, and anything that went wrong. One `README.md` per drill sums them up.

## Questions for the team

1. **Is the Azure `dev` environment up now?** If it was destroyed, Stage B needs a deploy first, which costs credit and needs a person.
2. **Who runs Stage B?** It needs someone with rights on `rg-wab-dev`. The deploy identity has them, but no person has a data role on Key Vault by default.
3. **Cosmos DB backup: keep periodic or move to continuous?** Continuous with 7 days of point-in-time restore is self-service and its backup storage is free, but the move cannot be undone. Periodic needs a support ticket to restore. Since PostgreSQL can refill Cosmos DB, keeping periodic and relying on the refill is a fair choice. I suggest keeping periodic and writing that down in item 4.
4. **Item 3 needs `allow_destroy` on one deploy.** Is that fine, or should it wait for a deploy that needs the tick anyway?

## What was decided on 17 Dec 2026

- **Question 1, is `dev` up?** Open. Not in the repo. The runbook's step 1 reads it.
- **Question 2, who runs Stage B?** Open for a person to pick.
- **Question 3, Cosmos DB backup.** Keep periodic. It is written in `modules/cosmos/main.tf` with the reason: PostgreSQL refills the copy.
- **Question 4, `allow_destroy`.** Leave it off. `GH_RELEASE_TOKEN` was empty in all 24 runs of the deploy, so there should be nothing to destroy. `infra/README.md` says what to do if the plan guard stops anyway.

## Part 1, as built

| # | Status | Notes |
|---|---|---|
| 1 | Done | README no longer says nothing was applied, the repository is public, and PostgreSQL 17 is marked as settled |
| 2 | Done | [what the deploys confirmed](../evidence/deploy/what-the-deploys-confirmed.md) lists what was seen and what is open. Most of the lists stay open |
| 3 | Done | The `github_token` variable, its secret, its setting and the deploy's line are gone. A test that fails on the old code checks it. The unread line in `deploy/compose.yaml` is gone too |
| 4 | Done | Periodic, 240 minutes, 8 hours, Geo, which are the provider's defaults |
| 5 | Done | The deploy passes `LANGFUSE_ENABLED` and `ENABLE_SIMULATION`, both off by default, and the Langfuse values. The Langfuse IDs, addresses and emails are secrets, because the logs are public. mock-github's image is still not pushed, so `ENABLE_SIMULATION` must stay off |
| 6 | Done | Both settings are read by the apps today, so both are wired as optional secrets: `TEAMS_REQUESTS_WEBHOOK_URL` and `NVD_API_KEY` |
| 7 | Done | [docs/evidence/iac/2026-12-17/](../evidence/iac/2026-12-17/README.md) |
