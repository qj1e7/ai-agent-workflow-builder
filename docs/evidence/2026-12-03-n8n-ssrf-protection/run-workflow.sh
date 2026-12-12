#!/bin/sh
# Runs inside each n8n container: a listener on n8n's own host (port 8099), then the probe
# workflow once through n8n's CLI, then a summary of what each block got.
set -u
echo "SSRF settings: $(env | grep '^N8N_SSRF_' | sort | tr '\n' ' ')"
node /probe/server.mjs self 8099 >/tmp/self.log 2>&1 &
if ! n8n import:workflow --input=/probe/workflow.json >/tmp/import.log 2>&1; then
  cat /tmp/import.log
  exit 1
fi
n8n execute --id=ssrfProbe0000001 --rawOutput >/tmp/run.json 2>/tmp/run.err
echo "n8n execute exited $?"
node /probe/summarize.mjs /tmp/run.json || { tail -n 40 /tmp/run.err; head -c 2000 /tmp/run.json; }
echo "--- the listener on n8n's own host logged:"
cat /tmp/self.log
