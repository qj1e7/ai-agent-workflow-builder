#!/usr/bin/env bash
# k6 against the real stack, with what a busy team does. Needs Docker and nothing else. Prints PASS or FAIL.
#
#   scripts/load.sh            the load test (load/team.js): the team's rates for DURATION. Output in load/out/.
#   scripts/load.sh stress     the stress test (load/stress.js): the rates stepped up through STEPS, then back to 1x
#                              to see whether the stack recovers. Output in load/out/stress/.
#
# Each writes k6's log, its summary, an HTML report (report.html) and the CPU and memory of each container (stats.log).
set -euo pipefail

mode="${1:-load}"
case "$mode" in
  load) script=team.js; stack_default_project=wab-load; stack_out="load/out" ;;
  stress) script=stress.js; stack_default_project=wab-stress; stack_out="load/out/stress" ;;
  *) echo "usage: scripts/load.sh [load|stress]" >&2; exit 2 ;;
esac

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

# k6 2.3.0, pinned by digest.
K6_IMAGE="${K6_IMAGE:-grafana/k6:2.3.0@sha256:9c2dee7f8ed74d317e4027c06a10f169b625638189de8d4555d0b3486a5aeb34}"

# shellcheck source=scripts/lib/stack.sh
source scripts/lib/stack.sh

k6_name="${project}-k6"
sampler_pid=""
cleanup() {
  if [ -n "$sampler_pid" ]; then kill "$sampler_pid" 2>/dev/null || true; fi
  docker rm -fv "$k6_name" >/dev/null 2>&1 || true
  stack_stop
}
trap cleanup EXIT

stack_prepare
rm -f "$stack_out"/*.json "$stack_out"/*.log "$stack_out"/*.txt "$stack_out"/*.md "$stack_out"/*.html

echo "Starting the stack as compose project $project (no host ports)."
if ! stack_start; then
  exit 2
fi
seed_ids="$(stack_seed ids)"

# CPU and memory of this project's containers every 5 seconds, to show which service is busiest.
(
  while true; do
    date -u +%H:%M:%S
    docker stats --no-stream --format '{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}' $("${compose[@]}" ps -q) || true
    sleep 5
  done
) >"$stack_out/stats.log" 2>&1 &
sampler_pid=$!
disown "$sampler_pid"

# Load: RATE_SCALE multiplies every request rate, DURATION sets the length.
# Stress: STEPS, STEP_SECONDS, RAMP_SECONDS, COOLDOWN_SECONDS, RECOVERY_SECONDS and MAX_VUS (see load/stress.js).
# Both: SEED_RUNS sets the history size before the measured part.
k6_env=(--env SEED_IDS="$seed_ids" --env PORTAL_URL=http://portal:8080 --env SEED_RUNS="${SEED_RUNS:-30}"
  --env K6_WEB_DASHBOARD=true --env K6_WEB_DASHBOARD_EXPORT=/out/report.html)
for name in RATE_SCALE DURATION STEPS STEP_SECONDS RAMP_SECONDS COOLDOWN_SECONDS RECOVERY_SECONDS MAX_VUS; do
  if [ -n "${!name:-}" ]; then k6_env+=(--env "$name=${!name}"); fi
done
# The load test uses k6's standard summary export. The stress test writes its own summary files (handleSummary).
k6_args=(run --quiet --no-color)
if [ "$mode" = load ]; then k6_args+=(--summary-export /out/summary.json); fi

set +e
# Git Bash on Windows rewrites Linux paths such as /work before docker sees them. MSYS_NO_PATHCONV stops that, and does nothing elsewhere.
MSYS_NO_PATHCONV=1 docker run --rm --name "$k6_name" --network "$network" \
  --volume "$root/load:/load:ro" \
  --volume "$root/$stack_out:/out:rw" \
  "${k6_env[@]}" "$K6_IMAGE" "${k6_args[@]}" "/load/$script" 2>&1 | tee "$stack_out/k6.log"
k6_status="${PIPESTATUS[0]}"
set -e

echo
if [ "$k6_status" -eq 0 ]; then
  if [ "$mode" = load ]; then
    echo "PASS load: every threshold held. Summary: $stack_out/summary.json, report: $stack_out/report.html"
  else
    echo "PASS stress: the stack recovered at 1x. Steps: $stack_out/stress-summary.md, report: $stack_out/report.html"
  fi
else
  echo "FAIL $mode (k6 exit $k6_status): a threshold or the run failed. See $stack_out/k6.log"
  exit 1
fi
