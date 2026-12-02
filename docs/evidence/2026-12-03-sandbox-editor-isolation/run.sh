#!/usr/bin/env bash
# Probes what a person signed in to the sandbox n8n's editor can read or call (ADR 0058,
# decision 3), on a throwaway sandbox stack of its own, and writes what it saw to output/.
#
# It starts deploy/compose.simulation.yaml under a project name made up here
# (wab-sim-s3check-<random>), with compose.probe.yaml over it, from the images already on the
# machine: it builds and pulls nothing. Every key is made up here, as scripts/simulation.sh makes
# them. It touches no other stack, and removes every container, network and volume it started, by
# id, at the end.
#
# Then: scripts/simulation_drive.py, so the owner holds mock keys and executions as after real
# use; probe_inside.py inside the gateway, as A; scan.py on the host; and
# scripts/simulation_isolation.py on the running stack. What the probe saw, unredacted, stays in a
# temporary file outside the repo, removed at the end.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
project="wab-sim-s3check-$(openssl rand -hex 3)"
out="$here/output"
mkdir -p "$out"
raw=$(mktemp -d)
sim="$root/deploy/compose.simulation.yaml"
compose=(docker compose -p "$project" --env-file /dev/null -f "$sim" -f "$here/compose.probe.yaml")
for name in $(grep -oE '\$\{SIM_[A-Z0-9_]+' "$sim" | cut -c3- | sort -u); do
  export "$name=$(openssl rand -hex 32)"
done
export SIM_N8N_OWNER_PASSWORD="Aa1$(openssl rand -hex 20)"
export PROBE_SOURCE="$root/platform-api/src/platform_api"

cleanup() {
  {
    echo "project $project"
    ids=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
    volumes=""
    for id in $ids; do
      volumes+=" $(docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}' "$id")"
    done
    [ -n "$ids" ] && echo "removing containers:" $ids && docker rm -f $ids >/dev/null
    volumes=$(printf '%s\n' $volumes | sort -u | tr '\n' ' ')
    [ -n "${volumes// /}" ] && echo "removing volumes:" $volumes && docker volume rm $volumes >/dev/null
    networks=$(docker network ls -q --filter "label=com.docker.compose.project=$project")
    [ -n "$networks" ] && echo "removing networks:" $networks && docker network rm $networks >/dev/null
    echo "left behind (each list should be empty):"
    echo "containers: [$(docker ps -aq --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
    echo "networks:   [$(docker network ls -q --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
    echo "volumes:    [$(docker volume ls -q --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
  } 2>&1 | tee "$out/cleanup.txt"
  rm -rf "$raw"
}
trap cleanup EXIT

{
  for image in wab/n8n:sim wab/platform-api:sim n8nio/runners:2.42.6 wab/mock-github:sim wab/mock-slack:sim; do
    docker image inspect -f "$image {{.Id}} built {{.Created}}" "$image"
  done
  docker run --rm --entrypoint n8n wab/n8n:sim --version 2>/dev/null | tail -n 1 | sed 's/^/n8n /'
  echo "platform_api from this checkout at $(git -C "$root" rev-parse --short HEAD)"
} | tee "$out/images.txt"

"${compose[@]}" up --detach --wait --wait-timeout 300 --no-build --pull never \
  postgres n8n n8n-runners gateway mock-github mock-slack
"${compose[@]}" up --detach --no-build --pull never bootstrap
bootstrap=$("${compose[@]}" ps --all --quiet bootstrap)
docker wait "$bootstrap" >/dev/null
docker logs "$bootstrap" 2>&1 | tail -n 2 | tee "$out/bootstrap.txt"
gateway=$("${compose[@]}" ps --quiet gateway)

echo "== the drive"
docker exec -i "$gateway" python -I - <"$root/scripts/simulation_drive.py" >"$out/drive.txt" 2>&1 \
  && echo "drive passed" || echo "drive failed, see output/drive.txt"
tail -n 3 "$out/drive.txt"

echo "== the probe, as member A"
status=0
docker exec -i "$gateway" python -I - <"$here/probe_inside.py" >"$raw/raw.json" 2>"$out/probe-stderr.txt" || status=$?
echo "probe exited $status"
python3 -I "$here/scan.py" "$project" "$raw/raw.json" "$out" | tee "$out/scan.txt" || status=1

echo "== the isolation check on the running stack"
python3 -I -B "$root/scripts/simulation_isolation.py" --project "$project" >"$out/isolation.txt" 2>&1 \
  || status=1
tail -n 2 "$out/isolation.txt"
exit "$status"
