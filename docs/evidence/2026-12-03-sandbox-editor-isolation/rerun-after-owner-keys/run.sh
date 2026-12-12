#!/usr/bin/env bash
# Re-runs the sandbox isolation probe after the gateway's draft routes became owner-keyed, on one
# throwaway sandbox stack of its own with the published editor, and writes what it saw to output/.
#
# It starts deploy/compose.simulation.yaml and deploy/compose.simulation-editor.yaml under a
# project name made up here (wab-sim-probe2-<random>), with ../compose.probe.yaml and
# ../compose.probe-editor.yaml over them, so the gateway, bootstrap and editor run this checkout's
# platform_api package, from the images already on the machine: it builds and pulls nothing. Every
# key is made up here, as scripts/simulation.sh makes them, and the editor's host port is picked
# free. It touches no other stack, and removes every container, network and volume it started, by
# id, at the end.
#
# Then: scripts/simulation_drive.py, so the owner holds mock keys and executions as after real
# use; probe_inside.py inside the gateway; outside.py on the host, at the editor's port; scan.py;
# and scripts/simulation_isolation.py on the running stack. What the probes saw, unredacted, stays
# in a temporary folder outside the repo, removed at the end.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
first=$(cd "$here/.." && pwd)
root=$(cd "$here/../../../.." && pwd)
project="wab-sim-probe2-$(openssl rand -hex 3)"
out="$here/output"
mkdir -p "$out"
raw=$(mktemp -d)
sim="$root/deploy/compose.simulation.yaml"
compose=(docker compose -p "$project" --env-file /dev/null -f "$sim"
  -f "$root/deploy/compose.simulation-editor.yaml" -f "$first/compose.probe.yaml"
  -f "$first/compose.probe-editor.yaml")
for name in $(grep -oE '\$\{SIM_[A-Z0-9_]+:\?' "$sim" | cut -c3- | tr -d ':?' | sort -u); do
  export "$name=$(openssl rand -hex 32)"
done
export SIM_N8N_OWNER_PASSWORD="Aa1$(openssl rand -hex 20)"
export PROBE_SOURCE="$root/platform-api/src/platform_api"
SIM_EDITOR_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export SIM_EDITOR_PORT

cleanup() {
  {
    echo "project $project"
    ids=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
    volumes=""
    for id in $ids; do
      volumes+=" $(docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}' "$id")"
    done
    volumes=$(printf '%s\n' $volumes | sort -u | tr '\n' ' ')
    [ -n "$ids" ] && echo "removing containers:" $ids && docker rm -f $ids >/dev/null
    [ -n "${volumes// /}" ] && echo "removing volumes:" $volumes && docker volume rm $volumes >/dev/null
    networks=$(docker network ls -q --filter "label=com.docker.compose.project=$project")
    [ -n "$networks" ] && echo "removing networks:" $networks && docker network rm $networks >/dev/null
    echo "left behind, by label and by name (each list should be empty):"
    echo "docker ps -a:      [$( (docker ps -aq --filter "label=com.docker.compose.project=$project"; docker ps -aq --filter "name=$project") | sort -u | tr '\n' ' ')]"
    echo "docker network ls: [$( (docker network ls -q --filter "label=com.docker.compose.project=$project"; docker network ls -q --filter "name=$project") | sort -u | tr '\n' ' ')]"
    echo "docker volume ls:  [$( (docker volume ls -q --filter "label=com.docker.compose.project=$project"; docker volume ls -q --filter "name=$project") | sort -u | tr '\n' ' ')]"
  } 2>&1 | tee "$out/cleanup.txt"
  rm -rf "$raw"
}
trap cleanup EXIT

{
  for image in wab/n8n:sim wab/platform-api:sim n8nio/runners:2.42.6 wab/mock-github:sim wab/mock-slack:sim; do
    docker image inspect -f "$image {{.Id}} built {{.Created}}" "$image"
  done
  docker run --rm --name "$project-version" --network none --entrypoint n8n wab/n8n:sim --version 2>/dev/null | tail -n 1 | sed 's/^/n8n /'
  echo "platform_api from this checkout at $(git -C "$root" rev-parse --short HEAD)"
} | tee "$out/images.txt"

"${compose[@]}" up --detach --wait --wait-timeout 300 --no-build --pull never \
  postgres n8n n8n-runners gateway mock-github mock-slack editor >"$out/up.txt" 2>&1 \
  || { tail -n 20 "$out/up.txt"; exit 1; }
sed -i '' "s/$SIM_EDITOR_PORT/<port>/g" "$out/up.txt"
"${compose[@]}" up --detach --no-build --pull never bootstrap >/dev/null 2>&1
bootstrap=$("${compose[@]}" ps --all --quiet bootstrap)
docker wait "$bootstrap" >/dev/null
docker logs "$bootstrap" 2>&1 | tail -n 2 | tee "$out/bootstrap.txt"
gateway=$("${compose[@]}" ps --quiet gateway)

echo "== the drive"
docker exec -i "$gateway" python -I - <"$root/scripts/simulation_drive.py" >"$out/drive.txt" 2>&1 \
  && echo "drive passed" || echo "drive failed, see output/drive.txt"
tail -n 3 "$out/drive.txt"

echo "== the probe inside, as member A"
status=0
docker exec -i "$gateway" python -I - <"$here/probe_inside.py" >"$raw/inside.json" 2>"$out/probe-stderr.txt" || status=$?
echo "probe exited $status"
# n8n's own words on activating A's webhook, kept outside the repo, for when it isn't live.
docker logs "$("${compose[@]}" ps --quiet n8n)" 2>&1 | grep -iE 'webhook|activat' | tail -n 40 \
  >"${PROBE_DEBUG:-$raw}/n8n-webhook.log" || true
hook=$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["facts"].get("webhook path", "none"))' "$raw/inside.json")

echo "== the forwarder, from the host at sandbox.localhost:<port>"
python3 -I "$here/outside.py" "$SIM_EDITOR_PORT" "$hook" >"$raw/outside.json" 2>"$out/outside-stderr.txt" || status=1

python3 -I "$here/scan.py" "$project" "$raw/inside.json" "$raw/outside.json" "$out" | tee "$out/scan.txt" || status=1

echo "== the isolation check on the running stack, editor included"
python3 -I -B "$root/scripts/simulation_isolation.py" --project "$project" 2>&1 \
  | sed "s/$SIM_EDITOR_PORT/<port>/g" >"$out/isolation.txt" || status=1
tail -n 2 "$out/isolation.txt"
exit "$status"
