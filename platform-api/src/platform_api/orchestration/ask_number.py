"""When an Ask an Approver step asks: on each run, or only above a set number of records (ADR 0070,
section 5).

The step's number counts only when code can show, from the version's document alone, that each item
it lets through changes at most one record. Anything code can't show asks every time, and the step
says which block is why. Our own Make the approved changes never stands in the way: our API counts
the changes a run proposed.

n8n escapes nothing it puts in a web address, so an id such as `../boards/1` would reach a whole
board. Each setting that lands there is a plain id in the document, or one field straight from the
step's items, and the record names those fields, so our API reads them at the ask.

Pure."""

import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any, Final, Literal

from pydantic import JsonValue

from platform_api.orchestration.n8n_calls import (
    ASKED_ITEMS_LIMIT,
    EVERY_TIME,
    Above,
    AsksWhen,
    EveryTime,
    IdField,
    NotCounted,
)
from platform_api.orchestration.one_record import ONE_RECORD, Operation, Passes, plain_id
from platform_api.orchestration.version_digest import whole_numbers
from platform_api.orchestration.workflow_check import (
    GOES_ON,
    STOPS,
    YES,
    Block,
    Flow,
    after_yes,
    parse,
    starts,
)

ASK_ABOVE: Final = "askAbove"
"""The block's setting for the number. 0, or none written, asks every time."""
MERGE: Final = "n8n-nodes-base.merge"

UNREADABLE: Final = "has a number that isn’t a whole number from 1 to 100"
LOOPS_BACK: Final = "can run again, as the steps after Yes loop back"
RUNS_AGAIN: Final = "can run more than once in a run"
SKIPS_THE_STEP: Final = "can run without this step"
MANY_RECORDS: Final = "could change more than one record for an item"
MADE_TWICE: Final = "could make a record twice, as it tries again when it fails"
MORE_OR_CHANGED: Final = "could add to the items or change them"
SECOND_CHANGE: Final = "can change one more record for the same item"


def unchecked_id(setting: str) -> str:
    return (
        f"puts its “{setting}” in a web address, and it isn’t a plain id or a field straight from "
        "the step’s items"
    )


def number_of(parameters: Mapping[str, JsonValue]) -> int | None | Literal["unreadable"]:
    """The step's number, None when it has none, or `unreadable` for anything code can't read as a
    whole number from 1 to 100, such as an expression. That asks every time, so it never lets a run
    through. A step shows its Approvers at most 100 items, so no higher number could ask. 20.0 is
    20, as the run digest reads it, so a record carried on one digest asks as its source did."""
    written = whole_numbers(parameters.get(ASK_ABOVE))
    if isinstance(written, str):
        text = written.strip()
        written = int(text) if text.isascii() and text.isdigit() and len(text) <= 3 else text
    match written:
        case None | "":
            return None
        case bool():
            return "unreadable"
        case int() if written == 0:
            return None
        case int() if 1 <= written <= ASKED_ITEMS_LIMIT:
            return written
        case _:
            return "unreadable"


def asks_when(
    document: Mapping[str, Any], flow: Flow, ask: str, changes: Collection[str]
) -> AsksWhen:
    """When the step asks. `changes` are n8n's own blocks after its Yes exit that could change
    something."""
    number = number_of(flow.blocks[ask].parameters)
    if number is None:
        return EVERY_TIME
    if number == "unreadable":
        return EveryTime(NotCounted(ask, UNREADABLE))
    counted = _counted(document, flow, ask, frozenset(changes))
    return EveryTime(counted) if isinstance(counted, NotCounted) else Above(number, counted)


def _counted(
    document: Mapping[str, Any], flow: Flow, ask: str, changes: frozenset[str]
) -> tuple[IdField, ...] | NotCounted:
    """The fields of the step's items that n8n puts in a web address, when each item changes at
    most one record, or the first block that is why code can't show that."""
    leads = {name: _leads_to(flow, name) for name in flow.blocks}
    after = {e.target for e in flow.after(ask) if e.exit == YES}
    after |= {onward for name in after for onward in leads[name]}
    for name in flow.blocks:
        if name in after and name in leads[name]:
            return NotCounted(name, LOOPS_BACK)
    if again := _runs_again(document, flow, ask, leads):
        return NotCounted(again, RUNS_AGAIN)
    within = after_yes(flow, ask)
    operations: dict[str, Operation] = {}
    changing: set[str] = set()
    """The blocks on the way to a change that give out an item other than the one they got."""
    for block in (b for name, b in flow.blocks.items() if name in within):
        if block.name not in changes and not leads[block.name] & changes:
            continue
        if any(
            edge.source not in within and not (edge.source == ask and edge.exit == YES)
            for edge in flow.edges
            if edge.target == block.name
        ):
            return NotCounted(block.name, SKIPS_THE_STEP)
        match _one_for_each(block, block.name in changes):
            case str() as why:
                return NotCounted(block.name, why)
            case Operation() as operation:
                operations[block.name] = operation
            case Passes() as passes:
                if not passes.keeps or any(
                    block.options.get(option) not in STOPS for option in GOES_ON
                ):
                    changing.add(block.name)
    if second := _changed_twice(flow, ask, within, changes):
        return NotCounted(second, SECOND_CHANGE)
    ids: dict[IdField, None] = {}
    for name, operation in operations.items():
        its_own = not any(name in leads[other] for other in changing)
        for setting, written in operation.unfolded(flow.blocks[name].parameters).items():
            if plain_id(written):
                continue
            field = _field_of(written, ask, its_own)
            if field is None:
                return NotCounted(name, unchecked_id(setting))
            ids[field] = None
    if ids:
        for name in _before_a_change(flow, ask, changes):
            block = flow.blocks[name]
            passes = ONE_RECORD.passing(block.type, block.version, block.parameters)
            if passes is None or passes.writes:
                return NotCounted(name, MORE_OR_CHANGED)
    return tuple(ids)


def _before_a_change(flow: Flow, ask: str, changes: frozenset[str]) -> tuple[str, ...]:
    """Each block an item can reach after Yes with no change made for it yet, on any branch. n8n
    hands the same item to each of them without copying it, so one that writes to its item could
    put another id in the place of the one our API checked."""
    reached: dict[str, None] = {}
    stack = [edge.target for edge in flow.after(ask) if edge.exit == YES]
    while stack:
        name = stack.pop()
        if name in reached or name in changes:
            continue
        reached[name] = None
        stack.extend(edge.target for edge in flow.after(name))
        stack.extend(inside for by, inside in flow.run_by if by == name)
    return tuple(reached)


_NAME = r"\.[A-Za-z_][A-Za-z0-9_]*"
_QUOTED = r"""\['[^'"\\{}]+'\]|\["[^'"\\{}]+"\]"""
_FIELD: Final = re.compile(
    r"""=\{\{ *(?:(?P<its_own>\$json)|\$\((?:'(?P<a>[^'\\]+)'|"(?P<b>[^"\\]+)")\)\.item\.json)"""
    rf"(?P<path>(?:{_NAME}|{_QUOTED})+) *\}}\}}"
)
"""An n8n expression that is one plain reference to a field of an item, and nothing else."""


def _field_of(written: object, ask: str, its_own: bool) -> IdField | None:
    """The field of the step's items that the setting reads, or None when it is anything else.
    `its_own` says that the item the block gets, `$json`, is still the step's."""
    found = _FIELD.fullmatch(written) if isinstance(written, str) else None
    if found is None or not (its_own if found["its_own"] else ask in (found["a"], found["b"])):
        return None
    steps = re.findall(rf"{_NAME}|{_QUOTED}", found["path"])
    return tuple(step[1:] if step[0] == "." else step[2:-2] for step in steps)


def _leads_to(flow: Flow, start: str) -> frozenset[str]:
    """Every block a run can reach from this one, by any exit and through any step, and itself
    only when it loops back."""
    reached: set[str] = set()
    stack = [start]
    while stack:
        name = stack.pop()
        onward = [edge.target for edge in flow.after(name)]
        onward += [inside for by, inside in flow.run_by if by == name]
        stack.extend(n for n in onward if n not in reached)
        reached.update(onward)
    return frozenset(reached)


def _one_for_each(block: Block, changes: bool) -> Operation | Passes | str:
    """What the block does with each item, when it changes one record or gives out one item for
    it, or why code can't show that."""
    if not changes:
        passes = ONE_RECORD.passing(block.type, block.version, block.parameters)
        # n8n gives an empty item out of a block that has none, when it is set to.
        return (
            MORE_OR_CHANGED if passes is None or block.options.get("alwaysOutputData") else passes
        )
    operation = ONE_RECORD.changing(block.type, block.version, block.parameters)
    if operation is None:
        return MANY_RECORDS
    if operation.makes == "creates" and block.options.get("retryOnFail"):
        return MADE_TWICE
    return operation


def _runs_again(
    document: Mapping[str, Any], flow: Flow, ask: str, leads: Mapping[str, frozenset[str]]
) -> str | None:
    """The first block, on the way to the step or the step itself, that one run can reach twice.
    The step would then let the same items through again, and our API counts it once. n8n runs a
    block once for each link that brings it items, and a Merge once for all its inputs."""
    before = {name for name in flow.blocks if name == ask or ask in leads[name]}
    for name in flow.blocks:
        if name in before and name in leads[name]:
            return name
    links = _links(document)
    for start in starts(document):
        times = _times(flow, links, start, before)
        for name in flow.blocks:
            if name in before and times.get(name, 0) > 1:
                return name
    return None


def _links(document: Mapping[str, Any]) -> dict[str, list[tuple[str, int]]]:
    """Each block's links in, as the block they come from and the input they go to."""
    links: dict[str, list[tuple[str, int]]] = {}
    for source, outputs in parse(document).connections.items():
        for targets in outputs.main:
            for target in targets or []:
                links.setdefault(target.node, []).append((source, target.index))
    return links


def _times(
    flow: Flow,
    links: Mapping[str, Iterable[tuple[str, int]]],
    start: str,
    before: Collection[str],
) -> dict[str, int]:
    """How many times at most a run from `start` reaches each block of `before`, which doesn't
    loop."""
    times: dict[str, int] = {}

    def of(name: str) -> int:
        if name not in times:
            by_input: dict[int, int] = {}
            for source, index in links.get(name, ()):
                if source in before:
                    by_input[index] = by_input.get(index, 0) + of(source)
            merges = flow.blocks[name].type == MERGE
            reached = max(by_input.values(), default=0) if merges else sum(by_input.values())
            times[name] = reached + (name == start)
        return times[name]

    for name in before:
        of(name)
    return times


def _changed_twice(
    flow: Flow, ask: str, within: frozenset[str], changes: frozenset[str]
) -> str | None:
    """The second change that one item can reach on its way from the Yes exit. A block gives each
    item out by one exit, and n8n sends a copy to each block that exit leads to."""
    reached: dict[str, tuple[str, ...]] = {}

    def by_exit(name: str) -> dict[int, tuple[str, ...]]:
        exits: dict[int, tuple[str, ...]] = {}
        for edge in flow.after(name):
            if edge.target in within:
                exits[edge.exit] = (*exits.get(edge.exit, ()), *of(edge.target))[:2]
        return exits

    def of(name: str) -> tuple[str, ...]:
        if name not in reached:
            onward = max(by_exit(name).values(), key=len, default=())
            reached[name] = ((name, *onward) if name in changes else onward)[:2]
        return reached[name]

    found = by_exit(ask).get(YES, ())
    return found[1] if len(found) > 1 else None
