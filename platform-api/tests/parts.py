"""Splits the suite into parts that CI runs side by side, one job each, by test file.

PLATFORM_TEST_PART=2/4 makes pytest run only the second of four parts. Every job works out the
same parts from the files it collected and the seconds each file took in a past CI run, kept in
part_durations.json. A file with no recorded time counts as a typical one, so a new file lands
in some part on its own.

    python -m tests.parts check 4         every test runs in exactly one of four parts
    python -m tests.parts durations LOG   records each file's seconds from CI job logs
"""

import json
import os
import re
import statistics
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime
from pathlib import Path

import pytest

DURATIONS_FILE = Path(__file__).with_name("part_durations.json")
ENV = "PLATFORM_TEST_PART"


def parse_part(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)/(\d+)", value)
    if not match or not 1 <= int(match[1]) <= int(match[2]):
        raise ValueError(f"{ENV} must read as part/count, such as 2/4, not {value!r}")
    return int(match[1]), int(match[2])


def assign(files: Iterable[str], durations: dict[str, float], count: int) -> list[list[str]]:
    typical = statistics.median(durations.values()) if durations else 1.0
    seconds = {file: durations.get(file, typical) for file in files}
    loads = [0.0] * count
    parts: list[list[str]] = [[] for _ in range(count)]
    for file in sorted(seconds, key=lambda f: (-seconds[f], f)):
        lightest = loads.index(min(loads))
        loads[lightest] += seconds[file]
        parts[lightest].append(file)
    return [sorted(part) for part in parts]


def keep_this_part(config: pytest.Config, items: list[pytest.Item]) -> None:
    value = os.environ.get(ENV)
    if not value:
        return
    number, count = parse_part(value)
    durations = json.loads(DURATIONS_FILE.read_text())
    mine = set(assign({_file(item) for item in items}, durations, count)[number - 1])
    config.hook.pytest_deselected(items=[item for item in items if _file(item) not in mine])
    items[:] = [item for item in items if _file(item) in mine]


def _file(item: pytest.Item) -> str:
    return item.nodeid.split("::")[0]


def _collect(part: str | None, *args: str) -> list[str]:
    env = {key: value for key, value in os.environ.items() if key != ENV}
    if part:
        env[ENV] = part
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *args],
        env=env,
        capture_output=True,
        text=True,
    )
    if run.returncode not in (pytest.ExitCode.OK, pytest.ExitCode.NO_TESTS_COLLECTED):
        sys.exit(f"collecting {part or 'the whole suite'} failed:\n{run.stdout}{run.stderr}")
    # A parameter's id may hold a key or a time made at collection, so it differs between runs.
    return [line.split("[")[0] for line in run.stdout.splitlines() if "::" in line]


def check(count: int) -> int:
    whole = Counter(_collect(None))
    split = Counter(test for n in range(1, count + 1) for test in _collect(f"{n}/{count}"))
    missing = sorted(whole - split)
    twice = sorted(split - whole)
    for test in missing:
        print(f"in no part: {test}")
    for test in twice:
        print(f"in more than one part: {test}")
    if not _collect(None, "-m", "cosmos"):
        print("no Cosmos DB test was collected, so no part would show the emulator works")
        return 1
    print(f"{sum(whole.values())} tests, {count} parts, {len(missing)} missing, {len(twice)} twice")
    return 1 if missing or twice else 0


def durations_from_logs(logs: Sequence[Path]) -> dict[str, float]:
    """Reads raw GitHub job logs, where each line starts with its time. pytest prints a file's
    name, then a dot per test, and starts a new line when the file ends or the line is full.
    Only a log's last pytest session counts, the suite or a part of it."""
    runs: list[dict[str, float]] = []
    for log in logs:
        seconds: dict[str, float] = {}
        file, last = "", datetime.min
        for line in log.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            stamp, _, text = line.lstrip("﻿").partition(" ")
            if re.match(r"collected \d+ items", text):
                seconds, file, last = {}, "", datetime.fromisoformat(stamp[:26])
                continue
            if started := re.match(r"(tests/\S+\.py) [.sxFE]", text):
                file = started[1]
            elif not (file and re.match(r"[.sxFE]+\s+\[", text)):
                continue
            now = datetime.fromisoformat(stamp[:26])
            seconds[file] = seconds.get(file, 0.0) + (now - last).total_seconds()
            last = now
        runs.append(seconds)
    files = sorted(set().union(*runs))
    return {f: round(statistics.mean(r[f] for r in runs if f in r), 1) for f in files}


if __name__ == "__main__":
    command, *rest = sys.argv[1:] or ["help"]
    if command == "check" and len(rest) == 1:
        sys.exit(check(int(rest[0])))
    if command == "durations" and rest:
        recorded = durations_from_logs([Path(log) for log in rest])
        DURATIONS_FILE.write_text(json.dumps(recorded, indent=1, sort_keys=True) + "\n")
        print(f"{len(recorded)} files, {sum(recorded.values()) / 60:.1f} minutes")
        sys.exit(0)
    sys.exit(__doc__)
