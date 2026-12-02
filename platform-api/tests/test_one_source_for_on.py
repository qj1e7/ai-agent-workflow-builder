"""Whether a workflow is on has one source, its lifecycle (ADR 0058, decision 5). The scan reads
platform-api's code: Python reads the paused and changed outside columns only through
lifecycle_of, and SQL that asks whether a workflow is paused also asks whether it was changed
outside. So a workflow the drift check turned off is never taken for one that is on, by Run now,
its schedule, the Planner's facts or any check added later."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Final

import platform_api

ROOT: Final = Path(platform_api.__file__).parent
COLUMNS: Final = frozenset({"paused_at", "paused_by", "changed_outside_at", "changed_outside"})
LIFECYCLE: Final = "builder/lifecycle.py"
ASKS_PAUSED: Final = re.compile(r"\bpaused_at\s+IS\s+(NOT\s+)?NULL", re.IGNORECASE)
STAFF_ACCESS: Final = frozenset({"builder/n8n_holds.py"})
"""Staff access to the platform's n8n, which step S6b deletes with its checks."""


def _modules() -> Iterator[tuple[str, ast.Module]]:
    for path in sorted(ROOT.rglob("*.py")):
        name = path.relative_to(ROOT).as_posix()
        if not name.startswith("migrations/") and name not in STAFF_ACCESS:
            yield name, ast.parse(path.read_text(), name)


def test_only_the_lifecycle_reads_whether_a_workflow_is_paused_or_changed_outside():
    reads = {
        f"{name}:{node.lineno}": name
        for name, module in _modules()
        for node in ast.walk(module)
        if isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and node.slice.value in COLUMNS
    }
    assert LIFECYCLE in reads.values(), "the scan reads the code"
    assert [at for at, name in reads.items() if name != LIFECYCLE] == [], "use lifecycle_of"


def test_sql_that_asks_whether_a_workflow_is_paused_asks_whether_it_was_changed_outside():
    asked = {
        f"{name}:{node.lineno}": node.value
        for name, module in _modules()
        for node in ast.walk(module)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and ASKS_PAUSED.search(node.value)
    }
    assert asked, "the scan reads the SQL"
    assert [at for at, sql in asked.items() if "changed_outside_at" not in sql] == []
