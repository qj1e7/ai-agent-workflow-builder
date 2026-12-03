"""ADR 0061 retired these words on 3 Dec 2026, and nothing a person meets may say them once the
deploy gate is built. Every string in the package can reach a person, through a card, a report, a
Teams message, an activity summary, an error, a block's name in n8n or the API's own descriptions,
so this reads them all, in the modules and in the n8n workflows the package ships. Docstrings and
comments are left out, and so are migrations, which are history.

STILL_HERE names each module that still says a retired phrase, with the phrases it says, as found
on 3 Dec 2026 (DEPLOY-GATE-PLAN.md, DG1). The unit that changes a module's words deletes its
phrases here, and the list only shrinks until DG15 empties it. Never add a line: a module that
starts saying a retired phrase fails, and so does a line for words its module no longer says."""

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path

import platform_api

PACKAGE = Path(platform_api.__file__).parent

RETIRED = (
    "Send for approval",
    "one-time check",
    "Set-up approval",
    "Every write waits",
    "Turn back on",
    "Flags to accept",
    "can't write without approval",
    "Only our blocks",
)
"""Matched in any case, so a sentence that says "a set-up approval" counts."""
LABELS = ("Ask for approval",)
"""Matched as written: the block's old name. A sentence may still ask for approval."""

STILL_HERE: dict[str, set[str]] = {
    "builder/changes.py": {"Set-up approval"},
    "builder/changes_http.py": {"Set-up approval"},
    "builder/drafted_views.py": {"one-time check", "Set-up approval"},
    "builder/drafted_workflows_http.py": {"Set-up approval"},
    "builder/explain.py": {"Set-up approval"},
    "builder/fix_http.py": {"Set-up approval"},
    "builder/fixes.py": {"Set-up approval"},
    "builder/home.py": {"Set-up approval"},
    "builder/lifecycle_http.py": {"Ask for approval"},
    "builder/models.py": {"Ask for approval"},
    "builder/n8n_draft.py": {"Every write waits"},
    "builder/workflow_report.py": {"Set-up approval"},
    "contracts/drafted_stories.py": {"Ask for approval"},
    "contracts/lifecycle_stories.py": {"Ask for approval"},
    "contracts/n8n_access_stories.py": {"Ask for approval"},
    "monitoring/fix_events.py": {"Turn back on"},
    "orchestration/http.py": {"Set-up approval"},
    "orchestration/scenarios.py": {"Ask for approval"},
    "orchestration/setup_approvals.py": {"Set-up approval"},
    "orchestration/simulated_calls.py": {"Ask for approval"},
    "orchestration/simulation_gateway.py": {"Ask for approval"},
    "orchestration/workflow_check.py": {"Every write waits", "Ask for approval"},
    "orchestration/workflows/run.n8n.json": {"Ask for approval"},
}


def plain(words: str) -> str:
    return re.sub(r"\s+", " ", words.replace("’", "'"))


def retired_in(words: str) -> set[str]:
    said = plain(words)
    return {p for p in RETIRED if p.lower() in said.lower()} | {p for p in LABELS if p in said}


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        for statement in body if isinstance(body, list) else []:
            if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
                found.add(id(statement.value))
    return found


def _module_strings(path: Path) -> Iterator[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.value


def _json_strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _json_strings(key)
            yield from _json_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _json_strings(item)


def strings(path: Path) -> Iterator[str]:
    if path.suffix == ".py":
        yield from _module_strings(path)
    else:
        yield from _json_strings(json.loads(path.read_text(encoding="utf-8")))


def what_the_package_says() -> dict[str, set[str]]:
    files = [
        p
        for p in PACKAGE.rglob("*")
        if p.suffix in (".py", ".json") and "migrations" not in p.parts
    ]
    assert len(files) > 100
    said: dict[str, set[str]] = {}
    for path in sorted(files):
        found = {phrase for words in strings(path) for phrase in retired_in(words)}
        if found:
            said[path.relative_to(PACKAGE).as_posix()] = found
    return said


def test_no_module_says_a_retired_phrase_that_still_here_does_not_list() -> None:
    said = what_the_package_says()
    unlisted = [
        f"{path} says {phrase!r}, which ADR 0061 retired. Use today's words."
        for path, phrases in said.items()
        for phrase in sorted(phrases - STILL_HERE.get(path, set()))
    ]
    assert unlisted == []


def test_still_here_lists_only_words_their_module_still_says() -> None:
    said = what_the_package_says()
    cleared = [
        f"{path} no longer says {phrase!r}. Delete it from STILL_HERE."
        for path, phrases in STILL_HERE.items()
        for phrase in sorted(phrases - said.get(path, set()))
    ]
    assert cleared == []


def test_the_check_catches_the_shapes_it_names() -> None:
    for words, found in (
        ("Send for approval", "Send for approval"),
        ("Waiting for the set-up approval.", "Set-up approval"),
        ("Bob approved the one-time check", "one-time check"),
        ("Every write waits for an Approver.", "Every write waits"),
        ("Ask for approval", "Ask for approval"),
        ("Turn back on", "Turn back on"),
        ("Flags to accept", "Flags to accept"),
        ("This workflow can’t write without approval.", "can't write without approval"),
        ("Only our blocks may write.", "Only our blocks"),
        ("Send for\n    approval", "Send for approval"),
    ):
        assert retired_in(words) == {found}, words
    for words in (
        "Deploy to live",
        "Ask an Approver",
        "It will ask for approval before it writes.",
        "Turn it back on",
        "Waiting for approval",
    ):
        assert retired_in(words) == set(), words
