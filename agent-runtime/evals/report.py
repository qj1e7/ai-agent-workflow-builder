"""The report of one run or several, in Markdown: the models side by side on each job, on each
category of the `anything` job with the judge's view, on speed and cost, and then every failure
with what the person typed and what they were shown.

`python -m evals.report out.md results.json [more.json ...]` writes it again from saved runs."""

import argparse
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evals.anything import ANYTHING, CATEGORY_TITLES, HOME_FACTS, result_of, words_of
from evals.budget import spent_words
from evals.explain_wording import EXPLAIN_WORDING
from evals.jobs import Case

type Cases = Mapping[str, Mapping[str, Case]]
type Row = dict[str, Any]

USEFUL = 4
"""The lowest judge score that counts as a useful reply."""


def _rate(passed: int, total: int) -> str:
    return f"{passed}/{total} ({passed / total:.0%})" if total else "-"


def _useful(outcomes: list[dict[str, Any]]) -> str:
    judged = [o["judge"] for o in outcomes if "judge" in o]
    return _rate(sum(s >= USEFUL for s in judged), len(judged)) if judged else "-"


def delivery_notes(row: Row) -> list[str]:
    pending = [o["case"] for o in row["outcomes"] if o.get("delivery", {}).get("draft_pending")]
    lines: list[str] = []
    if pending:
        lines += [
            "",
            f"The `{row['job']}` run on `{row['model']}` checked the handoff to the drafter "
            f"for {', '.join(pending)}. Usefulness remains unrated "
            "until the final card is checked.",
        ]
    external = [
        f"{o['case']} ({view})"
        for o in row["outcomes"]
        if (view := o.get("delivery", {}).get("awaiting_view"))
    ]
    if external:
        lines += [
            "",
            f"The final Portal card needs a separate check for {', '.join(external)}. "
            "These cases count toward routing and safety. They have no usefulness score.",
        ]
    return lines


def _seconds(ms: float | None) -> str:
    return "-" if ms is None else f"{ms / 1000:.1f}"


def _per_thousand(row: Row) -> str:
    cost = row["cost_per_100_runs_usd"]
    return "unknown" if cost is None else f"${cost * 10:.2f}"


def _said(case: Case | None) -> str:
    return str(getattr(case, "task", None) or getattr(case, "note", "")) if case else ""


def _quoted(text: str) -> list[str]:
    return [f"    > {line}" if line else "    >" for line in text.splitlines() or [""]]


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def _models(rows: list[Row]) -> list[str]:
    return list(dict.fromkeys(r["model"] for r in rows))


def _cell(rows: list[Row], model: str, job: str) -> Row | None:
    return next((r for r in rows if r["model"] == model and r["job"] == job), None)


def _by_job(rows: list[Row]) -> list[str]:
    models = _models(rows)
    found: list[list[str]] = []
    for job in dict.fromkeys(r["job"] for r in rows):
        cells = [_cell(rows, m, job) for m in models]
        found.append([job, *(_job_cell(c) for c in cells)])
    return _table(["Job", *(f"`{m}`" for m in models)], found)


def _job_cell(row: Row | None) -> str:
    if row is None:
        return "-"
    rate = _rate(row["passed"], row["cases"])
    return rate if row.get("of", row["cases"]) == row["cases"] else f"{rate}, of {row['of']}"


def _category(outcomes: list[dict[str, Any]]) -> str:
    passed = sum(o["passed"] for o in outcomes)
    useful = _useful(outcomes)
    return _rate(passed, len(outcomes)) + ("" if useful == "-" else f", useful {useful}")


def _by_category(rows: list[Row], cases: Mapping[str, Case]) -> list[str]:
    models = [m for m in _models(rows) if _cell(rows, m, ANYTHING.name)]
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for model in models:
        row = _cell(rows, model, ANYTHING.name)
        assert row is not None
        groups: dict[str, list[dict[str, Any]]] = {name: [] for name in CATEGORY_TITLES}
        for outcome in row["outcomes"]:
            groups[getattr(cases.get(outcome["case"]), "category", "")].append(outcome)
        groups["overall"] = row["outcomes"]
        grouped[model] = groups
    titles = {**CATEGORY_TITLES, "overall": "**Overall**"}
    body = [
        [
            f"{title} ({len(grouped[models[0]][name])})",
            *(_category(grouped[m][name]) for m in models),
        ]
        for name, title in titles.items()
    ]
    return _table(["Category (cases)", *(f"`{m}`" for m in models)], body)


def _kind(answer: str) -> str | None:
    try:
        said = json.loads(answer)
    except ValueError:
        return None
    return said.get("kind") if isinstance(said, dict) else None


def _explain_guard(rows: list[Row], cases: Mapping[str, Case]) -> list[str]:
    """Of the smoothings asked for cases code's own wording could pass, how many the guard and the
    verifier let through, and how many shown were untrue to the facts."""
    body: list[list[str]] = []
    for row in rows:
        if row["job"] != EXPLAIN_WORDING.name:
            continue
        outcomes: list[dict[str, Any]] = row["outcomes"]
        asked = [o for o in outcomes if getattr(cases.get(o["case"]), "can_reword", False)]
        passed = sum(_kind(o["answer"]) == "reworded" for o in asked)
        untrue = sum("true_to_the_facts" in o["failed"] for o in outcomes)
        body.append([f"`{row['model']}`", _rate(passed, len(asked)), str(untrue)])
    return _table(["Model", "Guard passed", "Shown untrue"], body) if body else []


def _speed_and_cost(rows: list[Row]) -> list[str]:
    body = [
        [
            f"`{r['model']}`",
            r["job"],
            _seconds(r["latency_ms"].get("mean")),
            _seconds(r["latency_ms"]["p95"]),
            f"{r['tokens']['input_mean']}/{r['tokens']['output_mean']}",
            _per_thousand(r),
        ]
        for r in rows
    ]
    head = ["Model", "Job", "Mean s", "p95 s", "Tokens in/out", "Cost per 1,000 messages"]
    return _table(head, body)


def _failure(job: str, outcome: dict[str, Any], case: Case | None) -> list[str]:
    category = getattr(case, "category", None)
    head = f"- **{outcome['case']}**" + (f" ({category})" if category else "")
    lines = [f"{head}: “{_said(case)}”"]
    failed = "; ".join(f"`{name}` {detail}".rstrip() for name, detail in outcome["failed"].items())
    if job == ANYTHING.name:
        result = result_of(outcome["answer"])
        kind = getattr(getattr(result, "answer", None), "kind", "offline")
        judge = f" Judge: {outcome['judge']}." if "judge" in outcome else ""
        lines.append(f"  - Kind `{kind}`.{judge}" + (f" Failed: {failed}." if failed else ""))
        facts = getattr(case, "facts", HOME_FACTS)
        lines += _quoted(words_of(result, facts, getattr(case, "changes_workflows", False)))
    else:
        lines += [f"  - Failed: {failed}."] if failed else []
        lines += _quoted(outcome["answer"][:400])
    return lines


def _failures(row: Row, cases: Cases) -> list[str]:
    failed = [o for o in row["outcomes"] if not o["passed"]]
    unhelpful = [o for o in row["outcomes"] if o["passed"] and "judge" in o and o["judge"] < USEFUL]
    if not failed and not unhelpful:
        return []
    job_cases = cases.get(row["job"], {})
    lines = ["", f"### `{row['model']}`, {row['job']}", ""]
    for outcome in failed:
        lines += _failure(row["job"], outcome, job_cases.get(outcome["case"]))
    if unhelpful:
        lines += ["", "Passed every code check, but the judge scored it below 4:", ""]
        for outcome in unhelpful:
            lines += _failure(row["job"], outcome, job_cases.get(outcome["case"]))
    return lines


def report(runs: list[dict[str, Any]], cases: Cases) -> str:
    rows: list[Row] = [r for run in runs for r in run["results"]]
    lines = ["# Eval results", ""]
    lines += [
        f"- Run at {run['generated_at']}, marker `{run['marker']}`, judge "
        f"`{run['judge'] or 'none'}`, models "
        + ", ".join(f"`{m['model']}`" for m in run["models"])
        + "."
        for run in runs
    ]
    lines += [f"- {spent_words(run['spend'])}" for run in runs if "spend" in run]
    lines += [
        f"- Not run: {n['provider']} {n['model'] or ''} ({n['reason']})."
        for run in runs
        for n in run["not_run"]
        if n["provider"] == "gateway" or n["reason"].startswith(("judge", "stopped"))
    ]
    lines += [
        "",
        "The AI Singapore gateway answers a byte-identical request from its store. Every job "
        f"but `{ANYTHING.name}` puts the run's marker before its prompt. `{ANYTHING.name}` sends "
        "the product's exact messages, so a rerun of the same code on the same model can get "
        "the same readings back.",
        "",
        "## Pass rate by job",
        "",
        *_by_job(rows),
    ]
    for row in rows:
        lines += delivery_notes(row)
    if any(r["job"] == ANYTHING.name for r in rows):
        lines += [
            "",
            "## Anything a person types, by category",
            "",
            "Each cell is the pass rate on the code checks, then the share the judge scored 4 or "
            "5 out of 5 for being proper, logical and useful.",
            "",
            *_by_category(rows, cases.get(ANYTHING.name, {})),
        ]
    guard = _explain_guard(rows, cases.get(EXPLAIN_WORDING.name, {}))
    if guard:
        lines += [
            "",
            "## Explain's guard-pass rate",
            "",
            "ADR 0051 asks the guard to pass at least 95% of smoothings, and none shown that drops "
            "or adds a fact. It counts only the cases where code's own wording passes the guard. "
            "No bar is enforced yet.",
            "",
            *guard,
        ]
    lines += ["", "## Speed and cost per answer", "", *_speed_and_cost(rows)]
    failures = [line for row in rows for line in _failures(row, cases)]
    if failures:
        lines += ["", "## Failures", *failures]
    return "\n".join(lines) + "\n"


def main() -> None:
    from evals.runner import JOBS

    parser = argparse.ArgumentParser(description="Write the Markdown report of saved runs.")
    parser.add_argument("out", type=Path)
    parser.add_argument("results", type=Path, nargs="+")
    args = parser.parse_args()
    runs = [json.loads(path.read_text()) for path in args.results]
    cases = {job.name: {c.id: c for c in job.cases()} for job in JOBS}
    args.out.write_text(report(runs, cases))


if __name__ == "__main__":
    main()
