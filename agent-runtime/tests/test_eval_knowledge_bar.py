"""ADR 0060's bar, read from two results files as `python -m evals` writes them. No model runs."""

import json
from pathlib import Path
from typing import Any

import pytest
from evals.knowledge_bar import main

type Json = dict[str, Any]

MODEL = {"provider": "gateway", "model": "claude-sonnet-5-5"}


def row(job: str, passed: int, cases: int = 10, of: int | None = None) -> Json:
    outcomes = [{"case": f"case-{n}", "passed": n < passed} for n in range(cases)]
    return {
        **MODEL,
        "job": job,
        "cases": cases,
        "of": of or cases,
        "passed": passed,
        "outcomes": outcomes,
    }


def run(*rows: Json, dollars: float = 1.0, stopped: str | None = None) -> Json:
    spend = {"calls": 40, "dollars": dollars, "unpriced": [], "stopped": stopped}
    return {"models": [MODEL], "spend": spend, "results": list(rows)}


def compared(tmp_path: Path, without: Json, knowing: Json) -> int:
    first, second = tmp_path / "without.json", tmp_path / "with.json"
    first.write_text(json.dumps(without))
    second.write_text(json.dumps(knowing))
    return main([str(first), str(second)])


def without(golden: int = 20, long: int = 8, dollars: float = 1.0) -> Json:
    return run(
        row("workflow_draft", golden, 24), row("workflow_draft_long", long, 12), dollars=dollars
    )


def knowing(golden: int = 20, long: int = 8, dollars: float = 1.0) -> Json:
    return run(
        row("workflow_draft_knowledge", golden, 24),
        row("workflow_draft_long_knowledge", long, 12),
        dollars=dollars,
    )


@pytest.mark.parametrize(
    ("with_tools", "code", "said"),
    [
        (knowing(long=10, dollars=3.0), 0, "PASS: 2 more right, at least 2 more."),
        (knowing(dollars=1.2), 0, "PASS: 0 more right, at 1.20 times the cost, no more than 1.2."),
        (knowing(long=9, dollars=1.1), 0, "PASS: 1 more right, at 1.10 times the cost"),
        (knowing(dollars=1.7), 1, "FAIL: 0 more right, at 1.70 times the cost, more than 1.2."),
        (knowing(long=7, dollars=0.5), 1, "FAIL: 1 fewer right."),
    ],
)
def test_the_bar_is_two_more_right_or_as_many_at_no_more_than_1_2_times_the_cost(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], with_tools: Json, code: int, said: str
):
    assert compared(tmp_path, without(), with_tools) == code
    printed = capsys.readouterr().out
    assert said in printed
    assert "Without the knowledge tools: 28 of 36 right" in printed


def test_without_a_known_cost_only_two_more_right_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    unpriced = run(row("workflow_draft", 20, 24), row("workflow_draft_long", 8, 12), dollars=0.0)

    assert compared(tmp_path, unpriced, knowing()) == 1
    assert "the cost of a run isn't known" in capsys.readouterr().out
    assert compared(tmp_path, unpriced, knowing(long=10)) == 0


@pytest.mark.parametrize(
    ("first", "second", "why"),
    [
        (knowing(), knowing(), "also ran workflow_draft_knowledge"),
        (run(*without()["results"], *knowing()["results"]), knowing(), "mixes both arms"),
        (run(*without()["results"], row("answer", 5)), knowing(), "also ran answer"),
        (without(), run(), "ran none of the drafter's jobs"),
        (run(row("workflow_draft", 20, 20, of=24)), knowing(), "stopped early"),
        (
            run(row("workflow_draft", 20, 24), stopped="the cap of $5.00"),
            knowing(),
            "stopped early",
        ),
        (
            run(row("workflow_draft", 20, 24)),
            run(row("workflow_draft_knowledge", 20, 24) | {"model": "claude-opus-5-5"}),
            "different models",
        ),
        (without(), run(row("workflow_draft_knowledge", 20, 24)), "different cases"),
    ],
)
def test_files_that_aren_t_one_arm_each_of_the_same_run_can_t_be_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], first: Json, second: Json, why: str
):
    assert compared(tmp_path, first, second) == 2
    assert why in capsys.readouterr().err
