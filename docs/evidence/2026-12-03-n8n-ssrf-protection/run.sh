#!/usr/bin/env bash
# Runs the probe on a throwaway stack of its own and writes what it saw to output/. It starts only
# its own containers and network, under a project name made up here, uses the images already on
# the machine (it builds and pulls nothing), and removes everything it started, by id, at the end.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
project="wab-ssrf-check-$(openssl rand -hex 3)"
compose=(docker compose -p "$project" -f "$here/compose.yaml")
out="$here/output"
mkdir -p "$out"

cleanup() {
  {
    echo "project $project"
    ids=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
    volumes=""
    for id in $ids; do
      volumes+=" $(docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}' "$id")"
    done
    [ -n "$ids" ] && echo "removing containers:" $ids && docker rm -f $ids >/dev/null
    [ -n "${volumes// /}" ] && echo "removing volumes:" $volumes && docker volume rm $volumes >/dev/null
    networks=$(docker network ls -q --filter "label=com.docker.compose.project=$project")
    [ -n "$networks" ] && echo "removing networks:" $networks && docker network rm $networks >/dev/null
    echo "left behind (each list should be empty):"
    echo "containers: [$(docker ps -aq --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
    echo "networks:   [$(docker network ls -q --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
    echo "volumes:    [$(docker volume ls -q --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
  } 2>&1 | tee "$out/cleanup.txt"
}
trap cleanup EXIT

docker image inspect -f 'image wab/n8n:dev {{.Id}}' wab/n8n:dev | tee "$out/image.txt"
docker run --rm --entrypoint n8n wab/n8n:dev --version 2>/dev/null | tail -n 1 | sed 's/^/n8n /' | tee -a "$out/image.txt"
"${compose[@]}" up -d --pull never inside platform-api feeds proxy

for service in n8n-on n8n-on-default n8n-off n8n-on-proxy n8n-off-proxy; do
  since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  echo "== $service"
  "${compose[@]}" run --pull never --name "$project-$service" "$service" >"$out/$service.txt" 2>&1 || true
  {
    echo "--- the stand-in servers logged, during this run:"
    for server in inside platform-api feeds proxy; do
      docker logs --since "$since" "$("${compose[@]}" ps -q "$server")" 2>&1 | grep -v listening || true
    done
  } >>"$out/$service.txt"
  cat "$out/$service.txt"
  # docker logs --since counts whole seconds, so the next run's window starts after this one's.
  sleep 2
done
