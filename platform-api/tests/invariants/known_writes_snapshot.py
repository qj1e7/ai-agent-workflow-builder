"""The answers the deploy record's readers give for every workflow document the safety checker's and
the grader's tests read, taken before ADR 0055's amendment of 6 Dec 2026 ("what counts as no
write", test 4). That amendment changes only what the grader holds strict, so these answers must
stay as they were.

Take the snapshot again, from platform-api, only for a change whose ADR says these answers change:

    uv run python -m tests.invariants.known_writes_snapshot

It runs the test sets below, keeps each document the checker parses, and writes each with its
answers.
"""

import copy
import gzip
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Final, cast

import pytest

from platform_api.builder.workflow_report import SetUp, Team, workflow_report
from platform_api.orchestration import workflow_check
from platform_api.orchestration.ask_steps import guarded_by_asks
from platform_api.orchestration.workflow_check import (
    KnownOptions,
    asked_before_writes,
    skipped_in_tests,
    unpinned_for_tests,
)

SNAPSHOT: Final = Path(__file__).with_name("known_writes_snapshot.json.gz")
FEWEST: Final = 500
"""The snapshot held 573 documents on 16 Dec 2026. Fewer than this means the test sets didn't
run as they should, so the snapshot isn't written and test 4 fails."""
TEST_SETS: Final = (
    "tests/test_workflow_check.py",
    "tests/test_scenario_grades.py",
    "tests/test_scenarios.py",
)
TEAM: Final = Team(
    "wfErrorReporter01",
    "Asia/Singapore",
    KnownOptions(frozenset(), {}, {}),
    tell_flow=True,
)
NEW_NOTES: Final = frozenset({"not_checked_in_practice"})
"""The risk note the amendment adds. The report may gain it, and nothing else."""
LATER_FIELDS: Final = frozenset({"when", "keys_not_checked"})
"""Report fields added after the snapshot, which say nothing of the writes it guards: I2's When
row for the Approver's page, and the steps whose key the platform can't check, which only
informs."""
EVERY_TIME: Final = {"because": None, "asks": "every_time"}

type Answers = dict[str, Any]


def _plain(value: object) -> object:
    if isinstance(value, frozenset | set):
        return sorted(cast(set[Any], value), key=str)
    raise TypeError(type(value).__name__)


def _asked(read: Any) -> object:
    try:
        found = read()
    except workflow_check.Unreadable as unreadable:
        return {"unreadable": str(unreadable)}
    if is_dataclass(found):
        return asdict(cast(Any, found))
    if isinstance(found, tuple | list):
        return [asdict(cast(Any, item)) if is_dataclass(item) else item for item in found]
    return found


def _report(document: Mapping[str, Any]) -> object:
    found = _asked(lambda: workflow_report(SetUp("n8n", document, {}), TEAM))
    if isinstance(found, dict):
        for later in LATER_FIELDS:
            found.pop(later, None)
        # The Site code filled in on a Confluence block (ADR 0071). None of the snapshot's documents
        # has one, so only an empty answer is left out, and any other fails test 4.
        if not found.get("set_for_you"):
            found.pop("set_for_you", None)
    if isinstance(found, dict) and "flags" in found:
        flags = cast(list[dict[str, Any]], found["flags"])
        found["flags"] = [flag for flag in flags if flag["rule"] not in NEW_NOTES]
    return found


def _without_every_time(found: Answers) -> Answers:
    """Each step and each approval also says when it asks (ADR 0070, section 5), which the snapshot
    is older than. None of its documents has a number, so each must say every time: only that
    answer is left out, and any other fails test 4."""
    steps = found["guarded_by_asks"] if isinstance(found["guarded_by_asks"], list) else []
    for step in cast(list[Answers], steps):
        if step.get("when") == EVERY_TIME:
            del step["when"]
    for approval in found["workflow_report"].get("approves", []):
        if approval["decides"].get("when") == {"asks": EVERY_TIME, "alike": True}:
            del approval["decides"]["when"]
    return found


def answers(document: Mapping[str, Any]) -> Answers:
    """What each reader the amendment leaves alone says of the document, as plain JSON."""
    found = {
        "asked_before_writes": _asked(lambda: asked_before_writes(document)),
        "guarded_by_asks": _asked(lambda: guarded_by_asks(document)),
        "unpinned_for_tests": _asked(lambda: unpinned_for_tests(document)),
        "skipped_in_tests": _asked(lambda: skipped_in_tests(document)),
        "workflow_report": _report(document),
    }
    return _without_every_time(json.loads(json.dumps(found, default=_plain)))


def digest(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()


def load() -> list[tuple[dict[str, Any], Answers]]:
    with gzip.open(SNAPSHOT, "rt", encoding="utf-8") as kept:
        entries = cast(list[dict[str, Any]], json.load(kept))
    return [(entry["document"], entry["answers"]) for entry in entries]


class _Collect:
    """Keeps each document the checker parses while the test sets run."""

    def __init__(self) -> None:
        self.seen: dict[str, dict[str, Any]] = {}
        self._parse = workflow_check.parse

    def pytest_configure(self) -> None:
        def parse(document: Mapping[str, Any]) -> workflow_check.N8nDocument:
            try:
                kept = json.loads(json.dumps(copy.deepcopy(dict(document))))
            except TypeError, ValueError:
                kept = None
            if isinstance(kept, dict):
                self.seen.setdefault(digest(cast(dict[str, Any], kept)), kept)
            return self._parse(document)

        workflow_check.parse = parse

    def pytest_unconfigure(self) -> None:
        workflow_check.parse = self._parse


def main(argv: Sequence[str]) -> int:
    collect = _Collect()
    code = pytest.main(["-q", "-p", "no:cacheprovider", *TEST_SETS, *argv], plugins=[collect])
    if code != 0:
        return int(code)
    entries = [
        {"document": document, "answers": answers(document)}
        for _, document in sorted(collect.seen.items())
    ]
    if len(entries) < FEWEST:
        # An empty or partial snapshot would leave test 4 checking little or nothing, as on
        # 16 Dec 2026, when one held no documents and the test passed with no cases.
        print(f"Only {len(entries)} documents were seen, fewer than {FEWEST}. Nothing was written.")
        return 1
    written = json.dumps(entries, sort_keys=True, ensure_ascii=False).encode()
    with SNAPSHOT.open("wb") as file, gzip.GzipFile(fileobj=file, mode="wb", mtime=0) as out:
        out.write(written)
    print(f"{len(entries)} documents kept in {SNAPSHOT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
