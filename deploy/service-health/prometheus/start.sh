#!/bin/sh
# Prometheus reads a key only from a file, so this writes the two from the environment (ADR 0073).
set -eu
umask 077
mkdir -p /tmp/keys

write_key() {
  if [ "${#2}" -lt 32 ]; then
    echo "$1 is missing or shorter than 32 characters. Run deploy/make-env.sh, which adds it to deploy/.env." >&2
    exit 1
  fi
  printf '%s' "$2" >"/tmp/keys/$1"
}
write_key WAB_METRICS_KEY "${WAB_METRICS_KEY:-}"
write_key WAB_N8N_METRICS_KEY "${WAB_N8N_METRICS_KEY:-}"

# Prometheus has no sign-in, so it listens on its own localhost, which only Grafana shares.
exec /bin/prometheus \
  --config.file=/etc/prometheus/prometheus.yml \
  --storage.tsdb.path=/prometheus \
  --storage.tsdb.retention.time=15d \
  --storage.tsdb.retention.size=500MB \
  --web.listen-address=127.0.0.1:9090
