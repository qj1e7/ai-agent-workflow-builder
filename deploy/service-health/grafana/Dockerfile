FROM grafana/grafana:13.4.0@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2
COPY grafana/grafana.ini /etc/grafana/grafana.ini
COPY grafana /etc/service-health/
USER 472
ENTRYPOINT ["/bin/sh", "/etc/service-health/start.sh"]
