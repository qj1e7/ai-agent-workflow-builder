#!/bin/sh
# Spike P10 (DG-S1): keys on Systems on n8n 2.42.6. Boots the throwaway p10 stack, runs every lane and
# prints one line per question. Exits 0 when every question has its answer and every lane's pass rule
# holds. `./check.sh down` removes the p10 containers, network and volumes, and nothing else.
#   P10_OUT=<dir>   where the lane files go (default ../raw)
#   P10_KEEP=1      leave the stack up afterwards
#   P10_ONLY="l2 l3" run only these lanes (the stack must be up or is booted)
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"
PY=python3

if [ "${1:-}" = "down" ]; then
  $PY -c 'import sys; sys.path.insert(0, "."); import lib; lib.make_env(); print(lib.compose("down", "-v", "--remove-orphans", check=False).stderr.strip())'
  rm -f p10.env p10-secrets.json
  exit 0
fi

$PY run.py up
status=0
$PY run.py lanes ${P10_ONLY:-} || status=$?
if [ "${P10_KEEP:-}" != "1" ]; then
  "$0" down >/dev/null
fi
exit $status
