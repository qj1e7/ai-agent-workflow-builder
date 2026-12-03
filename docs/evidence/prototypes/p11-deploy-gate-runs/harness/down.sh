#!/usr/bin/env bash
# Removes the spike's stacks with their volumes and networks, then the images built for them.
# Only the dgs2 tag and the dgs2 e2e image go; the sim images belong to wab-sim and stay.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"
"${linked[@]}" --profile e2e down -v --remove-orphans 2>/dev/null \
  || "${platform[@]}" --profile e2e down -v --remove-orphans
"${sim[@]}" down
for image in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep -E '^(wab/[a-z0-9-]+:dgs2|dgs2-e2e:latest)$' || true); do
  docker image rm "$image" >/dev/null && echo "removed $image"
done
