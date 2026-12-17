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
    "one-time check",
    "Set-up approval",
    "Every write waits",
    "Turn back on",
    "Flags to accept",
    "can't write without approval",
    "Only our blocks",
    "through the sandbox",
    "sandbox",
    "practice run",
    "practice case",
    "practice system",
    "test run",
    "Do now",
    "a maintainer",
)
"""Matched in any case, so a sentence that says "a set-up approval" counts. "Do now", from
W10e, is the step that changes a live workflow: it is a sandbox copy, in every sentence and on
every button (principle 7). The app has no maintainer role, so a message names an Admin (17 Dec
2026)."""
LABELS = ("Ask for approval", "In n8n", "Summary")
"""Matched as written: the block's old name. A sentence may still ask for approval."""
PLUMBING = ("Tell flow",)
"""Internal names a person never meets (W16d). Matched in any case. A Tell's run line says
"Teams isn’t connected" instead."""

LEGACY = "legacy_words.py"
"""The one module that keeps the old words saved notes and rows still hold, so code can read them
back (ADR 0066 changes what is written, never what is already saved). Nothing says them to a
person."""

NOT_OURS: dict[str, set[str]] = {
    "practice_jira/http.py": {"Summary"},
    "practice_jira/createmeta_samples/cloud/fields-task.200.json": {"Summary"},
    "practice_jira/createmeta_samples/datacenter/fields-task.200.json": {"Summary"},
    "orchestration/live_check_words.py": {"Summary"},
    "orchestration/node_risks.json": {"Summary"},
}
"""Words a module says because another system does. The practice Jira copies Jira's REST answers,
and "Summary" is the name of Jira's own field there, in the error it gives for a long one and in
the recorded create metadata. The live check names that same Jira field the way Jira does. The risk
labels name n8n's operations by its own values, such as Salesforce's getSummary. The
Portal's tab called Summary is what ADR 0066 retired."""

STILL_HERE: dict[str, set[str]] = {}


def plain(words: str) -> str:
    return re.sub(r"\s+", " ", words.replace("’", "'"))


def retired_in(words: str) -> set[str]:
    said = plain(words)
    retired = {p for p in (*RETIRED, *PLUMBING) if p.lower() in said.lower()}
    return retired | {p for p in LABELS if p in said}


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        for statement in body if isinstance(body, list) else []:
            if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
                found.add(id(statement.value))
    return found


LOG_CALLS = {"debug", "info", "warning", "error", "exception", "critical"}
SQL = re.compile(r"\s*(select|insert|update|delete|with|alter|create|drop)\b", re.IGNORECASE)


def _is_shown(node: ast.Constant, parent: ast.AST | None) -> bool:
    """Whether a string is words a person meets, as the Portal's retiredWords test reads them
    (ADR 0066, point 7). Left out, because a person never meets them:

    - a log line, the first argument of `log.info(...)` and its kin: the team reads those, and they
      keep the name of the n8n they came from, "sandbox n8n";
    - an SQL statement, whose column names are the database's, and a migration is history;
    - a single word that is not capitalised, or has a `_`, `-`, `.`, `:`, digit or second capital in
      it: an identifier, a class name, a state value, a column, a key;
    - a path or address (starts with `/` or `http`), a command (starts with `python `), and a
      line that names a setting such as SANDBOX_EDITOR_URL: a start-up error for whoever runs the
      platform, and the setting's name is fixed (ADR 0066 changes no setting);
    Everything else is read, so a description, an error, a card line or a summary is checked."""
    said = str(node.value).strip()
    if (
        isinstance(parent, ast.Call)
        and isinstance(parent.func, ast.Attribute)
        and parent.func.attr in LOG_CALLS
    ):
        return False
    if SQL.match(said) or said.startswith(("/", "http")):
        return False
    if said.startswith("python ") or re.search(r"\b[A-Z]{2,}_[A-Z_]+\b", said):
        return False
    return bool(re.search(r"\s", said)) or bool(re.fullmatch(r"[A-Z][a-z]*", said))


def _module_strings(path: Path) -> Iterator[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = _docstrings(tree)
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docs
            and _is_shown(node, parents.get(id(node)))
        ):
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
        if p.suffix in (".py", ".json") and "migrations" not in p.parts and p.name != LEGACY
    ]
    assert len(files) > 100
    said: dict[str, set[str]] = {}
    for path in sorted(files):
        found = {phrase for words in strings(path) for phrase in retired_in(words)}
        found -= NOT_OURS.get(path.relative_to(PACKAGE).as_posix(), set())
        if found:
            said[path.relative_to(PACKAGE).as_posix()] = found
    return said


def test_no_module_says_a_retired_phrase_that_still_here_does_not_list() -> None:
    said = what_the_package_says()
    unlisted = [
        f"{path} says {phrase!r}, a retired phrase. Use today's words."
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
        ("Send for approval", None),
        ("Edit it in the sandbox.", "sandbox"),
        ("Start a Test run", "test run"),
        ("Do now", "Do now"),
        ("Waiting for the set-up approval.", "Set-up approval"),
        ("Bob approved the one-time check", "one-time check"),
        ("Every write waits for an Approver.", "Every write waits"),
        ("Ask for approval", "Ask for approval"),
        ("Turn back on", "Turn back on"),
        ("Flags to accept", "Flags to accept"),
        ("This workflow can’t write without approval.", "can't write without approval"),
        ("Only our blocks may write.", "Only our blocks"),
        ("the Tell flow answered 502", "Tell flow"),
    ):
        assert retired_in(words) == ({found} if found else set()), words
    for words in (
        "Deploy to live",
        "Ask an Approver",
        "It will ask for approval before it writes.",
        "Turn it back on",
        "Waiting for approval",
    ):
        assert retired_in(words) == set(), words
