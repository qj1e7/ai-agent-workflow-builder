# Backup and restore drill

Issue #518. The plan is in [docs/design/infra-cleanup-and-restore-drill.md](../../design/infra-cleanup-and-restore-drill.md).

| Stage | Where | Status |
|---|---|---|
| A | Local Compose stack | Done on 16 Dec 2026, [2026-12-16-local/](2026-12-16-local/) |
| B | Azure `dev` | Not run. The steps are written in [azure-runbook.md](azure-runbook.md). A person with Azure access runs them after the team lead says yes, and first learns whether `dev` is up |

## Stage A, 16 Dec 2026

### How it ran

`drill-local.sh` ran against a separate Compose project, `wab-drill`, built from `main` at `9f5957db` and loaded with the `old_engine` seed (`deploy/compose.seed.yaml`). It never touches the working `wab` project and refuses to run against it.

```sh
export PORTAL_HOST_PORT=18080 PLATFORM_API_HOST_PORT=18001 N8N_HOST_PORT=15678 WAB_IMAGE_TAG=drill
docker compose -p wab-drill -f deploy/compose.yaml -f deploy/compose.seed.yaml up --build --wait
DRILL_PROJECT=wab-drill docs/evidence/restore-drill/drill-local.sh docs/evidence/restore-drill/2026-12-16-local
```

The script:

1. counts the rows in every table of the `platform` and `n8n` databases, the Cosmos DB items and n8n's credentials,
2. backs up both databases with `pg_dump -Fc`,
3. stops the apps and drops both databases,
4. recreates them and restores with `pg_restore`,
5. counts every table again, before any app starts and writes,
6. starts the apps with the same `N8N_ENCRYPTION_KEY`,
7. has n8n decrypt every credential it holds, and keeps only the count,
8. deletes the Cosmos DB emulator and times how long the copier takes to fill a new one from PostgreSQL.

The dump files are deleted at the end. The n8n one holds credentials, so they never go into git.

### Results

| Check | Result |
|---|---|
| Backup, both databases | 2 s (204 KB `platform`, 512 KB `n8n`) |
| Drop and restore, both databases | 5 s |
| Row counts after the restore | All 232 tables match |
| Apps healthy on the restored data | 30 s |
| n8n credentials decrypted with the same key | 1 of 1 |
| Cosmos DB refill from PostgreSQL | 33 of 33 events, 1 s after a new emulator was up (11 s) |

The files: [summary.txt](2026-12-16-local/summary.txt), [drill.log](2026-12-16-local/drill.log), [rows-before.txt](2026-12-16-local/rows-before.txt), [rows-after.txt](2026-12-16-local/rows-after.txt) and an empty [rows.diff](2026-12-16-local/rows.diff).

### What we learned

- **The method works.** A `pg_dump` of both databases brings everything back, and n8n reads its credentials again, as long as `N8N_ENCRYPTION_KEY` is the same. Losing that key would lose every credential, so the Azure drill must also read it back from Key Vault.
- **Cosmos DB needs no backup of its own to come back.** An empty container gets a new generation marker, and the copier sends every event again from PostgreSQL (ADR 0031).
- **A daily test key can be in a backup.** platform-api plants a `wab-test-*` key in n8n once a day and deletes it within minutes, to test its own sweep. A backup taken in that window holds it, and the sweep deletes it again after the restore. That is expected. The script counts only the keys that stay.
- **First run mistakes, fixed before the run above.** Git Bash turned the container's `/tmp` into a Windows path, so the first try stopped before it dropped anything. The second try compared only 2 tables, because `docker compose exec` read the loop's table list from stdin. Both are fixed in the script.

### What Stage A does not show

- The data set is small: 33 events and the seed's workflows. The times say nothing about a full database.
- It uses `pg_dump`, not Azure's automatic backups. Stage B tests those, with a point-in-time restore to a new server.
- The recovery point here is the moment of the dump. On Azure it is the restore time we pick, within the 7 days kept.
