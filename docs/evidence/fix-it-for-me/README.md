# How often Fix it for me gets a broken run going again

Measured on 16 December 2026 for issue #516.

**The platform can now get all 7 of the runs that need a fix going again. It was 2 before ADR 0072, and 6 with it.** The seventh needed ADR 0064 changed. That is with a perfect fixer: the mock model hands in a fix we know is right.

**A real model then fixed all 7 too, on one try each.** Claude Sonnet 5.5 found each cause and wrote each fix itself, for about $0.03 a run.

## What was measured

A fixed set of 16 runs, in `e2e/tests/broken_runs.py`. Each workflow is drafted, approved and live. Then something breaks it and it runs again. Where the run page offers Fix it for me, the test presses it, an Approver approves the fix, and the workflow runs once more while whatever broke it stays broken. It counts only when that last run finishes.

What puts each run right was decided before any of them ran.

| What the run needs | Runs | Before ADR 0072 | Now |
|---|---|---|---|
| Nothing. It should carry on | 1 | It carried on | Same |
| A retry, once GitHub is back | 2 | No fix offered, which is right | Same |
| A person, for a new key, repository or Jira setting | 4 | No fix offered, which is right | Same |
| A small change to the workflow | 7 | **2 running again**, 4 handed back, 1 never offered | **7 running again** |
| A change no fix may make | 2 | 1 sent to n8n, which is right. 1 offered a fix that can't work | Same |

## The 7 runs a fix could put right

| Run | Before ADR 0072 | Now |
|---|---|---|
| A note after the approval has a mistake in its expression | Running again | Running again |
| A check after the approval compares the wrong type | Running again | Running again |
| GitHub sends a yes or no field as text | Handed back: practice couldn't replay the stop | Running again |
| An early release's title reads a missing step | Handed back, same reason | Running again |
| An early release's title has a mistake in its expression | Handed back, same reason | Running again |
| An early release's note reads a missing step | Handed back, same reason | Running again |
| GitHub no longer sends the field the title reads | Never offered: ADR 0064 left it out | Running again |

Each took under a minute from pressing Fix it for me to the workflow being back on, with the approval given at once.

## With a real model

Claude Sonnet 5.5, through the AI Singapore gateway, on the code of pull request #557. It ran the 7 runs a fix could put right, and 1 that no fix may. Each fix was read afterwards, because a run that finishes isn't proof that its fix is right.

| Run | What the model changed | Right? |
|---|---|---|
| GitHub no longer sends the field the title reads | The title reads the release's name instead | Yes |
| GitHub sends a yes or no field as text | The condition compares text with text | Yes |
| An early release's title reads a missing step | The title is "Early release" and the version | Yes |
| An early release's title has a mistake in its expression | The title is "New early release" and the version | Yes |
| An early release's note reads a missing step | The note is the release's name | Yes |
| A note after the approval has a mistake in its expression | The note is "New release" and the version | Yes |
| A check after the approval compares the wrong type | The check compares text with text | Yes |
| A number a step keeps now comes as text | Nothing. It handed the run back | Yes, no fix may change this |

- **Time:** 47 to 60 seconds from pressing Fix it for me to the workflow being back on, with the approval given at once.
- **Cost:** $0.26 for all 8, counted at Anthropic's list prices, because the gateway publishes none.
- **The hand-back's words were weaker than they could be.** The person was told "The cause couldn’t be confirmed." The model did answer, four times, but each answer named a detail that our check doesn't accept, so none was used.

## Why

**Practice runs used made-up data.** Before it tries a fix, the platform must see the old version fail in practice. It did that with sample releases, never with what the broken run really read. So any stop caused by the data, or on a branch the samples don't take, couldn't be shown, and no fix could be proven. All 5 misses came from this.

**Now practice replays what the stopped run read**, with names, emails, links and written text removed (ADR 0072). It also keeps the names of the fields the run read, without their values, so it can show a step that names a field that is gone (ADR 0064, point 6). That was the seventh run.

ADR 0055, section 11, names three breakages a fix must handle:

- **A renamed repository.** Better than planned: the run carries on by itself.
- **A field that moved.** Fix it for me repairs it.
- **A changed Jira project key.** Not played, since the practice Jira has no switch for it. The nearest case, an issue type that is gone, is caught by the live check, which refuses the approval and says why.

## Other faults this found

1. **Fixed in pull request #551: a drafted workflow with n8n's own Slack, GitHub or Jira block couldn't go live (issue #549).** Deploy to live ended with "It changed since Deploy to live was pressed". The platform writes one name for its key on the block, n8n swaps in the key's real name, and the platform takes that for a change. Renaming the key in the test stack's n8n, and nothing else, lets the same deploy past that point. The other systems on Settings, Systems use the same code, but weren't tried.
2. **Fixed in pull request #557: a GitHub outage reads as our fault.** The run says "our platform could not do this step (HTTP 503)" and never names GitHub.
3. **Fixed in pull request #557: "Stopped before it read anything" is sometimes untrue.** It shows even when n8n's own GitHub block had read the releases.
4. **Fixed in pull request #557: a hand-back can ask the wrong question.** After a broken ticket title, the person is asked "Which Jira project should it use?", and the only choice is the one it already uses.

## How far to trust it

- **The set was written for this, not sampled from real use.** Read "7 of 7" as which kinds of break work, not how often staff will meet them. Three of the five gained are the same cause on different blocks.
- **Before ADR 0072 it was run twice, on main at `5f7bc7acf`.** `2026-12-16-as-main-is.jsonl` is main as it was. The 7 workflows with GitHub's own block never went live there, because of fault 1. `2026-12-16-key-name-matched.jsonl` has the key renamed in the test stack's n8n, so they could be measured. The "before" columns use the second. The count is 2 of 7 in both. It is 2 of 7 again with fault 1 fixed (pull request #551) and no key renamed.
- **With ADR 0072 it was also run twice**, on main at `5af3ccfcb` with the change on top. Both gave 6 of 7, and the second, after the review's fixes, is `2026-12-16-with-adr-0072.jsonl`. The other 9 runs ended as they did before.
- **With the moved field it was run twice more**, with that change on top. Both gave 7 of 7, and the second, after that review's fixes, is `2026-12-16-with-the-moved-field.jsonl`. The other 9 runs ended as they did before.
- **One try each.** The mock model gives the same answer every time, and an earlier pass ended the same way. A real model doesn't. 7 of 7 on one try each could still come from a true rate of about 65%, so more tries are needed before quoting a rate.
- **The real model's results** are in `2026-12-16-with-a-real-model.jsonl`.
- **Not covered:** Agent, Slack and HTTP Request blocks, and a workflow a person changed in n8n.

## Run it again

```sh
E2E_SIMULATION=on FIX_MODEL=on BROKEN_RUNS=rehearsal E2E_SUITES=api API_K=broken_runs scripts/e2e.sh
```

Each run prints a `BROKEN_RUN` line of JSON. These results came from the same compose files on a stack started by hand, so this exact command hasn't been run yet.

For a real model, use `BROKEN_RUNS=real` and set `BROKEN_RUNS_MODEL`, `BROKEN_RUNS_MODEL_STYLE`, `BROKEN_RUNS_MODEL_URL`, `BROKEN_RUNS_MODEL_KEY`, `BROKEN_RUNS_TRIES` and `BROKEN_RUNS_DOLLARS`. It costs money. It starts no new fix that could take the total past the dollar limit, counting $2 for each, which is the platform's own cap. Never put the key in a file that git tracks.
