# Compare how the Planner reads one turn

Run these commands from `agent-runtime`. They use synthetic replies, require no
account, and print a JSON report to standard output.

```sh
uv run --locked python -m evals.turn_replay
uv run --locked python -m evals.turn_replay --split context
uv run --locked python -m evals.turn_replay --split faults
uv run --locked python -m evals.turn_replay --split holdout
```

Use [development cases](cases/turn_development.json) for prompt work. Freeze
the candidate before running the [holdout](cases/turn_holdout.json). Keep those
cases out of prompt changes. The [failure cases](cases/turn_faults.json)
simulate a timeout, an outage, recovery, and unusable or absent advice. Expect
warnings on standard error. Offline runs skip the retry delay.

## Check what changed on a plan

The [context cases](cases/turn_context.json) start from a synthetic card in
the active chat. Each turn in a group gets its own copy. A previous exchange
can be a side question. Turns in the file are independent.

For a correction, both readers must return the expected request and schedule
row. The name, other rows, restrictions, conflict notice and approval
preference must stay intact. A side question or stale correction must get an
answer about the current plan with the required details and no edit. Neither
outcome should start a new task.

Look at each reader's issues even when the routes match. Two readers that
both miss a change have zero regressions and still fail this check. The report
includes issue names only. Check saved state across turns in the application.

## Compare a model in the approved environment

Use the approved evaluation gateway with its existing `AGENT_MODEL_BASE_URL`
and `AGENT_MODEL_API_KEY`. The following command makes billable calls. Replace
`MODEL` with the approved gateway model name. Add `--split holdout` only after
you freeze the prompt.

```sh
uv run --locked python -m evals.turn_replay --gateway-model MODEL
```

Each turn runs twice in alternating order. Both sides use the same synthetic
request and model. Each uncertain read normally makes one call. The existing
reader may retry a recoverable failure once. The candidate asks for an
optional proposal in that call. The experiment supplies only the names of
current fields and any outstanding question as extra context. The model
never gets the scripted reply or the expected label.

Use the same `PLANNER_READ_TIMEOUT_SECONDS` as the deployed reader. The command
uses the runtime's default when unset, validates the same range and reports
the limit alongside the results. Each side still has the overall turn limit.

## Review the report

Start with the route, call, failure, retry, and fixed fallback counts under
`totals`. The turn clock counts model attempts, including failures.
Check each pair by case ID. Compare the answer kind, task flag, and elapsed
milliseconds alongside the route and any retries. The report
omits the request, model output, and evidence. A checked proposal passed
shape, field, and quote checks. A person still needs to verify its meaning.

- A null proposal means no original read succeeded. Quick answers and
  refusals bypass the read. A failed read has a problem code and no prediction.
  A successful read can have missing or invalid advice.
- A disagreement compares the proposal with the case label. A regression
  counts a pair with a new issue, more calls or retries, or a new fixed fallback.
  Inspect both sides for existing issues. The command exits with code 1 for
  candidate issues, regressions, or disagreements.
- `draft_proxy` means the runtime result fits the handoff check in
  [anything.py](anything.py). `direct` covers other non-refusal answers,
  including cards. For example, a correction may still return
  `check_workflows`. Inspect `answer_kind` even when both routes match.
- The replay uses rules mode with free replies off. Timing covers that
  runtime path. Scripted timing measures local work only. Verify the Platform
  route, final answer, and desktop latency in the application tests.

Review disagreements and any route or answer changes before adopting a
prompt or model. No result updates the Planner, chat state, or approvals.
Follow [ADR 0050](../../docs/adr/0050-trace-the-planner-in-self-hosted-langfuse-and-people-decide-what-it-learns.md)
for consent and human review.
