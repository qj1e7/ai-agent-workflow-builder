#!/bin/sh
# Builds the image the browser suites run in and prints its name on the last line of stdout.
# Docker reuses the install layer until package-lock.json changes, so a second run costs a second.
# The install lives in the image, so a host portal/node_modules (built for another OS) is never used.
#
# In CI the build sometimes stalled with no output until the job's 25 minutes ran out (runs
# 49307602741, 49324266238, 49353983671: the stack was healthy and the browser log empty). Where
# `timeout` exists, each try gets RUNNER_BUILD_SECONDS (600 by default) and a stalled try is
# made once more; the times go to stderr, so the log shows which step took long.
set -eu

portal_dir=$(cd "$(dirname "$0")/.." && pwd)
image="${E2E_RUNNER_IMAGE:-portal-e2e-runner:local}"
limit="${RUNNER_BUILD_SECONDS:-600}"

build() {
  if command -v timeout >/dev/null 2>&1; then
    timeout "$limit" docker build -q -f "$portal_dir/e2e/Dockerfile.runner" -t "$image" "$portal_dir" >/dev/null
  else
    docker build -q -f "$portal_dir/e2e/Dockerfile.runner" -t "$image" "$portal_dir" >/dev/null
  fi
}

echo "$(date -u +%H:%M:%S) building the browser runner image" >&2
if ! build; then
  echo "$(date -u +%H:%M:%S) the runner image build failed or ran past ${limit}s; trying once more" >&2
  build
fi
echo "$(date -u +%H:%M:%S) the browser runner image is ready" >&2
echo "$image"
