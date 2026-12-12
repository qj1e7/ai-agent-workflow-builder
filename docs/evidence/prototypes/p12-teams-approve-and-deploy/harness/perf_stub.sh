#!/bin/sh
# Twenty presses on the practice copy, timed from the press to the decision. Writes
# ../raw/perf-stub.txt and prints n, p50, p95 and max.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/lib.sh"
RAW=$(cd "$HERE/.." && pwd)/raw
trap stop_stub EXIT
start_stub
"$PY" "$HERE/perf_stub.py" "$BASE" "$RAW/perf-stub.txt"
