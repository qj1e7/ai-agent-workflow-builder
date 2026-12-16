#!/usr/bin/env bash
# Stage A of the restore drill (issue #518): back up and restore the local stack's PostgreSQL,
# and refill the Cosmos DB emulator from PostgreSQL. Run it from the repository root against a
# stack you can lose, never your working one:
#
#   DRILL_PROJECT=wab-drill docs/evidence/restore-drill/drill-local.sh <out dir>
#
# It drops and restores the `platform` and `n8n` databases of that project, and deletes and
# recreates its `cosmos` container. Results go to <out dir>.
set -euo pipefail
# Git Bash on Windows would turn the container paths below, such as /tmp, into Windows paths.
export MSYS_NO_PATHCONV=1

project=${DRILL_PROJECT:?set DRILL_PROJECT to the compose project to drill, such as wab-drill}
if [ "$project" = "wab" ]; then
  echo "Refusing to drill the working stack (project wab)." >&2
  exit 1
fi
out=${1:?give an output directory}
mkdir -p "$out"

dc() { docker compose -p "$project" -f deploy/compose.yaml "$@"; }
# </dev/null: exec would otherwise read the caller's stdin, such as the table list below.
sql() { dc exec -T postgres psql -v ON_ERROR_STOP=1 -U postgres -d "$1" -Atc "$2" </dev/null; }
now() { date +%s; }
log() { echo "$(date -u +%H:%M:%SZ) $*" | tee -a "$out/drill.log"; }

# One line per table: database, schema.table, row count.
count_rows() {
  local db=$1
  sql "$db" "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_class c
             JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
             ORDER BY 1" |
    while read -r table; do
      echo "$db $table $(sql "$db" "SELECT count(*) FROM $table")"
    done
}

cosmos_items() {
  dc exec -T cosmos cosmoshell.sh </dev/null -c \
    "query \"SELECT VALUE COUNT(1) FROM c WHERE IS_DEFINED(c.seq)\" --database=activity --container=run_events" |
    tr -dc '0-9\n' | grep -m1 -E '^[0-9]+$' || echo 0
}

# 1. What there is before.
log "counting rows before"
{ count_rows platform; count_rows n8n; } >"$out/rows-before.txt"
events_before=$(sql platform "SELECT count(*) FROM monitoring.run_events")
newest_before=$(sql platform "SELECT coalesce(max(ts)::text, 'none') FROM monitoring.run_events")
items_before=$(cosmos_items)
# platform-api plants a wab-test-* key once a day and deletes it within minutes, to test its own
# sweep (orchestration/n8n_credentials.py). Count only the keys that stay.
n8n_creds_before=$(sql n8n "SELECT count(*) FROM credentials_entity WHERE id NOT LIKE 'wab-test-%'")
log "run_events: $events_before rows, newest $newest_before. Cosmos DB items: $items_before. n8n credentials: $n8n_creds_before"

# 2. Back up both databases.
log "backing up"
t0=$(now)
for db in platform n8n; do
  dc exec -T postgres pg_dump -U postgres -Fc -d "$db" -f "/tmp/$db.dump"
  dc cp "postgres:/tmp/$db.dump" "$out/$db.dump" >/dev/null
done
backup_s=$(($(now) - t0))
log "backup took ${backup_s}s: $(du -h "$out/platform.dump" | cut -f1) platform, $(du -h "$out/n8n.dump" | cut -f1) n8n"

# 3. Lose both databases. Stop everything that holds a connection first.
log "stopping the apps and dropping both databases"
dc stop platform-api agent-runtime n8n n8n-runners portal >/dev/null 2>&1 || true
t0=$(now)
sql postgres "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('platform', 'n8n') AND pid <> pg_backend_pid()" >/dev/null
sql postgres "DROP DATABASE platform" >/dev/null
sql postgres "DROP DATABASE n8n" >/dev/null

# 4. Restore. The roles live in the cluster, so they survive, as on a restored Azure server.
log "restoring"
sql postgres "CREATE DATABASE n8n OWNER n8n" >/dev/null
sql postgres "CREATE DATABASE platform OWNER wab_owner" >/dev/null
for db in platform n8n; do
  dc exec -T postgres pg_restore -U postgres --exit-on-error -d "$db" "/tmp/$db.dump"
done
restore_s=$(($(now) - t0))
log "drop and restore took ${restore_s}s"

# 5. Compare, before any app starts and writes.
{ count_rows platform; count_rows n8n; } >"$out/rows-after.txt"
if diff -u "$out/rows-before.txt" "$out/rows-after.txt" >"$out/rows.diff"; then
  log "row counts match in every table ($(wc -l <"$out/rows-after.txt") tables)"
  rows_ok=yes
else
  log "row counts differ, see rows.diff"
  rows_ok=no
fi

# 6. Start the apps on the restored data, with the same N8N_ENCRYPTION_KEY.
log "starting the apps"
t0=$(now)
dc up -d --wait >/dev/null 2>&1
start_s=$(($(now) - t0))
log "apps healthy after ${start_s}s"

# 7. n8n reads its credentials with the key it had. Only the count leaves the container.
decrypted=$(dc exec -T n8n sh -c \
  'n8n export:credentials --all --decrypted --output=/tmp/creds.json >/dev/null 2>&1 &&
   node -e "console.log(require(\"/tmp/creds.json\").filter(c => !c.id.startsWith(\"wab-test-\") && typeof c.data === \"object\").length)"; rm -f /tmp/creds.json' || echo failed)
log "n8n decrypted $decrypted of $n8n_creds_before credentials"

# 8. Lose the Cosmos DB copy, and time the refill from PostgreSQL.
log "recreating the Cosmos DB emulator"
dc rm -sf cosmos >/dev/null 2>&1
t0=$(now)
dc up -d --wait cosmos >/dev/null 2>&1
emulator_s=$(($(now) - t0))
items_after=0
deadline=$(($(now) + 600))
while [ "$(now)" -lt "$deadline" ]; do
  items_after=$(cosmos_items)
  [ "$items_after" -ge "$items_before" ] && break
  sleep 5
done
refill_s=$(($(now) - t0 - emulator_s))
log "emulator up after ${emulator_s}s, then $items_after of $items_before items after ${refill_s}s more"

cat >"$out/summary.txt" <<EOF
project            $project
date               $(date -u +%Y-%m-%dT%H:%MZ)
backup_seconds     $backup_s
restore_seconds    $restore_s
apps_start_seconds $start_s
rows_match         $rows_ok
run_events_rows    $events_before
newest_event       $newest_before
n8n_credentials    $n8n_creds_before
n8n_decrypted      $decrypted
cosmos_before      $items_before
cosmos_after       $items_after
cosmos_emulator_s  $emulator_s
cosmos_refill_s    $refill_s
EOF
rm -f "$out/platform.dump" "$out/n8n.dump"
log "done"
