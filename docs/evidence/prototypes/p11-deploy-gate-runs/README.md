# n8n 2.42.6: runs with no Ask, test runs and version identity (spike DG-S2)

Path: docs/evidence/prototypes/p11-deploy-gate-runs/README.md

This is spike DG-S2 of `docs/design/chat-first/DEPLOY-GATE-PLAN.md`, run on 3 Dec 2026 for ADR 0061. It gates DG7, which lets a deployed version write with no approval on each run, and DG12, which lets every n8n block run in the sandbox. Nothing here is product code. The answers are in [findings.md](findings.md).

## The questions

1. In a test run of a version with no Ask an Approver step, started through the draft run `orchestration/n8n_starts.py:118 _run_draft` uses, do the pins of ADR 0045, amendment 7, stop every n8n write block from running? HTTP Request, Code, Jira, Slack and Google Sheets each tried.
2. What does n8n show when Make the approved changes gets our API's refusal in a test run? Can the block end a test run as passed with "would make N" instead?
3. When only a workflow's settings change in the platform's n8n, does `workflowVersionId` change?
4. At a run's first call, can our API read the execution with its data, compute `builder/versions.py:507 run_digest` from its `workflowData`, and match it to the digest it recorded? How long does it take?
5. With `orchestration/mock_setup.py` refusing nothing, which addresses do HTTP Request and Code reach in the sandbox n8n?
6. Does Code in the sandbox run in its task runner, with none of n8n's secrets, as P9 found for the platform's n8n?

## How it ran

**Two throwaway stacks, never the team lead's.**

- `dgs2`, the platform stack: `deploy/compose.yaml` and `deploy/compose.e2e.yaml` built from this checkout under the image tag `dgs2`, so no `dev` or `sim` tag moved. `harness/compose.harness.yaml` lies over them. n8n is `n8nio/n8n:2.42.6` with our node pack, as `deploy/n8n/Dockerfile` builds it, and its external task runner `n8nio/runners:2.42.6`.
- `dgs2-sim`, the simulation n8n and its gateway, started by `scripts/simulation.sh` with `SIM_BUILD=0`, so it runs the `sim` images the last build left and builds nothing. For questions 5 and 6, `dgs2`'s platform-api joins its link, as `scripts/e2e.sh` does with `E2E_SIMULATION=on`.
- Nothing publishes a port. The probes run inside the stacks' own containers.

**What the harness changes, and only in `dgs2`.**

- `harness/overlay/sitecustomize.py` patches platform-api's process. Each patch is off until its flag file is in `/flags`, so one stack runs the code at its commit and then the spike's design. `checker_off` lets a test run of a version with n8n's own write blocks start, as it will after DG10. `digest` adds the first-call check. `would_make` is the proposed end rule for a test run. Every call to our blocks' API logs its kind and time.
- `harness/node/MakeApprovedChanges.node.js` replaces the built block in n8n. It differs only when our API answers a write with `"test": true`.
- `harness-logger` logs every request it gets, so a block that ran leaves a line there.
- No Cosmos DB emulator. Activity is read from PostgreSQL, the platform's default. The Docker VM had 7.6 GiB and 0.5 to 0.9 GiB free beside the stacks already running there, and the kernel killed an n8n for memory five times. So the sandbox phase stops the platform's mocks, agent runtime and task runner first, and the stock isolation check runs with `--platform` only when both n8n's and the agent runtime stay up. In this run they didn't, so it checked the simulation alone (`raw/isolation-check.txt`, first line).
- Docker's own name lookup failed now and then under that load (`EAI_AGAIN` for a name that answered in the run before). The sandbox's answers rest on runs where each of its own services answered at least once.
- One SQL insert per edited version: a row in `builder.tried_versions`, as `try_beside` writes for a version an Approver said yes to. It stands for the deploy record DG4 adds, so the first call's version check takes the run.

**Run it again.**

```sh
docs/evidence/prototypes/p11-deploy-gate-runs/harness/check.sh      # every step, then the answers
docs/evidence/prototypes/p11-deploy-gate-runs/harness/check.sh report  # the answers from raw/
docs/evidence/prototypes/p11-deploy-gate-runs/harness/down.sh       # removes both stacks and the dgs2 images
```

`check.sh` prints one line per question and exits 0 when each has its answer and evidence. A step can run alone, as `check.sh pins`. It needs bash, Docker, and `python3`.

| File | What it does |
|---|---|
| `harness/env.sh` | The two compose projects and the image tag |
| `harness/up.sh` | `up.sh platform`, then `up.sh sandbox` |
| `harness/probe.py` | Runs in `dgs2`'s e2e container: `withask`, `pins`, `settings`, `digest`, `perf` |
| `harness/sandbox_probe.py` | Runs in `dgs2-sim`'s gateway, which holds the simulation n8n's owner |
| `harness/host.py` | Joins platform-api's `HARNESS_` log lines, runs the sandbox probe, writes the lane files and the answers |
| `raw/*.json` | What each probe saw: ids, states, n8n statuses, block runs, timings |
| `raw/l1-*.txt` to `raw/l10-*.txt`, `raw/perf-first-call.txt` | One file per lane of the plan's **Verify, live** and **Verify, perf** boxes |
| `raw/platform-api-harness.log` | platform-api's `HARNESS_` lines only |
| `raw/sandbox.json`, `raw/sandbox-with-platform-n8n.json` | The sandbox probe's last run, and an earlier one made while the platform's n8n still ran, so its addresses were tried too |
| `raw/sandbox-runner.log` | The simulation task runner's launcher lines around the last sandbox run |
| `raw/isolation-check.txt` | `scripts/simulation_isolation.py`, with `--platform dgs2` when it could run |

Nothing written here holds a key. The sandbox probe reads Code's environment, and `host.py` keeps only its names and whether any value of n8n's or the gateway's secrets was in it.
