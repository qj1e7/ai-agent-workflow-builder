# Azure restore drill: runbook for a person

Issue #518, Stage B of [the plan](../../design/infra-cleanup-and-restore-drill.md). Stage A, on the local stack, is done ([README.md](README.md)). This file is the Azure half.

**Nobody has run this yet.** An agent wrote it without touching Azure. Do the steps in order, copy each command, and write what you see into the notes file in step 9. If a step does not behave as written, stop, write down what happened, and go to the clean-up in step 8.

## Before you start

Three things must be true. If one is not, stop and tell the team lead.

1. **The `dev` environment is up.** Step 1 checks it. If `rg-wab-dev` holds no PostgreSQL server, the drill needs a deploy first, which costs credit and is a separate decision.
2. **The team lead has said yes to the cost** in the table below.
3. **You have these rights on `rg-wab-dev`:** Contributor, to make and delete the drill server, and a data role on Key Vault, such as Key Vault Secrets User, to read two secrets. By default no person has the Key Vault role. If you need it, the subscription Owner gives it (`az role assignment create --assignee <you> --role "Key Vault Secrets User" --scope <vault id>`). That is a change to Azure, so note it. Contributor can't take the role away again, so agree now that the Owner removes it in step 8.

You also need `psql`, `openssl` and the Azure CLI (`az`, signed in with `az login`). The `az` commands here were checked against the help of Azure CLI 2.90.0, with no sign-in. `az version` shows yours. Update an older one first, because the firewall commands' options have changed their names.

For step 5 you need an account that can sign in to the live Portal.

## What it costs

| Step | What Azure bills | Estimate |
|---|---|---|
| 2 | A second PostgreSQL server, `B_Standard_B1ms` with 32 GB, from the moment it is created until step 8 deletes it | About USD 0.03 an hour, so under USD 1 for a day. This is a guess from the cost estimate in `infra/README.md` (USD 16 to 20 a month for the live one). The restore also copies the data, which is small |
| 1, 3 to 7 | Reading settings and secrets, and running queries | Nothing worth counting |
| 8 | Deleting what the drill made | Nothing |

Delete the drill server the same day. A forgotten server costs USD 16 to 20 a month.

## What it must never touch

- **The live PostgreSQL server `psql-wab-dev-<suffix>`.** The restore only reads from it. Never run `delete`, `update`, `restart` or `stop` on it, and never write to its databases.
- **The live Key Vault `kv-wab-dev-<suffix>`.** Only read two secrets. Never set, delete, recover or purge a secret. The vault has purge protection, so a deleted secret cannot be brought back for 7 days.
- **The live Cosmos DB account and its `run_events` container.** The drill only reads the account's backup setting.
- **Every other resource in `rg-wab-dev`,** the apps, the jobs, the registry, the state storage and the deploy identity.
- **Terraform.** Run no `terraform apply`, `plan`, `import` or `destroy`. The drill server is made by hand and deleted by hand, so Terraform's state never knows it.
- **GitHub secrets and variables, and repository settings.**

Never start n8n, platform-api or any other app on the drill server's data. A restored n8n runs the live system's own schedules: the `schedule_tick` of the 12 Nov deploy would call the live platform-api every 5 minutes, with the real key.

If a command names anything that does not end in `-drill`, read it twice before you run it.

## Step 0. Set the names

Open a terminal and set these. Replace `<suffix>` with the five characters in the live server's name (`az postgres flexible-server list` in step 1 shows it).

```sh
export RG=rg-wab-dev
export SUFFIX=<suffix>
export LIVE=psql-wab-dev-$SUFFIX
export DRILL=psql-wab-dev-drill
export VAULT=kv-wab-dev-$SUFFIX
export OUT=docs/evidence/restore-drill/2026-12-azure
mkdir -p "$OUT"
```

## Step 1. Read what exists

These only read.

```sh
az group show --name "$RG" --query "{name:name, location:location}" -o table
az postgres flexible-server list --resource-group "$RG" --query "[].{name:name, state:state, version:version}" -o table
az postgres flexible-server show --resource-group "$RG" --name "$LIVE" \
  --query "{state:state, retentionDays:backup.backupRetentionDays, geoBackup:backup.geoRedundantBackup, earliestRestore:backup.earliestRestoreDate}" -o json | tee "$OUT/live-server.json"
az cosmosdb list --resource-group "$RG" --query "[].name" -o tsv
```

What you should see: `$LIVE` with state `Ready`, version `17`, retention `7` and geo backup `Disabled`. Write down `earliestRestore`: the restore time in step 2 must be after it. If no server is listed, stop.

Then read the Cosmos DB account's backup setting. Put its name from the last command in `COSMOS`.

```sh
export COSMOS=<cosmos account name>
az cosmosdb show --resource-group "$RG" --name "$COSMOS" --query backupPolicy -o json | tee "$OUT/cosmos-backup-policy.json"
```

Expected: type `Periodic`, every `240` minutes, retention `8` hours. If the live account shows another value, write it down. Do not change it.

## Step 2. Restore PostgreSQL to a new server

This creates `$DRILL`. Azure always restores to a new server, so the live one is not changed. Pick a time about one hour back, in UTC, and after `earliestRestore`.

```sh
export RESTORE_TIME=$(date -u -v-1H +%Y-%m-%dT%H:%M:%SZ)   # macOS. On Linux: date -u -d '1 hour ago' +%Y-%m-%dT%H:%M:%SZ
echo "$RESTORE_TIME" | tee "$OUT/restore-time.txt"
START=$(date -u +%s)
az postgres flexible-server restore --resource-group "$RG" --name "$DRILL" \
  --source-server "$LIVE" --restore-time "$RESTORE_TIME"
END=$(date -u +%s)
echo "restore took $((END - START)) seconds" | tee "$OUT/restore-duration.txt"
```

The command returns when the server is ready, so the difference is the recovery time. Write it in the notes. If Azure refuses the time, pick a later one inside the 7 days.

## Step 3. Reach the drill server

The drill server may not copy the live one's firewall rules. Check, and let in only your own address, on the drill server alone.

```sh
az postgres flexible-server firewall-rule list --resource-group "$RG" --server-name "$DRILL" -o table
MYIP=$(curl -s https://api.ipify.org)
az postgres flexible-server firewall-rule create --resource-group "$RG" --server-name "$DRILL" \
  --name drill-me --start-ip-address "$MYIP" --end-ip-address "$MYIP"
```

The restored server keeps the live server's admin login, `wabadmin`, and its password. Read the password from Key Vault. It is the first of the two secrets you read.

```sh
export PGPASSWORD=$(az keyvault secret show --vault-name "$VAULT" --name pg-admin-password --query value -o tsv)
export DRILL_HOST=$DRILL.postgres.database.azure.com
psql "host=$DRILL_HOST port=5432 dbname=postgres user=wabadmin sslmode=require" -c '\l'
```

Expected: the list shows `platform` and `n8n`. Never paste the password into the notes.

## Step 4. Count the restored data and find the recovery point

Count every row of every table, the way `drill-local.sh` does in Stage A.

```sh
drill() { psql "host=$DRILL_HOST dbname=$1 user=wabadmin sslmode=require" -v ON_ERROR_STOP=1 -At -c "$2" </dev/null; }

for db in platform n8n; do
  drill "$db" "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_class c
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
               ORDER BY 1" |
    while read -r table; do
      echo "$db $table $(drill "$db" "SELECT count(*) FROM $table")"
    done
done | tee "$OUT/rows-drill.txt"
```

Each line is a database, a table and its exact count. Do not use PostgreSQL's own estimate, `n_live_tup`, instead. A restored server starts with a recovery, and in our local test the estimate read 0 after one, for a table with 15 rows. A line with no count means `wabadmin` may not read that table, so write it down.

Then find the newest event:

```sh
drill platform "SELECT count(*), max(ts) FROM monitoring.run_events" | tee "$OUT/run-events-drill.txt"
```

The recovery point is how far the newest event is behind `RESTORE_TIME`, if something was running just before it. On a quiet day the newest event can be hours old with nothing lost, and step 5 tells the two apart. Write both times in the notes.

The count is also the number of events the copier would send again to refill an empty Cosmos DB container.

## Step 5. Compare one finished run with the Portal

This needs nothing from the live server. The Portal already shows what the live system holds, so compare one run there with the same run on the drill server.

Find the newest finished run that was restored:

```sh
drill platform "SELECT run_id FROM monitoring.run_events
                WHERE kind IN ('run_succeeded', 'run_rejected', 'run_failed')
                ORDER BY ts DESC LIMIT 1" | tee "$OUT/run-compared.txt"
export RUN_ID=$(cat "$OUT/run-compared.txt")
drill platform "SELECT seq, to_char(ts AT TIME ZONE 'Asia/Singapore', 'DD Mon HH24:MI'), kind, summary
                FROM monitoring.run_events WHERE run_id = '$RUN_ID' ORDER BY seq"
```

The second command only prints. Do not save its output, because a summary can name a person and the repository is public.

Sign in to the Portal and open `https://<portal address>/runs/<RUN_ID>`. The last deploy's run summary on GitHub has the address. The page lists the run's steps, under **Run history** in versions newer than the 12 Nov deploy. Check three things:

1. Each step on the page is in the list, at the same time. The Portal shows the team's time zone, Asia/Singapore unless `TEAM_TIME_ZONE` says otherwise.
2. The run ended the same way, and any ticket it made has the same number.
3. The runs of your workflows in the Portal show none that finished after this one and before `RESTORE_TIME`. If one did, the restore lost it, so write down when it finished.

The page leaves out some events, such as an agent joining, so it shows fewer steps than the list. That is expected. A run that someone retried after `RESTORE_TIME` has more steps in the Portal.

Write "run compared, same" in the notes, or what differed.

## Step 6. Check that the n8n key opens the restored credentials

This shows that the backup and the key belong together. It is the second secret you read.

```sh
export N8N_KEY=$(az keyvault secret show --vault-name "$VAULT" --name n8n-encryption-key --query value -o tsv)
psql "host=$DRILL_HOST dbname=n8n user=wabadmin sslmode=require" -At -c \
  "SELECT id FROM credentials_entity WHERE id NOT LIKE 'wab-test-%' LIMIT 1" | tee "$OUT/credential-id.txt"
CRED_ID=$(cat "$OUT/credential-id.txt")
psql "host=$DRILL_HOST dbname=n8n user=wabadmin sslmode=require" -At -c \
  "SELECT data FROM credentials_entity WHERE id = '$CRED_ID'" \
  | openssl enc -d -aes-256-cbc -md md5 -base64 -A -pass env:N8N_KEY 2>/dev/null | head -c 1
echo
```

n8n encrypts each credential with the key in the OpenSSL way, so `openssl` can read it. Expected output: `{`, the first character of the credential's JSON. Print only that one character. Never print the whole value, it is a real secret. This works on n8n 2.42.6, the version we run: it was tried on a credential that a local n8n 2.42.6 had saved, with the right key and with a wrong one. If you see nothing or odd characters, the key and the backup do not belong together. Write that down and go to step 8. Do not start an n8n on the drill server to look further.

Then clear the variables:

```sh
unset N8N_KEY PGPASSWORD
```

## Step 7. Cosmos DB

Do not touch the live account or its container.

- **What the drill shows.** The backup setting from step 1, and how many events a refill would send (the count from step 4). The refill itself needs no Azure step: an empty container gets a new marker and the copier sends every run's events again from PostgreSQL (ADR 0031).
- **How long the refill takes.** Stage A timed it on the emulator: 33 of 33 events 1 second after the emulator was up. That is too small to say much. Write the event count from step 4 beside it, so the team can see how far the number would stretch.
- **If the team later chooses continuous backup,** this step changes: add a point-in-time restore of the account to a new account, with `az cosmosdb restore`, compare item counts, and delete the new account. Do not do it unless the team lead decides on continuous backup.

## Step 8. Clean up

Do this the same day, even if an earlier step failed.

```sh
az postgres flexible-server delete --resource-group "$RG" --name "$DRILL" --yes
az postgres flexible-server list --resource-group "$RG" --query "[].name" -o tsv
az postgres flexible-server firewall-rule list --resource-group "$RG" --server-name "$LIVE" -o table
```

The first command deletes the drill server and its firewall rules. The second must list only `$LIVE`. The third must show only `allow-azure-services`, because the drill never changes the live server's firewall.

If the Owner gave you a Key Vault role for the drill, **ask the Owner to remove it**. Contributor can't. The Owner runs:

```sh
az role assignment delete --assignee <you> --role "Key Vault Secrets User" --scope <vault id>
```

Nothing else was created. The drill needs no Terraform clean-up, because Terraform never knew the drill server.

## Step 9. Save the notes

Save these in `docs/evidence/restore-drill/2026-12-azure/` and add a `README.md` there that sums up each store:

- the backup type and retention (`live-server.json`, `cosmos-backup-policy.json`),
- the commands you ran, the restore time and how long the restore took,
- the row counts, the newest event, the recovery point, and how the compared run matched the Portal,
- the n8n key check, as one line: the first character was `{`, or what went wrong,
- anything that surprised you, and the cost you saw on Azure's cost page the next day.

Take screenshots of the Azure portal where a command's result is easier to show, and cover any email address, tenant ID or subscription ID first, as in [the first deploy](../deploy/first-deploy.md). The repository is public. Never save a password, a key or a credential's value.

Then update the status table in [README.md](README.md) and tell the team lead the three numbers the rubric asks for: the recovery time, the recovery point, and what was lost, if anything.
