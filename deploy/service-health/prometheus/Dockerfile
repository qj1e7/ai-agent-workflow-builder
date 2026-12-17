FROM prom/prometheus:v3.13.7@sha256:51c6c8c4b7866c76507995b1a16559e32ea8e96a75f77aba60d681ff40a973b9
COPY prometheus/prometheus.yml prometheus/rules.yml prometheus/start.sh /etc/prometheus/
USER nobody
ENTRYPOINT ["/bin/sh", "/etc/prometheus/start.sh"]
CMD []
