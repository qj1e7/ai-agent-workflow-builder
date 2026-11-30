# Load and stress test: k6 against the running stack

**Date.** 1 Dec 2026, 00:28 to 00:39 Singapore time (30 Nov, 16:28 to 16:39 UTC).
**Code.** Branch `test/load-and-stress-testing`, on `main` at `7901d6f`. The app code is the same as `main`. The branch adds the stress test and the HTML reports.
**Commands.** `scripts/load.sh` (the load test), then `scripts/load.sh stress` (the stress test). Each started its own stack from a clean start and took it down with its volumes afterwards.
**Tool.** k6 2.3.0, the image pinned in `scripts/load.sh`. The scripts are `load/team.js` (load), `load/stress.js` (stress) and `load/lib.js` (the requests both send).
**Result.** Load test: PASS. Stress test: PASS. The stack went past its limits at 4 times the team's load and recovered once the load dropped back.

## The machine

A Windows 11 computer with Docker Desktop (Docker Engine 29.9.2). The Docker VM had 12 CPUs and 7.7 GiB of memory. The k6 generator ran in the same VM, on the stack's own network. This is a different machine from the Apple M3 Max used on 22 Oct and 31 Oct, so the numbers here should be compared with each other, not with those runs.

## What both tests send

Every request goes through the Portal's nginx as Alice, the way the browser sends it. Before the measured part, each test starts 30 runs and waits until they all settle, so the history holds 31 runs.

| Path | Route | Rate at 1x | p95 limit |
|---|---|---|---|
| List runs | `GET /api/v1/runs` | 10 a second | 250 ms |
| Get one run | `GET /api/v1/runs/{run_id}` | 10 a second | 100 ms |
| Events page | `GET /api/v1/runs/{run_id}/events?after=0` | 10 a second | 100 ms |
| List approvals | `GET /api/v1/teams-stub/messages` | 5 a second | 100 ms |
| Portal static | the page and one script or style file | 10 a second, 2 requests each | 100 ms |
| Start a run | `POST /api/v1/use-cases/{use_case_id}/runs` | 1 every 5 seconds | 500 ms |

1x is a team several times busier than the sponsor's five support staff (see `docs/evidence/load-test/README.md`). A path also fails when 1 percent or more of its requests fail.

## The load test

The rates above, held for 60 seconds. Every threshold held, all 3,318 checks passed and no request failed.

| Path | Requests | Median | p95 | p95 limit |
|---|---|---|---|---|
| List runs | 601 | 18.1 ms | 25.4 ms | 250 ms |
| Get one run | 601 | 16.3 ms | 23.8 ms | 100 ms |
| Events page | 600 | 20.8 ms | 29.1 ms | 100 ms |
| List approvals | 301 | 9.4 ms | 14.5 ms | 100 ms |
| Portal static | 1,202 | 0.6 ms | 1.7 ms | 100 ms |
| Start a run | 13 | 56.0 ms | 86.7 ms | 500 ms |

The slowest path, the events page, used 29 percent of its limit.

## The stress test

**What it does.** The read rates step up to 1, 2, 4, 6, 8 and 12 times the load test's rates. Each step is held for 60 seconds, with a 5 second ramp between steps. Then the rate drops back to 1x. A 15 second cooldown lets the queue drain, and a 60 second recovery step is measured against the load test's limits. Starting runs stays at one every 5 seconds in every step. A run grows the history that list runs returns, so scaling it as well would mix a second cause into the result.

**What passes or fails.** Only the recovery step can fail the test. The steps above 1x are there to find where the stack stops keeping up, so going past the limits there is expected.

**Result.** 88,414 requests in 8 minutes, the setup's included. No request failed in any step, even at 12x.

| Step | Wanted, req/s | Sent, req/s | List runs p95 | Get run p95 | Events p95 | Approvals p95 | Static p95 | Start a run p95 | Within limits |
|---|---|---|---|---|---|---|---|---|---|
| 1x | 55 | 55 | 25.9 ms | 23.4 ms | 29.2 ms | 14.8 ms | 1.6 ms | 50.5 ms | yes |
| 2x | 110 | 110 | 27.8 ms | 24.7 ms | 30.4 ms | 13.8 ms | 1.5 ms | 47.0 ms | yes |
| 4x | 220 | 220 | 537 ms | 524 ms | 318 ms | 493 ms | 1.5 ms | 1.25 s | no |
| 6x | 330 | 262 | 11.7 s | 11.7 s | 6.2 s | 11.7 s | 1.4 ms | 51.0 s | no |
| 8x | 440 | 286 | 12.4 s | 12.3 s | 6.4 s | 12.3 s | 1.2 ms | 52.8 s | no |
| 12x | 660 | 359 | 13.1 s | 13.1 s | 6.8 s | 13.0 s | 1.0 ms | 54.5 s | no |
| Cooldown, 1x | 55 | 55 | 7.1 s | 7.1 s | 4.4 s | 7.0 s | 1.4 ms | 4.4 s | no |
| Recovery, 1x | 55 | 55 | 43.1 ms | 33.2 ms | 39.4 ms | 15.1 ms | 1.4 ms | 59.5 ms | yes |

`stress/stress-summary.md` has the same table with each limit and the reason a step failed. `stress/stress-summary.json` has the median, p95, p99 and maximum of every path in every step.

## What the numbers mean

- **The stack keeps up with twice the load test and stops keeping up between 2x and 4x.** At 2x every path is as fast as at 1x. At 4x every API path is over its limit: the reads take up to 0.54 s at p95, and starting a run 1.25 s.
- **The API serves about 140 requests a second at most.** It served 35 a second at 1x, 70 at 2x and 140 at 4x. Past that it served 142, 126 and 119 a second while being asked for 210 to 420. The extra requests queued, and each one waited 6 to 13 seconds.
- **platform-api is what saturates.** Its CPU had a median of 99 percent of one core and a peak of 155 percent (`stress/stats.log`). PostgreSQL peaked at 31 percent and the Cosmos DB emulator at 42 percent, so the database was not the limit. The 22 Oct probes found the same thing on the laptop: platform-api runs as one process and runs out of room first.
- **It gets slow, it does not fail.** No request failed in any step. Past 4x, k6 hit its limit of 300 virtual users per path, because each user waited about 12 seconds for an answer. It then dropped 33,819 planned iterations it could not start. That shows as "Sent" below "Wanted". It is the stack's limit showing through, not a fault in the generator.
- **Starting a run suffers most.** At 6x and above a start took about 51 to 55 seconds at p95. It waits behind the reads in the same process.
- **The Portal's static files never slowed down.** nginx served them in under 2 ms at every step. So the Portal's page still opens when the API is overloaded, though the data on it waits for the API.
- **It recovers on its own.** In the 15 seconds after the load dropped, the queue was still draining (7 s at p95). In the next 60 seconds every path was back within its limit, close to the 1x step. Nothing had to be restarted.
- **The events page held up better than the other reads,** at about half their wait time under overload. It reads the Cosmos DB emulator after one PostgreSQL query. We did not measure why it differs.

## What would raise the limit

These are not changed by this branch. Each would need its own measurement.

- More than one platform-api worker or replica. Azure Container Apps can add replicas on load.
- Paging for list runs, which still returns every run.

## Files

| File | What it is |
|---|---|
| `load/report.html`, `stress/report.html` | k6's HTML report: request rate, response times and failures over time. Open it in a browser. |
| `load/k6.log` | k6's output, with each threshold |
| `stress/k6.log` | k6's output: its warnings and the step table. The stress test prints the table in place of k6's usual summary. |
| `load/summary.json` | k6's metrics export for the load test |
| `stress/summary.json` | k6's full summary data for the stress test, every path in every step |
| `stress/stress-summary.md`, `stress/stress-summary.json` | The step table, the knee and the recovery result |
| `load/stats.log`, `stress/stats.log` | CPU and memory of each container every few seconds |
| `load/load.txt`, `stress/stress.txt` | What `scripts/load.sh` printed |

## How to run it again

```
scripts/load.sh                 # load test, output in load/out/
scripts/load.sh stress          # stress test, output in load/out/stress/
STEPS=1,2,3,4 STEP_SECONDS=30 scripts/load.sh stress   # finer steps around the knee
```

The stress test also runs in GitHub Actions when started by hand: the `stress` workflow, with the steps and step length as inputs. Its table appears in the run's summary, and its files are kept as the `k6-stress` artifact. On Windows, run the scripts in Git Bash with `MSYS_NO_PATHCONV=1`, so Docker gets the volume paths as written.

## What these tests do not cover

- One run of each test, on one laptop. The knee is a range, between 2x and 4x, not a figure.
- The live event stream (SSE) under many viewers. Both tests read the events page as JSON.
- Run completion, approvals decided under load, and retries.
- The browser. Page rendering is not measured.
- Azure, a real Cosmos DB account, TLS, DevNet, and any real Jira, Teams or GitHub. Numbers on Azure Container Apps will differ.
- Long runs. The longest test lasts 8 minutes, so memory growth over hours is not seen (a soak test).
