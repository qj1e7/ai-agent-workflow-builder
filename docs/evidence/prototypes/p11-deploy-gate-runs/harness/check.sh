#!/usr/bin/env bash
# Spike DG-S2: answers each question on throwaway n8n 2.42.6 stacks and prints one line per
# question. Exits 0 when every question has an answer with its evidence in raw/.
#   check.sh            every step below, in order
#   check.sh STEP...    only those steps
# Steps: platform withask pins settings digest perf logs sandbox isolation report.
# It leaves the stacks running; down.sh removes them and their images.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"
mkdir -p "$HARNESS_RAW"
# The task runner's launcher exits when its handshake with n8n times out, so it is started again
# before each probe.
probe() {
  "${platform[@]}" up --detach --no-deps --wait n8n-runners harness-logger
  "${platform[@]}" --profile e2e run --rm --no-deps e2e python -I /harness/probe.py "$1"
}
steps=("$@")
[ "${#steps[@]}" -gt 0 ] || steps=(platform withask pins settings digest perf logs sandbox isolation report)
for step in "${steps[@]}"; do
  case "$step" in
    platform) "$here/up.sh" platform >/dev/null ;;
    withask | pins | settings | digest | perf) probe "$step" >"$HARNESS_RAW/$step.log" 2>&1 ;;
    logs) python3 -I -B "$here/host.py" logs >/dev/null ;;
    sandbox) "$here/up.sh" sandbox >"$HARNESS_RAW/sandbox-up.log" 2>&1
      python3 -I -B "$here/host.py" sandbox >/dev/null ;;
    # The stock check, with the platform linked when its n8n and agent runtime stay up beside the
    # simulation n8n. On a Docker VM too small for both n8n's, it checks the simulation alone and
    # says so on its first line.
    isolation)
      out="$HARNESS_RAW/isolation-check.txt"
      "${platform[@]}" up --detach --wait --no-deps n8n agent-runtime >/dev/null 2>&1 || true
      linked_up=$(docker inspect -f '{{.State.Running}}' "$project-n8n-1" "$project-agent-runtime-1" \
        "$sim_project-n8n-1" 2>/dev/null | sort -u)
      if [ "$linked_up" = true ]; then
        echo "with --platform $project" >"$out"
        args=(--project "$sim_project" --platform "$project")
      else
        echo "simulation alone: $project's n8n, its agent runtime and the simulation n8n were not all running" >"$out"
        args=(--project "$sim_project")
      fi
      if python3 -I -B scripts/simulation_isolation.py "${args[@]}" >>"$out" 2>&1; then
        echo "PASS" >>"$out"
      else
        echo "FAIL" >>"$out"
      fi
      ;;
    report) python3 -I -B "$here/host.py" report ;;
    *) echo "unknown step $step" >&2; exit 2 ;;
  esac
done
