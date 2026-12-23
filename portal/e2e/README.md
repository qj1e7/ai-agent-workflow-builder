# Portal browser specs

The specs in `e2e/live/` run in a real browser against the whole stack, through the Portal's own address. Run them with `scripts/e2e.sh` from the repository root. See "The browser suite" in [../../e2e/README.md](../../e2e/README.md).

They run in a runner image (`e2e/Dockerfile.runner`) that holds the pinned Playwright and the dependencies from `package-lock.json`, so a `portal/node_modules` on your machine is never used. Docker is the only thing you need.

Screenshots land in `portal/e2e/out/live/shots`, which git ignores.

## Measure a Planner conversation

The [timing script](measure-planner.ts) runs separately on a desktop with
Node 24, Chrome and the Portal dependencies installed. Use a disposable
practice stack with the test model connected and the Alice test account.
Each sample and the warmup create a draft. The browser allows only local
requests and limits writes to Planner submissions.

From the repository root, substitute the practice stack's loopback port.

```sh
node portal/e2e/measure-planner.ts --practice http://127.0.0.1:29586 30
```

The default pace assumes the usual 20 typed messages per minute. If the
practice stack uses another limit, pass that value with `--answers-per-minute`.
Use the same value for both builds. Pauses between turns are outside the
measured interval. The command stops on a failed request.

The result includes per-turn timings, the number of correct replies to
“Outlook” and the total request count. A warmup is excluded from timings.
The [comparison notes](../../docs/evidence/2026-12-23-planner-followups/README.md)
describe how to read the result and compare the earlier build.
