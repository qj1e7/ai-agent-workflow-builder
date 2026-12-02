"""ADR 0060's bar for n8n-mcp's knowledge tools, from two results files of `python -m evals`: a run
of the drafter's jobs without them (`workflow_draft` and `workflow_draft_long`) and a run of their
`_knowledge` twins. The tools stay on only while they get at least 2 more requests right, or the
same number right at no more than 1.2 times the cost. One more right at no more than 1.2 times the
cost passes too, since it is no worse than the same number right.

A request is right when every check of its case passed. The cost is each run's spend, which counts
every model call, because a drafter job's rows count no tokens of their own. So each run holds one
arm and nothing else, on the same models and the same cases, and neither stopped early.

    uv run python -m evals.knowledge_bar evals/out/without.json evals/out/with.json

Exits 0 when the tools pass the bar, 1 when they don't, and 2 when the files can't be compared."""

import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

from evals.workflow_draft import DRAFTER_JOBS, KNOWING

MORE_RIGHT: Final = 2
MOST_COST: Final = 1.2
DRAFTER_NAMES: Final = frozenset(job.name for job in DRAFTER_JOBS)

type Json = Mapping[str, Any]


class CantCompare(Exception):
    """The two files don't hold the two arms of one comparison. The message says why."""


@dataclass(frozen=True)
class Arm:
    right: int
    cases: int
    dollars: float | None
    """None when the run priced none of its calls, or some of them."""
    models: frozenset[str]
    sets: Mapping[str, frozenset[str]]
    """Each case set, by the name of the job without knowledge, with its case ids."""
    right_by_set: Mapping[str, int]


def arm(results: Json, knowing: bool, named: str) -> Arm:
    rows = [cast(Json, r) for r in results.get("results", [])]
    others = sorted({str(r["job"]) for r in rows if r["job"] not in DRAFTER_NAMES})
    if others:
        raise CantCompare(f"{named} also ran {', '.join(others)}, so its spend isn't the drafter's")
    wrong = sorted({str(r["job"]) for r in rows if str(r["job"]).endswith(KNOWING) != knowing})
    if wrong:
        raise CantCompare(f"{named} also ran {', '.join(wrong)}, so its spend mixes both arms")
    if not rows:
        raise CantCompare(f"{named} ran none of the drafter's jobs for this arm")
    stopped = (results.get("spend") or {}).get("stopped")
    cut = [str(r["job"]) for r in rows if r["cases"] != r.get("of", r["cases"])]
    if stopped or cut:
        raise CantCompare(f"{named} stopped early ({stopped or ', '.join(cut)})")
    spend = cast(Json, results.get("spend") or {})
    dollars = float(spend.get("dollars") or 0)
    priced = dollars > 0 and not spend.get("unpriced")
    sets = {
        str(r["job"]).removesuffix(KNOWING): frozenset(str(o["case"]) for o in r["outcomes"])
        for r in rows
    }
    return Arm(
        right=sum(int(r["passed"]) for r in rows),
        cases=sum(int(r["cases"]) for r in rows),
        dollars=dollars if priced else None,
        models=frozenset(f"{r['provider']}:{r['model']}" for r in rows),
        sets=sets,
        right_by_set={str(r["job"]).removesuffix(KNOWING): int(r["passed"]) for r in rows},
    )


def verdict(without: Arm, knowing: Arm) -> tuple[bool, str]:
    """Whether the knowledge tools pass the bar, and why, in a sentence."""
    if without.models != knowing.models:
        raise CantCompare(
            f"the runs used different models: {sorted(without.models)} and {sorted(knowing.models)}"
        )
    if without.sets != knowing.sets:
        raise CantCompare("the runs drafted different cases")
    gained = knowing.right - without.right
    more = f"{abs(gained)} {'more' if gained >= 0 else 'fewer'} right"
    if gained >= MORE_RIGHT:
        return True, f"{more}, at least {MORE_RIGHT} more."
    if gained < 0:
        return False, f"{more}."
    if without.dollars is None or knowing.dollars is None:
        return False, f"{more}, and the cost of a run isn't known, so the cost can't be compared."
    times = knowing.dollars / without.dollars
    if times <= MOST_COST:
        return True, f"{more}, at {times:.2f} times the cost, no more than {MOST_COST}."
    return False, f"{more}, at {times:.2f} times the cost, more than {MOST_COST}."


def _line(label: str, side: Arm) -> str:
    cost = "cost not known" if side.dollars is None else f"about ${side.dollars:.2f}"
    sets = ", ".join(f"{name} {side.right_by_set[name]}" for name in sorted(side.right_by_set))
    return f"{label}: {side.right} of {side.cases} right ({sets}), {cost}"


def main(argv: Sequence[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m evals.knowledge_bar <without.json> <with.json>", file=sys.stderr)
        return 2
    try:
        without = arm(json.loads(Path(argv[0]).read_text()), False, argv[0])
        knowing = arm(json.loads(Path(argv[1]).read_text()), True, argv[1])
        passed, why = verdict(without, knowing)
    except CantCompare as cant:
        print(f"Can't compare: {cant}.", file=sys.stderr)
        return 2
    print(f"Models: {', '.join(sorted(without.models))}")
    print(_line("Without the knowledge tools", without))
    print(_line("With the knowledge tools", knowing))
    print(
        f"Bar (ADR 0060): at least {MORE_RIGHT} more right, or as many right at no more than "
        f"{MOST_COST} times the cost."
    )
    print(f"{'PASS' if passed else 'FAIL'}: {why}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
