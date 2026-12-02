"""Every code path that writes a workflow in the platform's n8n, and why it may (ADR 0058, point 4).
docs/evidence/2026-12-03-live-change-paths/README.md holds the same table in words.

The scan reads platform-api's code and finds each call that changes a workflow in the platform's
n8n, or which version of it is live, or where it sits: a write method called on the platform's
n8n client, by the names the code gives it, or the helpers in in_n8n.py that wrap them. A new
call fails this test until it is classified here, so a change to a live workflow never reaches
the platform's n8n without a decision.

Stopping and removing (go_off, remove, archive) change no document and are left out: Pause and
Turn off stay instant (decision 5). The client itself, and the modules that reach only the
sandbox n8n through the simulation gateway, are left out too."""

import ast
from pathlib import Path
from typing import Final, Literal

import platform_api

ROOT: Final = Path(platform_api.__file__).parent
WRITES: Final = frozenset(
    {
        "change",
        "write",
        "put_back",
        "publish",
        "go_live",
        "transfer",
        "move",
        "save_draft",
        "save_workflow",
        "keep_keys",
        "keep_settings",
        "create",
        "triggers_live",
    }
)
RECEIVERS: Final = frozenset({"_n8n", "n8n", "drafts", "_switch", "client"})
HELPERS: Final = frozenset({"write_in_n8n", "put_back"})
NOT_THE_PLATFORMS: Final = frozenset(
    {
        "orchestration/n8n.py",
        "orchestration/sandbox.py",
        "orchestration/simulation_gateway.py",
        "orchestration/mock_setup.py",
    }
)
"""The n8n client, and the gateway's side, which reaches only the sandbox n8n (ADR 0054)."""

type Why = Literal["exempt", "yes", "helper", "S6"]
"""exempt: changes nothing an Approver must see (point 4). yes: runs only after an Approver's
yes. helper: classified by its callers. S6: goes in step S6 (the drift check)."""

PATHS: Final[dict[tuple[str, str, str], Why]] = {
    ("bootstrap.py", "_upsert", "place.client.save_workflow"): "exempt",
    ("builder/drafted_workflows.py", "DraftedWorkflows.set_up", "n8n.save_draft"): "yes",
    ("builder/in_n8n.py", "write_in_n8n", "n8n.change"): "helper",
    ("builder/in_n8n.py", "write_in_n8n", "put_back"): "helper",
    ("builder/in_n8n.py", "put_back", "n8n.go_live"): "helper",
    ("builder/made_in_n8n.py", "MadeInN8n._put_right", "self._n8n.change"): "S6",
    ("builder/moves.py", "Moves.move", "self._n8n.save_draft"): "exempt",
    ("builder/moves.py", "Moves.move", "self._n8n.go_live"): "exempt",
    ("builder/moves.py", "Moves.restore", "self._n8n.save_draft"): "exempt",
    ("builder/moves.py", "Moves.restore", "self._n8n.go_live"): "exempt",
    ("builder/n8n_holds.py", "Holding._home_again", "self._n8n.go_live"): "S6",
    ("builder/n8n_holds.py", "Holding._keys_back", "self._n8n.keep_keys"): "S6",
    ("builder/n8n_holds.py", "Holding._live_again", "self._n8n.go_live"): "S6",
    ("builder/n8n_holds.py", "Holding._move", "self._n8n.move"): "S6",
    ("builder/n8n_holds.py", "Holding._move", "self._n8n.triggers_live"): "S6",
    ("builder/n8n_holds.py", "Holding._kept_settings", "self._n8n.keep_settings"): "S6",
    ("builder/service.py", "Builder._put_in_use", "self._n8n.put_back"): "exempt",
    ("builder/service.py", "Builder._put_in_use", "put_back"): "exempt",
    ("builder/service.py", "Builder._bring_back", "self._n8n.save_draft"): "exempt",
    ("builder/service.py", "Builder._schedule_in_n8n", "write_in_n8n"): "exempt",
    ("builder/service.py", "Builder._follow_in_n8n", "self._n8n.go_live"): "exempt",
    ("builder/service.py", "Builder._draft_in_n8n", "n8n.save_draft"): "exempt",
    ("builder/service.py", "Builder.try_beside", "self._n8n.put_back"): "yes",
    ("builder/service.py", "Builder.put_tried_live", "self._n8n.put_back"): "yes",
    ("builder/watchlist.py", "Watchlist._schedule_in_n8n", "write_in_n8n"): "exempt",
    ("builder/watchlist.py", "Watchlist.move_to_n8n", "on.drafts.save_draft"): "exempt",
    ("builder/watchlist.py", "Watchlist.move_to_n8n", "on.drafts.go_live"): "exempt",
}


def platform_writes() -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for path in sorted(ROOT.rglob("*.py")):
        module = path.relative_to(ROOT).as_posix()
        if module in NOT_THE_PLATFORMS:
            continue
        found |= _calls(module, ast.parse(path.read_text()))
    return found


def _calls(module: str, tree: ast.AST) -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()

    def visit(node: ast.AST, inside: tuple[str, ...]) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            inside = (*inside, node.name)
        if isinstance(node, ast.Call):
            called = node.func
            if (
                isinstance(called, ast.Attribute)
                and called.attr in WRITES
                and ast.unparse(called.value).split(".")[-1] in RECEIVERS
            ):
                found.add((module, ".".join(inside), ast.unparse(called)))
            if isinstance(called, ast.Name) and called.id in HELPERS:
                found.add((module, ".".join(inside), called.id))
        for child in ast.iter_child_nodes(node):
            visit(child, inside)

    visit(tree, ())
    return found


def test_every_write_to_the_platform_s_n8n_is_classified():
    found = platform_writes()
    assert found - PATHS.keys() == set(), "a new write to the platform's n8n: classify it here"
    assert PATHS.keys() - found == set(), "a classified write is gone: take it out of the table"


def test_only_an_approver_s_yes_changes_a_live_workflow_through_the_builder():
    """The fix's and the change's way in, and a drafted workflow's set-up, are the only ones that
    need a yes. Each runs after one: the builder's try_beside and put_tried_live only through
    BuilderTries, which only Fix it for me and the change record call, after their approval."""
    assert {key for key, why in PATHS.items() if why == "yes"} == {
        ("builder/drafted_workflows.py", "DraftedWorkflows.set_up", "n8n.save_draft"),
        ("builder/service.py", "Builder.try_beside", "self._n8n.put_back"),
        ("builder/service.py", "Builder.put_tried_live", "self._n8n.put_back"),
    }
    builder = {m for m, call in _all_calls() if call.endswith("._builder.try_beside")}
    tries = {m for m, call in _all_calls() if call.endswith(("._tries.try_beside", ".put_live"))}
    assert builder == {"wiring.py"}, "only BuilderTries reaches the builder's"
    assert tries == {"builder/fixes.py", "builder/changes.py"}


def _all_calls() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path in sorted(ROOT.rglob("*.py")):
        module = path.relative_to(ROOT).as_posix()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                found.add((module, ast.unparse(node.func)))
    return found


def test_the_drift_check_never_keeps_a_change_made_in_n8n_as_a_version():
    """ADR 0058, decision 5: the versions sweep turns a workflow changed outside the platform
    off and marks it, and never adopts the change. No code makes a version published in n8n, or
    one whose settings changed there, and the sweep writes no version."""
    adopted = {"published_in_n8n", "settings_changed_in_n8n"}
    made = {
        (module, ast.unparse(node))
        for module, node in _nodes(ast.Call)
        if isinstance(node.func, ast.Name)
        and node.func.id == "Made"
        and any(isinstance(a, ast.Constant) and a.value in adopted for a in node.args)
    }
    assert made == set(), "a change made in n8n is never kept as a version"
    sweep = (ROOT / "builder/sweep.py").read_text()
    called = {
        ast.unparse(node.func) for node in ast.walk(ast.parse(sweep)) if isinstance(node, ast.Call)
    }
    assert called.isdisjoint({"add_version", "publish"})
    assert "INSERT INTO builder.use_case_versions" not in sweep
    assert {call for call in called if call.startswith("self._n8n.")} == {
        "self._n8n.look",
        "self._n8n.as_run",
        "self._n8n.go_off",
        "self._n8n.error_workflow_id",
        "self._n8n.recorded_error_workflow_id",
    }, "the sweep only reads n8n and turns workflows off"


def _nodes[T: ast.AST](kind: type[T]) -> list[tuple[str, T]]:
    found: list[tuple[str, T]] = []
    for path in sorted(ROOT.rglob("*.py")):
        module = path.relative_to(ROOT).as_posix()
        found.extend(
            (module, n) for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, kind)
        )
    return found
