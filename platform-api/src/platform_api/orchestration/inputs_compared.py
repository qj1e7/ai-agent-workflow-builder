"""What a stopped run's steps passed on, beside what they passed on when the workflow last worked
(#516, step 3).

Only how many records, the fields the workflow's own settings name, and each field's type leave
here. Never a record, nor a value from one: a field's name comes from the setting that names it.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from platform_api.orchestration.missing_fields import (
    FieldPath,
    Items,
    absent,
    as_map,
    maps,
    outputs,
    references,
    says_something,
)
from platform_api.orchestration.n8n_blocks import OURS
from platform_api.orchestration.node_classes import NODE_CLASSES, OnType
from platform_api.orchestration.node_risks import NODE_RISKS
from platform_api.orchestration.workflow_check import QUIET_IN_TESTS, TYPE_OF

TIMES_APART: Final = 5
RECORDS_APART: Final = 10
"""Both must hold for a count to be far from the last one, so 2 records after 1 says nothing, and
nor does 90 after 100."""

_HANDS_ON: Final = frozenset(
    f"n8n-nodes-base.{name}"
    for name in (
        "filter",
        "if",
        "limit",
        "merge",
        "noOp",
        "removeDuplicates",
        "sort",
        "splitInBatches",
        "switch",
        "wait",
    )
)
"""n8n's blocks that pass an item on as it came, so a field named after one is a field of the
block before it."""

type FieldType = Literal["text", "a number", "yes or no", "a list", "a group of fields"]


@dataclass(frozen=True)
class Emptied:
    block: str
    then: int


@dataclass(frozen=True)
class NoLongerEmpty:
    block: str
    now: int


@dataclass(frozen=True)
class FarFrom:
    """Far more or far fewer records than last time."""

    block: str
    then: int
    now: int


@dataclass(frozen=True)
class FieldGone:
    block: str
    field: str


@dataclass(frozen=True)
class FieldRetyped:
    block: str
    field: str
    then: FieldType
    now: FieldType


type InputChange = Emptied | NoLongerEmpty | FarFrom | FieldGone | FieldRetyped


@dataclass(frozen=True)
class NotRunThen:
    """The block passed something on now, and didn't run when the workflow last worked."""

    block: str


@dataclass(frozen=True)
class AgentsRead:
    """An agent reads with its own tools, and n8n keeps only what the agent answered."""

    block: str


@dataclass(frozen=True)
class N8nSilent:
    pass


@dataclass(frozen=True)
class NotKept:
    """n8n holds no record of one of the two runs any more."""

    run: Literal["stopped", "worked"]


type InputUnknown = NotRunThen | AgentsRead | N8nSilent | NotKept


@dataclass(frozen=True)
class InputsCompared:
    changes: tuple[InputChange, ...] = ()
    not_reached: tuple[str, ...] = ()
    """Each block that passed something on when it last worked, and that the stopped run never got
    to the end of, so there is nothing to compare."""
    unknown: tuple[InputUnknown, ...] = ()


def inputs_compared(worked: Mapping[str, Any], stopped: Mapping[str, Any]) -> InputsCompared:
    """Compares n8n's records of the two runs, block by block, by name. A block after one that
    differs is left out, since it only passes the difference along."""
    before, now = _Ran(worked), _Ran(stopped)
    differs: dict[str, list[InputChange]] = {}
    not_reached: list[str] = []
    unknown: list[InputUnknown] = []
    for name, node in now.nodes.items():
        if node.get("type") == TYPE_OF["agent"]:
            if name in now.tries:
                unknown.append(AgentsRead(name))
            continue
        was = before.nodes.get(name)
        if was is None or was.get("type") != node.get("type") or not _brings_records(node):
            continue
        then_out, now_out = before.passed_on(name), now.passed_on(name)
        if now_out is None:
            if then_out is not None:
                not_reached.append(name)
        elif then_out is None:
            unknown.append(NotRunThen(name))
        elif found := _changes(name, then_out, now_out, now.fields_named_of(name)):
            differs[name] = found
    first = [found for name, found in differs.items() if not differs.keys() & now.before(name)]
    return InputsCompared(
        tuple(change for found in first for change in found), tuple(not_reached), tuple(unknown)
    )


class _Ran:
    """One run as n8n holds it: its blocks, how they connect, and what each put out."""

    def __init__(self, record: Mapping[str, Any]) -> None:
        workflow = as_map(record.get("workflowData"))
        self.nodes = {str(node.get("name")): node for node in maps(workflow.get("nodes"))}
        run_data = as_map(as_map(as_map(record.get("data")).get("resultData")).get("runData"))
        self.tries = {name: maps(tries) for name, tries in run_data.items()}
        self._sources: dict[str, list[str]] = {}
        for source, links in as_map(workflow.get("connections")).items():
            for exit_ in _list(as_map(links).get("main")) or ():
                for link in maps(exit_):
                    self._sources.setdefault(str(link.get("node")), []).append(source)

    def passed_on(self, name: str) -> Items | None:
        """What the block passed on, or None when it never ran to its end."""
        ended = [each for each in self.tries.get(name, ()) if not each.get("error")]
        if not ended:
            return None
        return [item for each in ended for item in (outputs(each) or [[]])[0]
                if says_something(item)]  # fmt: skip

    def before(self, name: str) -> set[str]:
        found: set[str] = set()
        left = [name]
        while left:
            new = set(self._sources.get(left.pop(), ())) - found
            found |= new
            left.extend(new)
        return found

    def fields_named_of(self, name: str) -> list[FieldPath]:
        """Each field the workflow's settings name in this block's records."""
        return list(
            dict.fromkeys(
                named.path
                for reader, node in self.nodes.items()
                if node.get("disabled") is not True
                for named in references(node.get("parameters"))
                if name
                in self._first_given(
                    self._sources.get(reader, ()) if named.block is None else (named.block,)
                )
            )
        )

    def _first_given(self, blocks: Iterable[str]) -> set[str]:
        """The blocks whose records these hand on, or the blocks themselves."""
        found: set[str] = set()
        seen: set[str] = set()
        left = list(blocks)
        while left:
            if (block := left.pop()) in seen:
                continue
            seen.add(block)
            if as_map(self.nodes.get(block)).get("type") in _HANDS_ON:
                left.extend(self._sources.get(block, ()))
            else:
                found.add(block)
        return found


def _brings_records(node: Mapping[str, Any]) -> bool:
    """Whether a block brings records into the run: our Read block, or one of n8n's that doesn't
    start the run, route its items or change anything."""
    if node.get("disabled") is True:
        return False
    node_type = str(node.get("type"))
    if node_type.startswith(OURS):
        return node_type == TYPE_OF["read"]
    entry = NODE_CLASSES.entry(node_type)
    if isinstance(entry, OnType) and entry.block in QUIET_IN_TESTS:
        return False
    label = NODE_RISKS.label(node_type, node.get("typeVersion"), as_map(node.get("parameters")))
    return label == "other"


def _changes(block: str, then: Items, now: Items, fields: Iterable[FieldPath]) -> list[InputChange]:
    if not now:
        return [Emptied(block, len(then))] if then else []
    if not then:
        return [NoLongerEmpty(block, len(now))]
    found: list[InputChange] = []
    few, many = sorted((len(then), len(now)))
    if many >= few * TIMES_APART and many - few >= RECORDS_APART:
        found.append(FarFrom(block, len(then), len(now)))
    for path in fields:
        if absent(path, then) is not None:
            continue
        if (gone := absent(path, now)) is not None:
            found.append(FieldGone(block, gone))
            continue
        was, now_is = _type_of(path, then), _type_of(path, now)
        if was is not None and now_is is not None and was != now_is:
            found.append(FieldRetyped(block, ".".join(str(key) for key in path), was, now_is))
    return list(dict.fromkeys(found))


def _type_of(path: FieldPath, items: Items) -> FieldType | None:
    """The one type the field has in every record that fills it in. None when they differ, or none
    does."""
    types: set[FieldType] = {
        _named(value) for item in items if (value := _value(item, path)) is not None
    }
    return next(iter(types)) if len(types) == 1 else None


def _value(item: object, path: FieldPath) -> object:
    for key in path:
        listed = _list(item)
        if listed is None:
            item = as_map(item).get(str(key))
        else:
            item = listed[key] if isinstance(key, int) and key < len(listed) else None
    return item


def _list(value: object) -> list[object] | None:
    return cast(list[object], value) if isinstance(value, list) else None


def _named(value: object) -> FieldType:
    match value:
        case bool():
            return "yes or no"
        case int() | float():
            return "a number"
        case str():
            return "text"
        case list():
            return "a list"
        case _:
            return "a group of fields"
