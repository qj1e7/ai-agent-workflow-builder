# Service health, checked on 17 Dec 2026

Step 4 of [ADR 0073](../../adr/0073-prometheus-and-grafana-show-when-a-service-is-down-failing-or-slow-and-teams-is-told.md). Prometheus and Grafana ran on a laptop and read made-up metrics pages, so every number in the pictures is made up. The CI job `service-health` runs the same checks against the real services.

```sh
python3 -I -B scripts/service_health.py --made-up --drill services --drill prometheus
```

| What we did | What came | Seconds after |
| --- | --- | --- |
| Stopped n8n, agent-runtime, platform-api and the Portal, 10 seconds apart | One Service down post each | 147, 157, 167, 167 |
| Started them again | One Back to normal post each | 218, 228, 238, 238 |
| Froze Prometheus | Prometheus down, and nothing else | 180 |
| Made Prometheus stop asking | Prometheus down, and nothing else | 416 |

An outside system failed behind platform-api the whole time, for more than 20 minutes. No post came for it.

Prometheus used 44 MiB of memory and Grafana 301 MiB. That was one reading, a few minutes after they started. It doesn't decide the size on Azure, which needs a day.

![The platform-api dashboard. Its failed requests are an outside system's, so its own errors are 0.](platform-api.png)

![The workflow runs dashboard, with how many runs started, stopped, asked an Approver and wait now.](runs.png)
