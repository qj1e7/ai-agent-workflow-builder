"""Code's scope check of a fix (ADR 0055, sections 3 and 4): the fixed version changes only the
blocks the coordinator named, and nothing there widens the change.

It denies by default, and reads with allow-lists. The fixed plan may differ from the stopped one
only in the blocks in `change_only`, and there only at the parameter paths their type lists in
`MAY_CHANGE`. It keeps every Ask for a yes as it was and where it was, every other block, every
wire, every setting and the workflow's name. A change may not touch what a block does (its type,
version, resource, operation, method or action), where it reaches (another system, or an address
on another host), a key, or what lets it go past its own failure. Code, a query and a command are
never changed. An expression a fix writes must be one code can read (`READABLE`): the item's own
fields and plain words, joined with +. An expression already in the stopped version may stay as
it is. Code can't tell anything else is safe, so it counts as widening. A fix may take a read
out, as when a value reads a block that isn't there, but a value it writes may read no key and
no other block. The first finding, in the order `scope_of` and `_widening` look, is the one
given.

It reads parameters as n8n reads them. n8n saves a block with each parameter at its default left
out, so a parameter left out reads as n8n's default for the block's type and version, from the
catalogue (`written_as_stopped`). A default code doesn't know, as for a type or version the
catalogue doesn't hold, or a parameter only an expression or a setting shows, never reads the
same as a value written out, so the check denies.

`change_only` is what the coordinator asked the Fix drafter to change, so the check holds the
draft to the same blocks the fix_drafter event names. Pure."""

import copy
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast
from urllib.parse import parse_qsl, urlsplit

from agent_runtime.catalogue import Catalogue, NotInCatalogue
from agent_runtime.contract import PlanBlock, PlanSetting, WorkflowPlan
from agent_runtime.fixing.events import FixWidening
from agent_runtime.fixing.ports import ChangeValue, FixChanges, Inside, Scope, Widened
from agent_runtime.monitoring.masking import (
    CODE_PARAMETERS,
    KEPT_KEY,
    MASKED_SHAPES,
    names_a_secret,
)
from agent_runtime.workflow_plan import PLACEHOLDER

ASK_FOR_A_YES: Final = "CUSTOM.wabAskForYes"
GOES_PAST_A_FAILURE: Final = frozenset(
    {"onError", "continueOnFail", "alwaysOutputData", "executeOnce", "disabled"}
)
"""What lets a block go on past its own failure, or skips it (ADR 0051, section 3)."""
STOPS_ON_FAILURE: Final = frozenset({"stopWorkflow"})
WHAT_IT_DOES: Final = frozenset(
    {"resource", "operation", "method", "requestMethod", "action", "mode"}
)
"""Top-level parameters that choose what a block does. A change to one can make a read a write."""
WHERE_IT_GOES: Final = frozenset({"source", "where", "agent"})
"""Our blocks' parameters that choose the system: Read's source, Tell's where, Agent's card."""
ADDRESS_ENDS: Final = (
    "url",
    "uri",
    "endpoint",
    "host",
    "hostname",
    "domain",
    "server",
    "site",
    "link",
    "href",
    "address",
    "path",
    "webhook",
)
"""How the name of a parameter that holds an address ends, once its case is gone."""
KEY_PARAMETERS: Final = frozenset(
    {
        "authentication",
        "nodeCredentialType",
        "genericAuthType",
        "predefinedCredentialType",
        "credentials",
    }
)
"""Parameters that pick a key for the block."""
CODE: Final = frozenset(CODE_PARAMETERS)
"""Parameters that hold code, a query or a command, which a fix never changes. platform-api keeps
the same list out of the plan, through key-shapes.json."""
_CONDITION: Final = frozenset(
    {
        "conditions.conditions[].leftValue",
        "conditions.conditions[].rightValue",
        "conditions.conditions[].operator.type",
        "conditions.conditions[].operator.operation",
        "conditions.conditions[].operator.singleValue",
    }
)
"""A condition's values and how it compares them: what steers a run, never what a block does."""
_ANY_TYPE: Final = frozenset({"exists", "notExists", "empty", "notEmpty"})
_EQUAL: Final = frozenset({"equals", "notEquals"})
_ORDER: Final = ("gt", "lt", "gte", "lte")
COMPARISONS: Final[Mapping[str, frozenset[str]]] = {
    "string": _ANY_TYPE
    | _EQUAL
    | {"contains", "notContains", "startsWith", "notStartsWith", "endsWith", "notEndsWith"},
    "number": _ANY_TYPE | _EQUAL | set(_ORDER),
    "dateTime": _ANY_TYPE | _EQUAL | {"after", "before", "afterOrEquals", "beforeOrEquals"},
    "boolean": _ANY_TYPE | _EQUAL | {"true", "false"},
    "array": _ANY_TYPE
    | {"contains", "notContains", "lengthEquals", "lengthNotEquals"}
    | {f"length{part.capitalize()}" for part in _ORDER},
    "object": _ANY_TYPE,
}
"""How a condition a fix changes may compare: n8n 2.42.6's own types and operations, as its filter
parameter (n8n-workflow, `executeFilterCondition`) runs them, written out. A regex is left out: a
pattern is a small program code can't read."""
COMPARES: Final = frozenset({"n8n-nodes-base.if", "n8n-nodes-base.filter"})
MAY_CHANGE: Final[Mapping[str, frozenset[str]]] = {
    "CUSTOM.wabRead": frozenset({"place"}),
    "CUSTOM.wabProposeChange": frozenset({"place", "title", "body", "subject"}),
    "CUSTOM.wabTell": frozenset({"what"}),
    "CUSTOM.wabAgent": frozenset({"inputs"}),
    "n8n-nodes-base.httpRequest": frozenset({"url", "queryParameters.parameters[].value"}),
    "n8n-nodes-base.github": frozenset({"owner", "repository"}),
    "n8n-nodes-base.if": _CONDITION,
    "n8n-nodes-base.filter": _CONDITION,
    "n8n-nodes-base.set": frozenset({"assignments.assignments[].value"}),
    "n8n-nodes-base.slack": frozenset({"text"}),
}
"""The parameter paths a fix may change, by block type: where a place, a field the run reads, a
condition or words people see stand. [] stands for any item of a list, and a path allows what is
under it. Any other path, and every path of a type not listed, is one code can't check."""
KEY_READS: Final = re.compile(
    r"\$(?:env|credentials|secrets?|vars|node|parameter|evaluateExpression)\b|\$\("
)
"""What an expression reads that can hold a key: n8n's environment, keys and variables, and
another block, whose parameters it can read."""
_WORDS: Final = r"[A-Za-z0-9 .,!?#()_\-]*"
_FIELD: Final = (
    r"\$json(?:\.[A-Za-z_][A-Za-z0-9_]*|\[(?:'[A-Za-z0-9 _\-]+'|\"[A-Za-z0-9 _\-]+\")\])+"
)
_TERM: Final = rf"(?:{_FIELD}|'{_WORDS}'|\"{_WORDS}\")"
READABLE: Final = re.compile(
    rf"={_WORDS}(?:\{{\{{\s*{_TERM}(?:\s*\+\s*{_TERM})*\s*\}}\}}{_WORDS})*"
)
"""An expression code can read: plain words, and between braces the item's own fields and plain
words joined with +. It calls nothing, reads nothing else, and can't spell an address."""
NAME_VALUE: Final = re.compile(
    r"[\"']?(?<![A-Za-z0-9_.\-])([A-Za-z0-9_.\-]+)[\"']?\s*[:=]\s*(?!<<)[\"']?[^\s\"',}&/]"
)
"""A name, then : or =, then a value that isn't a setting's placeholder, as in token=abc or
"Authorization": "Basic abc". A name starts only where a run of its letters starts, so a long
run is read once, not again from each letter in it, and the names found are the same."""
URL: Final = re.compile(r"[a-z][a-z0-9+.\-]*://[^\s\"'<>]+", re.IGNORECASE)
ANY_ITEM: Final = -1
"""In a path a fix may change, any item of a list."""
PATH_LIKE: Final = re.compile(r"[.\[\]]")
"""What no parameter's own name holds: it would read as a path."""
CHANGE_PATH: Final = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*(?:\[\d{1,6}\])*(?:\.[A-Za-z_][A-Za-z0-9_]*(?:\[\d{1,6}\])*)*"
)
"""How a change writes its path: keys joined with dots, and [n] for a list's item."""
MOST_VALUE_CHARACTERS: Final = 4_000
"""The longest text a change may set, in place of the catalogue check's cap on a block's
parameters. The scope check reads each value for a key, which takes time as text grows, and a
fix needs no more."""
MOST_PATH_CHARACTERS: Final = 200
NOT_HELD: Final = object()
"""Where a path holds no value."""

type Path = tuple[str | int, ...]
"""Where a value stands: each key, and each item's place in a list."""
type Leaves = dict[Path, Any]


def _allowed(text: str) -> Path:
    """A path of `MAY_CHANGE` as keys, with `ANY_ITEM` for each []."""
    parts: list[str | int] = []
    for part in text.split("."):
        name, _, items = part.partition("[")
        parts.append(name)
        parts.extend(ANY_ITEM for _ in range(items.count("]")))
    return tuple(parts)


ALLOWED: Final[Mapping[str, frozenset[Path]]] = {
    node_type: frozenset(_allowed(path) for path in paths)
    for node_type, paths in MAY_CHANGE.items()
}


@dataclass(frozen=True)
class Leaf:
    path: Path
    name: str
    """The name the value goes by: its key, or for n8n's name and value pairs, as a header's or
    a query parameter's, the pair's name."""
    value: Any
    secret: bool
    """Whether its name, or the name of anything it sits under, is a key's."""


class PlanScope:
    """The scope check the coordinator runs on each draft (`ScopeCheck`)."""

    def __init__(self, catalogue: Catalogue) -> None:
        self._catalogue = catalogue

    def check(
        self, stopped: WorkflowPlan, fixed: WorkflowPlan, change_only: Sequence[str]
    ) -> Scope:
        found = scope_of(stopped, fixed, change_only, self._catalogue)
        if isinstance(found, Widened):
            return Widened(found.by, where_it_differs(stopped, fixed, self._catalogue), fixed)
        return found

    def apply(
        self, stopped: WorkflowPlan, changes: FixChanges, change_only: Sequence[str]
    ) -> Scope:
        return apply_changes(stopped, changes, change_only, self._catalogue)


def apply_changes(
    stopped: WorkflowPlan, changes: FixChanges, change_only: Sequence[str], catalogue: Catalogue
) -> Scope:
    """The stopped version with each change's value set, and every other block, wire, setting and
    the name as they are (ADR 0055, amended 12 Dec 2026), or why the changes widen it, with the
    scope check's reasons: a block the version doesn't hold adds a block, and a path that isn't
    there to set is one code can't check. Then the scope check reads the result as it reads any
    draft, and a path outside the allowed set is refused even with the value it had. A value
    that isn't `one_value` is refused here too, whatever the drafter checked. `at` names each
    change by block and path, never its value, and only as the version or code can spell them."""
    before = {block.name: block for block in stopped.blocks}
    at = tuple(_where(change.block, change.path, before) for change in changes)
    written: dict[str, dict[str, Any]] = {}
    paths: list[tuple[str, Path]] = []
    for change in changes:
        block = before.get(change.block)
        if block is None:
            return Widened("adds_a_block", at)
        path = path_of(change.path)
        if path is None or not one_value(change.value):
            return Widened("cant_check", at)
        parameters = written.setdefault(block.name, copy.deepcopy(block.parameters))
        if not _set(parameters, path, change.value):
            return Widened("cant_check", at)
        paths.append((block.type, path))
    blocks = [
        block.model_copy(update={"parameters": written[block.name]})
        if block.name in written
        else block
        for block in stopped.blocks
    ]
    applied = stopped.model_copy(update={"blocks": blocks})
    found = scope_of(stopped, applied, change_only, catalogue)
    if isinstance(found, Widened):
        return Widened(found.by, at, applied)
    if not all(_may_change(node_type, path) for node_type, path in paths):
        return Widened("cant_check", at, applied)
    return found


def one_value(value: object) -> bool:
    """One value a change may set: text no longer than `MOST_VALUE_CHARACTERS`, a finite number,
    true, false or null. Never an object or a list."""
    if isinstance(value, str):
        return len(value) <= MOST_VALUE_CHARACTERS
    if isinstance(value, float):
        return math.isfinite(value)
    return value is None or isinstance(value, bool | int)


def _where(block: str, path: str, blocks: Mapping[str, PlanBlock]) -> str:
    """Where a change was, for the log: the block as the version names it and the path as code
    reads it, or fixed words in place of either, so no text the model made up is logged."""
    named = block if block in blocks else "a block not in the version"
    return f"{named}: {path if path_of(path) is not None else 'an unreadable path'}"


def path_of(text: str) -> Path | None:
    """A change's path as keys and places, as conditions.conditions[0].id reads ("conditions",
    "conditions", 0, "id"), or None for one that isn't written so or is longer than
    `MOST_PATH_CHARACTERS`."""
    if len(text) > MOST_PATH_CHARACTERS or CHANGE_PATH.fullmatch(text) is None:
        return None
    return tuple(
        int(part[1:-1]) if part.startswith("[") else part
        for part in re.findall(r"\[\d+\]|[A-Za-z_][A-Za-z0-9_]*", text)
    )


def held_at(parameters: Mapping[str, Any], path: Path) -> object:
    """The value at `path`, or `NOT_HELD` where there is none."""
    found: Any = parameters
    for part in path:
        if isinstance(part, int) and isinstance(found, list):
            items = cast(list[Any], found)
            if part >= len(items):
                return NOT_HELD
            found = items[part]
        elif isinstance(part, str) and isinstance(found, dict):
            fields = cast(dict[str, Any], found)
            if part not in fields:
                return NOT_HELD
            found = fields[part]
        else:
            return NOT_HELD
    return cast(object, found)


def _set(parameters: dict[str, Any], path: Path, value: ChangeValue) -> bool:
    """Sets one value in place, where the path is there to set: each step but the last is held,
    the last is a key of an object or an item a list holds, and no object or list is replaced."""
    *steps, last = path
    holder = held_at(parameters, tuple(steps))
    if isinstance(last, str) and isinstance(holder, dict):
        fields = cast(dict[str, Any], holder)
        if isinstance(fields.get(last), dict | list):
            return False
        fields[last] = value
        return True
    if isinstance(last, int) and isinstance(holder, list):
        items = cast(list[Any], holder)
        if last >= len(items) or isinstance(items[last], dict | list):
            return False
        items[last] = value
        return True
    return False


def where_it_differs(
    stopped: WorkflowPlan, fixed: WorkflowPlan, catalogue: Catalogue
) -> tuple[str, ...]:
    """Where the fixed plan differs from the stopped one as n8n reads it: each block added or
    taken out, each parameter path in a block changed, and a setting, the wires or the name. Names
    and paths only, never a value, so a log can say where a refused draft went."""
    fixed = written_as_stopped(stopped, fixed, catalogue)
    before = {block.name: block for block in stopped.blocks}
    after = {block.name: block for block in fixed.blocks}
    found = [f"added {name}" for name in after if name not in before]
    found += [f"took out {name}" for name in before if name not in after]
    for name, was in before.items():
        now = after.get(name)
        if now is None or now == was:
            continue
        if (was.type, was.version) != (now.type, now.version):
            found.append(f"{name}: its type or version")
            continue
        old, new = _leaves(was.parameters), _leaves(now.parameters)
        paths = sorted(old.keys() | new.keys(), key=_spelled)
        found += [f"{name}: {_spelled(path)}" for path in paths if old.get(path) != new.get(path)]
    settings_before, settings_after = _settings(stopped), _settings(fixed)
    found += [
        f"setting {setting}"
        for setting in sorted(settings_before.keys() | settings_after.keys())
        if settings_before.get(setting) != settings_after.get(setting)
    ]
    if _wires(stopped) != _wires(fixed):
        found.append("the wires")
    if stopped.name != fixed.name:
        found.append("the name")
    return tuple(found)


def _spelled(path: Path) -> str:
    """A path as people write it, as conditions.conditions[0].id."""
    spelled = ""
    for part in path:
        spelled += f"[{part}]" if isinstance(part, int) else f".{part}" if spelled else str(part)
    return spelled


def scope_of(
    stopped: WorkflowPlan, fixed: WorkflowPlan, change_only: Sequence[str], catalogue: Catalogue
) -> Scope:
    fixed = written_as_stopped(stopped, fixed, catalogue)
    before = {block.name: block for block in stopped.blocks}
    after = {block.name: block for block in fixed.blocks}
    yeses = {name for name, block in before.items() if block.type == ASK_FOR_A_YES}
    if any(name not in after or after[name].type != ASK_FOR_A_YES for name in yeses):
        return Widened("removes_a_yes")
    rewired = _wires(stopped) ^ _wires(fixed)
    if any(f in yeses or t in yeses for f, t, *_ in rewired) or any(
        before[name] != after[name] for name in yeses
    ):
        return Widened("moves_a_yes")
    if after.keys() - before.keys():
        return Widened("adds_a_block")
    if _settings(stopped) != _settings(fixed) or _placeholders(stopped) != _placeholders(fixed):
        return Widened("changes_a_persons_setting")
    changed = [name for name in before if name in after and before[name] != after[name]]
    if (
        before.keys() - after.keys()
        or rewired
        or stopped.name != fixed.name
        or any(name not in change_only for name in changed)
    ):
        return Widened("outside_failed_part")
    for name in changed:
        if (widening := _widening(before[name], after[name])) is not None:
            return Widened(widening)
    return Inside(tuple(changed), fixed)


def written_as_stopped(
    stopped: WorkflowPlan, fixed: WorkflowPlan, catalogue: Catalogue
) -> WorkflowPlan:
    """The fixed plan, with each top-level parameter n8n reads the same in both plans written as
    the stopped plan writes it: left out where the stopped block leaves it out, and written where
    it writes it. Anything n8n reads differently, or that code can't tell, stays as it is."""
    before = {block.name: block for block in stopped.blocks}
    blocks = [_written_as(before.get(block.name), block, catalogue) for block in fixed.blocks]
    return fixed.model_copy(update={"blocks": blocks})


def _written_as(was: PlanBlock | None, now: PlanBlock, catalogue: Catalogue) -> PlanBlock:
    if was is None or (was.type, was.version) != (now.type, now.version):
        return now
    old, new = _as_n8n_reads(was, catalogue), _as_n8n_reads(now, catalogue)
    same = {
        name
        for name in was.parameters.keys() ^ now.parameters.keys()
        if name in old and name in new and old[name] == new[name]
    }
    if not same:
        return now
    parameters = {name: value for name, value in now.parameters.items() if name not in same}
    parameters |= {name: was.parameters[name] for name in same if name in was.parameters}
    return now.model_copy(update={"parameters": parameters})


def _as_n8n_reads(block: PlanBlock, catalogue: Catalogue) -> dict[str, Any]:
    """The block's top-level parameters as n8n reads them: each written, and each other one at
    the default n8n shows it at. A setting's placeholder is unknown until a person fills it, so
    it shows nothing."""
    known = {
        name: value
        for name, value in block.parameters.items()
        if not (isinstance(value, str) and PLACEHOLDER.search(value))
    }
    try:
        defaults = catalogue.defaults(block.type, block.version, known)
    except NotInCatalogue:
        return dict(block.parameters)
    return {**defaults, **block.parameters}


def _widening(before: PlanBlock, after: PlanBlock) -> FixWidening | None:
    """How a change to one block the fix may change widens it, or None. A changed block with a
    parameter whose own name reads as a path is one code can't read: n8n would take the name as
    it is written, not as the path it looks like."""
    was, now = before.parameters, after.parameters
    if _has_path_like_key(now):
        return "cant_check"
    if any(_past_a_failure(now.get(k)) and now.get(k) != was.get(k) for k in GOES_PAST_A_FAILURE):
        return "goes_past_a_failure"
    if (
        before.type != after.type
        or before.version != after.version
        or any(was.get(k) != now.get(k) for k in WHAT_IT_DOES)
    ):
        return "adds_a_write"
    old, new = _leaves(was), _leaves(now)
    touched = [leaf for path, leaf in new.items() if path not in old or old[path] != leaf]
    gone = [leaf for path, leaf in old.items() if path not in new or new[path] != leaf]
    if any(was.get(k) != now.get(k) for k in KEY_PARAMETERS) or any(
        _holds_a_key(leaf) for leaf in [*touched, *gone]
    ):
        return "adds_a_key"
    if any(_reads_a_key(leaf.value) for leaf in touched):
        return "reads_a_key"
    if any(_expression(leaf.value) and not READABLE.fullmatch(leaf.value) for leaf in touched):
        return "cant_check"
    if any(was.get(k) != now.get(k) for k in WHERE_IT_GOES) or _hosts(new) - _hosts(old):
        return "adds_a_system"
    if any(_names_an_address(leaf.name) and _unread(leaf.value) for leaf in touched):
        return "adds_a_system"
    if not all(_may_change(after.type, leaf.path) for leaf in [*touched, *gone]):
        return "cant_check"
    if after.type in COMPARES and not _compares_as_n8n_does(was, now):
        return "cant_check"
    return None


def _compares_as_n8n_does(was: Mapping[str, Any], now: Mapping[str, Any]) -> bool:
    """The same number of conditions, and each comparison a fix changed is one of n8n's, written
    out: a type, its operation and, if given, true or false for whether it reads one value."""
    before, after = _conditions(was), _conditions(now)
    if len(before) != len(after):
        return False
    for old, new in zip(before, after, strict=True):
        operator = _operator(new)
        if operator == _operator(old):
            continue
        if not isinstance(operator, dict):
            return False
        compares = cast(dict[str, Any], operator)
        kind, operation = compares.get("type"), compares.get("operation")
        if not isinstance(kind, str) or not isinstance(operation, str):
            return False
        if operation not in COMPARISONS.get(kind, frozenset()):
            return False
        if "singleValue" in compares and not isinstance(compares["singleValue"], bool):
            return False
    return True


def _operator(condition: object) -> object:
    return (
        cast(Mapping[str, Any], condition).get("operator") if isinstance(condition, dict) else None
    )


def _conditions(parameters: Mapping[str, Any]) -> list[Any]:
    found = parameters.get("conditions")
    listed = cast(Mapping[str, Any], found).get("conditions") if isinstance(found, dict) else None
    return cast(list[Any], listed) if isinstance(listed, list) else []


def _past_a_failure(value: object) -> bool:
    return value not in (None, False, "") and value not in STOPS_ON_FAILURE


def _expression(value: object) -> bool:
    """Whether n8n may read the value as an expression. Braces without the mark count too."""
    return isinstance(value, str) and (value.startswith("=") or "{{" in value)


def _has_path_like_key(value: object) -> bool:
    match value:
        case dict():
            fields = cast(dict[str, Any], value)
            return any(
                PATH_LIKE.search(key) is not None or _has_path_like_key(inner)
                for key, inner in fields.items()
            )
        case list():
            return any(_has_path_like_key(inner) for inner in cast(list[Any], value))
        case _:
            return False


def _may_change(node_type: str, path: Path) -> bool:
    """Whether a fix may change the value at `path` of a block of this type."""
    if not path or path[0] in CODE:
        return False
    general = tuple(ANY_ITEM if isinstance(part, int) else part for part in path)
    return any(
        general[: len(allowed)] == allowed for allowed in ALLOWED.get(node_type, frozenset())
    )


def _reads_a_key(value: object) -> bool:
    """An expression that reads where keys are: n8n's environment, keys and variables, or another
    block."""
    return _expression(value) and KEY_READS.search(cast(str, value)) is not None


def _holds_a_key(leaf: Leaf) -> bool:
    """A value under a key's name, the platform's stand-in for a key, anything shaped like a key,
    a key's name with a value after it, or an address with a name and password or a key in it.
    Moving or dropping one touches a key as much as adding one does."""
    if leaf.secret and leaf.value not in (None, ""):
        return True
    text = leaf.value if isinstance(leaf.value, str) else ""
    if KEPT_KEY in text or MASKED_SHAPES.search(text):
        return True
    if any(names_a_secret(found.group(1)) for found in NAME_VALUE.finditer(text)):
        return True
    for found in URL.finditer(text):
        parts = urlsplit(found.group())
        if parts.username or parts.password:
            return True
        if any(names_a_secret(name) for name, _ in parse_qsl(parts.query)):
            return True
    return False


def _hosts(leaves: Leaves) -> set[str]:
    """Every host an address in the parameters names, as scheme, host and port."""
    hosts: set[str] = set()
    for leaf in leaves.values():
        if isinstance(leaf.value, str):
            for found in URL.finditer(leaf.value):
                parts = urlsplit(found.group())
                try:
                    port = str(parts.port or "")
                except ValueError:
                    # A port code can't read is one no other address has.
                    port = parts.netloc
                hosts.add(f"{parts.scheme.lower()}://{(parts.hostname or '').lower()}:{port}")
    return hosts


def _names_an_address(name: str) -> bool:
    return name.lower().endswith(ADDRESS_ENDS)


def _unread(value: object) -> bool:
    """An address code can't read: an expression, or text with no address in it."""
    if not isinstance(value, str) or not value:
        return False
    return value.startswith("=") or URL.search(value) is None


def _leaves(parameters: Mapping[str, Any]) -> Leaves:
    return {leaf.path: leaf for leaf in _walk(parameters, (), "", False)}


def _walk(value: Any, path: Path, name: str, secret: bool) -> Iterator[Leaf]:
    """Each value with where it stands, as keys and places, so a key named "a.b" is never the
    same place as "b" under "a"."""
    match value:
        case dict():
            fields = cast(dict[str, Any], value)
            paired = fields.get("name") if "value" in fields else None
            for key, inner in fields.items():
                said = str(paired) if key == "value" and isinstance(paired, str) else key
                yield from _walk(inner, (*path, key), said, secret or names_a_secret(said))
        case list():
            for index, inner in enumerate(cast(list[Any], value)):
                yield from _walk(inner, (*path, index), name, secret)
        case _:
            yield Leaf(path, name, value, secret)


def _wires(plan: WorkflowPlan) -> set[tuple[str, str, int, int]]:
    """Each wire as n8n joins it: from, to, the exit's place and the input's."""
    return {(w.from_block, w.to_block, w.exit_index, w.input_index) for w in plan.wires}


def _settings(plan: WorkflowPlan) -> dict[str, tuple[object, ...]]:
    return {setting.id: _setting(setting) for setting in plan.settings}


def _setting(setting: PlanSetting) -> tuple[object, ...]:
    fills = frozenset((f.block, f.parameter) for f in setting.fills)
    return (setting.kind, setting.label, setting.value, setting.mark, fills)


def _placeholders(plan: WorkflowPlan) -> set[tuple[str, Path, str]]:
    """Each setting's placeholder where it stands: the block, the path and the setting."""
    return {
        (block.name, leaf.path, found)
        for block in plan.blocks
        for leaf in _walk(block.parameters, (), "", False)
        if isinstance(leaf.value, str)
        for found in PLACEHOLDER.findall(leaf.value)
    }
