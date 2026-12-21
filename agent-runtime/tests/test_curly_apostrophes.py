"""The words a person meets spell an apostrophe curly, as the Portal's own words do
(portal/src/words.test.ts), so a word reads the same wherever it is shown. The Planner's and the
drafter's code-written replies, the capability registry and the activity lines all come from here,
so this reads every string in the package and fails on a straight apostrophe inside a word, as in
can't or n8n's, or closing one, as in the blocks' names.

Code is left out: docstrings and comments, log calls, the API's descriptions (description= and
summary=, a "description" entry, error_response and a constant passed as one) and the pattern of a
regex call. STAYS_STRAIGHT lists the other strings that are not words for a person, each with why: a
prompt or what a tool tells a model, kept as it is so cached answers and evals keep their keys,
words matched against what a person typed or a model wrote, which come straight, and text that
stands for what a person typed. An entry names a constant, function or method (`module::name`) for
every string in it, or one exact string (`module::words`). An entry that no longer matches a
straight string fails, so the list only shrinks."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import agent_runtime

PACKAGE = Path(agent_runtime.__file__).parent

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

PROMPT = "A prompt sent to a model, kept as it is so cached answers and evals keep their keys."
TOOL = "What a tool or a check tells a model, never shown to a person."
TYPED = "Words matched against what a person types, which comes with straight apostrophes."
MODEL = "Words matched against what a model writes, which comes with straight apostrophes."
STANDS_FOR_TYPED = "Stands for what a person typed."
OFFER = (
    "An offer's request, sent as the person's next message as if they typed it, and the task of"
    " the eval cases that cover the offer."
)

QUOTES_TYPED = (
    "Quotes a value or the words a person typed, which the reply repeats as they were typed."
)
CODE_TEXT = "A pattern or a JSON text, not the platform's words."
SCENARIO_WORDS = (
    "Scenario words for a model, which keep their straight quotes with the scenario unit (W10a)."
)

STAYS_STRAIGHT: dict[str, str] = {
    "card_runner.py::_searching": QUOTES_TYPED,
    "contracts.py::card_finished": QUOTES_TYPED,
    "contracts.py::scenario_explain_request": SCENARIO_WORDS,
    "drafting.py::library_text": PROMPT,
    "monitoring/masking.py::KEY_SHAPE_SOURCES": CODE_TEXT,
    "plan_settings.py::settle": TOOL,
    "reading.py::FILLED_IN_FROM": QUOTES_TYPED,
    "reading.py::READ_FROM": QUOTES_TYPED,
    "reading.py::NO_TIME_BUT": QUOTES_TYPED,
    "reading.py::NOT_A_RUN_TIME": QUOTES_TYPED,
    "reading.py::NOT_EXACT": QUOTES_TYPED,
    "reading.py::NOT_HELD": QUOTES_TYPED,
    "reading.py::NO_DAYS": QUOTES_TYPED,
    "reading.py::render_search": QUOTES_TYPED,
    "reading.py::_clash_notes": QUOTES_TYPED,
    "scenario_explaining.py::*": SCENARIO_WORDS,
    "scenario_writing.py::*": SCENARIO_WORDS,
    "workflow_plan.py::_KEY": CODE_TEXT,
    "workflow_plan.py::_NAME": CODE_TEXT,
    "workflow_plan.py::_locator": TOOL,
    "workflow_plan.py::_locator_fits": TOOL,
    "workflow_plan.py::_Walk.bad": TOOL,
    "workflow_plan.py::EXPRESSION_WORDS": TOOL,
    "abilities.py::RUN_PLACES": TYPED,
    "abilities.py::WHERE_WORDS": TYPED,
    "abilities.py::PERSONS": TYPED,
    "abilities.py::commands_a_change": TYPED,
    "abilities.py::_lead_in": TYPED,
    "abilities.py::WEEKLY_BUGS": OFFER,
    "answers.py::ANSWER_SYSTEM": PROMPT,
    "answers.py::WATCH_WORDS": TYPED,
    "card_runner.py::_AgentRun.go": PROMPT,
    "card_runner.py::_refused_day": TOOL,
    "connections.py::RULES": TOOL,
    "connections.py::_computed": TOOL,
    "contracts.py::OWN_WORK_TASK": STANDS_FOR_TYPED,
    "drafter_knowledge.py::N8nMcp.call": TOOL,
    "drafting.py::DRAFT_SYSTEM": PROMPT,
    "drafting.py::CHOOSE_SYSTEM": PROMPT,
    "explain_wording.py::SYSTEM": PROMPT,
    "explain_wording.py::FUNCTION_WORDS": MODEL,
    "explain_wording.py::KIND_WORDS": MODEL,
    "explain_wording.py::_negated": MODEL,
    "fixing/coordinator.py::BRIEFING": PROMPT,
    "fixing/coordinator.py::DRAFT_BRIEFING": PROMPT,
    "fixing/coordinator.py::_ONE_AT_A_TIME": TOOL,
    "fixing/coordinator.py::_not_done": TOOL,
    "fixing/coordinator.py::_Fix._hand_in": TOOL,
    "fixing/coordinator.py::_Fix._parse": TOOL,
    "fixing/coordinator.py::_Fix._refusal": TOOL,
    "fixing/drafter.py::BRIEFING": PROMPT,
    "fixing/drafter.py::fix_ask": PROMPT,
    "fixing/drafter.py::read_changes": TOOL,
    "fixing/drafter.py::refine_ask": PROMPT,
    "fixing/ledger.py::Ledger.done_needs": TOOL,
    "free_reply.py::NAMED_NO_ABILITY": PROMPT,
    "free_reply.py::ASKS_HOW": PROMPT,
    "free_reply.py::CATCH_ALL": PROMPT,
    "free_reply.py::NOT_IN_THE_FACTS": PROMPT,
    "free_reply.py::SYSTEM": PROMPT,
    "free_reply.py::APPROVER": PROMPT,
    "free_reply.py::_registry_note": PROMPT,
    "free_reply.py::_found_in": PROMPT,
    "free_reply.py::reply_messages": PROMPT,
    "how_to.py::HOW_TO": PROMPT,
    "newest.py::ASKS_ONLY": TYPED,
    "planner_led.py::APPROVER": PROMPT,
    "planner_led.py::GUARD_WORDS": PROMPT,
    "planner_led.py::SAID_BEFORE": PROMPT,
    "planner_led.py::BRIEFING_RULES": PROMPT,
    "planner_led.py::person_part": PROMPT,
    "planner_led.py::APPROVER_CANT": TOOL,
    "planner_led.py::NOT_COMPOSED": TOOL,
    "planner_led.py::JOIN_EXAMPLE": PROMPT,
    "planner_led.py::JOIN_EXAMPLES_WITH_THE_TASK": PROMPT,
    "planner_led.py::act_on": TOOL,
    "planner_led.py::_already_held": TOOL,
    "planner_led.py::_not_found": TOOL,
    "planner_led.py::_schedule_of": TOOL,
    "planner_led.py::_set_up": TOOL,
    "questions.py::QUESTION_SYSTEM": PROMPT,
    "questions.py::workflows_rule": PROMPT,
    "reading.py::NAMED_AFTER": TYPED,
    "reading.py::FILLER": TYPED,
    "reading.py::NEGATIONS": TYPED,
    "reading.py::ME_WORDS": TYPED,
    "reading.py::RUN_TALK": TYPED,
    "reading.py::HELD_WORDS": TYPED,
    "reading.py::SCHEDULE_VOCAB": TYPED,
    "reading.py::NOT_WORDS": TYPED,
    "reading.py::A_PERSON_IS": TYPED,
    "reading.py::_turns": TYPED,
    "reading.py::_a_schedule_word": TYPED,
    "reading.py::_day_like": TYPED,
    "removals.py::SAYS_NOTHING": TYPED,
    "reply_guard.py::ENGLISH": MODEL,
    "reply_guard.py::ALWAYS_CAPITAL": MODEL,
    "reply_verifier.py::VERIFY_SYSTEM": PROMPT,
    "scenario_explaining.py::SYSTEM": PROMPT,
    "scenario_writing.py::SYSTEM": PROMPT,
    "troubleshooting.py::SYSTEM": PROMPT,
    "troubleshooting.py::cause_messages": PROMPT,
    "workflow_drafter.py::_THREE_TOOLS": PROMPT,
    "workflow_drafter.py::_SIX_TOOLS": PROMPT,
    "workflow_drafter.py::_RULES": PROMPT,
    "workflow_drafter.py::_KNOWLEDGE": PROMPT,
    "workflow_drafter.py::person_part": PROMPT,
    "workflow_drafter.py::SearchTemplates.looked_up": TOOL,
    "workflow_drafter.py::GetTemplate.looked_up": TOOL,
    "workflow_drafter.py::GetNode.looked_up": TOOL,
    "workflow_drafter.py::Draft.answer": TOOL,
    "workflow_drafter.py::check_plan": TOOL,
    "workflow_plan.py::CANT_RUN": TOOL,
    "workflow_plan.py::check_block": TOOL,
    "workflow_plan.py::refused_type": TOOL,
    "workflow_plan.py::_setting_only": TOOL,
    "workflow_plan.py::_held": TOOL,
    "workflow_plan.py::_names": TOOL,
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
    assert len(found) > 50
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
        'the block "x"',
    ):
        assert straight(words), words
    for words in (
        "I can’t do this yet.",
        "the blocks’ names",
        "Type 'yes' to go on",
        "'Read releases': GitHub answered 404",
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
