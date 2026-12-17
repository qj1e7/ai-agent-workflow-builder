"""The words a person meets spell an apostrophe curly, as the Portal's own words do
(portal/src/words.test.ts), so a word reads the same wherever it is shown. Every string in the
package can reach a person, through a card, a check line, a risk note, a refusal, a Teams message,
an activity summary or a run's history, so this reads them all and fails on a straight apostrophe
inside a word, as in can't or n8n's, or closing one, as in other runs' files. Migrations are left
out, which are history.

Code is left out: docstrings and comments, log calls, the API's descriptions (description= and
summary=, a "description" entry, error_response and a constant passed as one) and the pattern of a
regex call. STAYS_STRAIGHT lists the other strings that are not the platform's words, each with why.
An entry names a constant, function or method (`module::name`) for every string in it, or one exact
string (`module::words`). An entry that no longer matches a straight string fails, so the list only
shrinks."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import platform_api

PACKAGE = Path(platform_api.__file__).parent

INSIDE = re.compile(r"[A-Za-z0-9}]'[A-Za-z]")
"""A letter, digit or placeholder, then an apostrophe and a letter: can't, n8n's, {name}'s."""
CLOSING = re.compile(r"[A-Za-z]s'(?!\w)")
OPENING = re.compile(r"(?<![\w'])'(?=\S)")
"""A quote that opens a quoted word, as in 'Read releases', whose closing quote is not a word's."""
QUOTED = re.compile(
    r'(?<![\w"\\=])"(?=[^\s"])[^"\n]*[^\s"]"(?![\w"])|(?<![\w"\\=])"[^\s"]"(?![\w"])'
)
"""A straight double quote pair around a name, as in "Edit Fields" failed: “Edit Fields” is the
platform's spelling. A pair stuck to a word, as in key="x", is code."""
LOGGERS = frozenset({"log", "logger"})
REGEX_CALLS = frozenset(
    {"compile", "match", "fullmatch", "search", "sub", "subn", "findall", "finditer", "split"}
)
DESCRIBES = frozenset({"description", "summary"})
DESCRIBED_BY = frozenset({"error_response"})
"""platform_api.wire.error_response, which makes an API response's description."""

MATCHED = "Matched against words that come with either apostrophe; the curly one sits beside it."
STANDS_FOR_TYPED = "Stands for what a person typed, which the reply quotes as it was typed."
N8N_SAID = "Stands for n8n's own words, which the platform quotes as n8n sent them."
LOGGED = "Goes only into a log line, and log lines stay as they are."
N8N_NAME = (
    "A name n8n holds: each of the platform's keys is named so in n8n's credential list and in"
    " every workflow that uses it, as a block's name is."
)

SQL = "SQL: a quoted identifier."
JSON_TEXT = "A JSON or JavaScript text, not the platform's words."
REGEX = "A pattern, matched against code."
TYPED_TITLE = (
    "Quotes a ticket title or a typed value, which the platform repeats as it was typed and"
    " compares with the write."
)

STAYS_STRAIGHT: dict[str, str] = {
    "builder/card_store.py::CardLibrary.agents_of": SQL,
    "builder/changes.py::_keep_as_draft": SQL,
    "builder/n8n_facts.py::_PLACES": SQL,
    "builder/service.py::Builder._insert_agent_use_case": SQL,
    "builder/versions.py::add_version": SQL,
    "builder/versions.py::publish": SQL,
    "contracts/cards_stories.py::card_run_events": TYPED_TITLE,
    "contracts/drafted_stories.py::N8N_SAYS": N8N_SAID,
    "contracts/n8n_access_stories.py::SET_UP_BEFORE": JSON_TEXT,
    "contracts/planner_stories.py::CLASH_ROWS": TYPED_TITLE,
    "contracts/stories.py::APPROVAL_NOTICE": TYPED_TITLE,
    "key_shapes.py::RUNTIME_KEY_SHAPES": REGEX,
    "n8n_catalogue.py::dump": JSON_TEXT,
    "orchestration/google_key.py::private_key": JSON_TEXT,
    "orchestration/ask_number.py::_QUOTED": REGEX,
    "orchestration/jira_tickets.py::scoped": "JQL, Jira's query language.",
    "orchestration/missing_fields.py::_STRING": REGEX,
    "orchestration/workflow_check.py::_KEY": REGEX,
    "orchestration/workflow_check.py::_NAME": REGEX,
    "orchestration/workflow_check.py::_STRING": REGEX,
    "orchestration/write_actions.py::_ticket_phrase": TYPED_TITLE,
    "orchestration/write_actions.py::intents": TYPED_TITLE,
    "builder/explain.py::_negated": MATCHED,
    "builder/sweep.py::the platform's own record of it": LOGGED,
    "contracts/planner_stories.py::I'll approve it myself": STANDS_FOR_TYPED,
    "orchestration/platform_keys.py::KEYS": N8N_NAME,
    "orchestration/platform_keys.py::_NAMED_BEFORE": N8N_NAME,
    (
        "contracts/settings_stories.py::Zendesk didn’t accept it. n8n said: Couldn't connect with "
        "these settings"
    ): N8N_SAID,
}


def straight(words: str) -> bool:
    """Whether the words hold a straight apostrophe inside a word, or closing one, or a name
    between straight double quotes."""
    if QUOTED.search(words):
        return True
    if INSIDE.search(words):
        return True
    return any(OPENING.search(words, 0, m.start()) is None for m in CLOSING.finditer(words))


def _left_out(tree: ast.Module) -> set[int]:
    """The strings that are code, not words: docstrings, log calls, descriptions and patterns."""
    out: set[int] = set()
    described: set[str] = set()

    def all_in(node: ast.AST) -> None:
        out.update(id(n) for n in ast.walk(node))

    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            out.add(id(node.value))
        elif isinstance(node, ast.keyword) and node.arg in DESCRIBES:
            all_in(node.value)
            if isinstance(node.value, ast.Name):
                described.add(node.value.id)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value in DESCRIBES:
                    all_in(value)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in DESCRIBED_BY:
                all_in(node)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            receiver = node.func.value
            if isinstance(receiver, ast.Name) and receiver.id in LOGGERS:
                all_in(node)
            elif (
                isinstance(receiver, ast.Name)
                and receiver.id == "re"
                and node.func.attr in REGEX_CALLS
                and node.args
            ):
                all_in(node.args[0])
    for statement in tree.body:
        target = (
            statement.targets[0]
            if isinstance(statement, ast.Assign)
            else statement.target
            if isinstance(statement, ast.AnnAssign)
            else None
        )
        if isinstance(target, ast.Name) and target.id in described:
            all_in(statement)
    return out


def _owners(tree: ast.Module) -> dict[int, str]:
    """Each node's owner: the constant, function, method or class it sits in, as `Class.name`."""
    owners: dict[int, str] = {}

    def visit(node: ast.AST, owner: str) -> None:
        for child in ast.iter_child_nodes(node):
            here = owner
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                here = f"{owner}.{child.name}" if owner else child.name
            elif isinstance(child, ast.Assign | ast.AnnAssign) and isinstance(
                node, ast.Module | ast.ClassDef
            ):
                target = child.targets[0] if isinstance(child, ast.Assign) else child.target
                if isinstance(target, ast.Name):
                    here = f"{owner}.{target.id}" if owner else target.id
            owners[id(child)] = here
            visit(child, here)

    visit(tree, "")
    return owners


def _said(node: ast.Constant | ast.JoinedStr) -> str:
    """The words, with an x for each placeholder of an f-string."""
    if isinstance(node, ast.Constant):
        return str(node.value)
    return "".join(str(v.value) if isinstance(v, ast.Constant) else "x" for v in node.values)


def straight_strings(source: str) -> Iterator[tuple[int, str, str]]:
    """Each string of a module that is words and holds a straight apostrophe, with its line, its
    owner and its words."""
    tree = ast.parse(source)
    left_out, owners = _left_out(tree), _owners(tree)
    in_f_strings = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    for node in ast.walk(tree):
        if id(node) in left_out or id(node) in in_f_strings:
            continue
        if isinstance(node, ast.JoinedStr) or (
            isinstance(node, ast.Constant) and isinstance(node.value, str)
        ):
            words = _said(node)
            if straight(words):
                yield node.lineno, owners.get(id(node), ""), words


def modules() -> list[Path]:
    found = [p for p in PACKAGE.rglob("*.py") if "migrations" not in p.parts]
    assert len(found) > 100
    return sorted(found)


def found_straight() -> list[tuple[str, int, str, str]]:
    """Every straight string in the package, as its module, line, owner and words."""
    return [
        (path.relative_to(PACKAGE).as_posix(), line, owner, words)
        for path in modules()
        for line, owner, words in straight_strings(path.read_text(encoding="utf-8"))
    ]


def stays(module: str, owner: str, words: str) -> str | None:
    """The STAYS_STRAIGHT entry that lets the string stay straight, or None."""
    for key in (f"{module}::{words}", f"{module}::{owner}", f"{module}::*"):
        if key in STAYS_STRAIGHT:
            return key
    return None


def test_every_word_a_person_meets_spells_its_apostrophe_curly() -> None:
    straight_words = [
        f"{module}:{line} ({owner}): {words[:100]!r}"
        for module, line, owner, words in found_straight()
        if stays(module, owner, words) is None
    ]
    assert straight_words == [], "Spell the apostrophe ’, or list why it is code in STAYS_STRAIGHT"


def test_stays_straight_names_only_strings_that_are_still_straight() -> None:
    used = {stays(m, o, w) for m, _, o, w in found_straight()}
    assert sorted(STAYS_STRAIGHT.keys() - used) == []


def test_the_check_catches_the_shapes_it_names() -> None:
    for words in (
        "I can't do this yet.",
        "n8n's own blocks",
        "{name}'s key",
        "other runs' files",
        "Type 'yes', then the team's list",
        '"Edit Fields" failed in n8n: x',
        'Needs a fix: "Code in JavaScript" uses a block.',
        'the block "x"',
    ):
        assert straight(words), words
    for words in (
        "I can’t do this yet.",
        "the blocks’ names",
        "Type 'yes' to go on",
        "'Read releases': GitHub couldn’t find that repository, or its key can’t see it",
        "SELECT to_regclass('orchestration.runs')",
        "this.restrictFileAccessTo = '~/.n8n-files';",
        "“Edit Fields” failed in n8n: x",
        'Bearer error="invalid_token"',
    ):
        assert not straight(words), words


def test_the_check_leaves_out_code() -> None:
    source = '''
"""A module's docstring."""
import re
NAMES = "described's words"
SHOWN = "It can't run."
log.info("can't log")
CANT = re.compile(r"can't|cannot", re.I)
def f(x: str) -> str:
    """A function's docstring."""
    model = Field(description="the API's words", alias="it's")
    other = Field(description=NAMES)
    responses = {404: {"description": "It isn't there"}, 409: error_response("It's taken")}
    return f"{x}'s list"
'''
    found = {(owner, words) for _, owner, words in straight_strings(source)}
    assert found == {("SHOWN", "It can't run."), ("f", "it's"), ("f", "x's list")}
