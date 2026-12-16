"""When an Ask an Approver step asks: on each run, or only above a set number of records (ADR 0070,
section 5).

The step's number counts only when code can show, from the version's document alone, that each item
it lets through changes at most one record. Anything code can't show asks every time, and the step
says which block is why. Our own Make the approved changes never stands in the way: our API counts
the changes a run proposed.

Pure."""

from collections.abc import Collection, Iterable, Mapping
from typing import Any, Final, Literal

from pydantic import JsonValue

from platform_api.orchestration.n8n_calls import (
    ASKED_ITEMS_LIMIT,
    EVERY_TIME,
    Above,
    AsksWhen,
    EveryTime,
    NotCounted,
)
from platform_api.orchestration.one_record import ONE_RECORD
from platform_api.orchestration.workflow_check import YES, Block, Flow, after_yes, parse, starts

ASK_ABOVE: Final = "askAbove"
"""The block's setting for the number. 0, or none written, asks every time."""
MERGE: Final = "n8n-nodes-base.merge"


UNREADABLE: Final = "has a number that isn't a whole number from 1 to 100"
LOOPS_BACK: Final = "can run again, as the steps after Yes loop back"
RUNS_AGAIN: Final = "can run more than once in a run"
SKIPS_THE_STEP: Final = "can run without this step"
MANY_RECORDS: Final = "could change more than one record for an item"
MADE_TWICE: Final = "could make a record twice, as it tries again when it fails"
MORE_ITEMS: Final = "can give out more items than it gets"
SECOND_CHANGE: Final = "can change one more record for the same item"


def number_of(parameters: Mapping[str, JsonValue]) -> int | None | Literal["unreadable"]:
    """The step's number, None when it has none, or `unreadable` for anything code can't read as a
    whole number from 1 to 100, such as an expression. That asks every time, so it never lets a run
    through. A step shows its Approvers at most 100 items, so no higher number could ask."""
    written = parameters.get(ASK_ABOVE)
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
    because = _not_counted(document, flow, ask, frozenset(changes))
    return Above(number) if because is None else EveryTime(because)


def _not_counted(
    document: Mapping[str, Any], flow: Flow, ask: str, changes: frozenset[str]
) -> NotCounted | None:
    leads = {name: _leads_to(flow, name) for name in flow.blocks}
    after = {e.target for e in flow.after(ask) if e.exit == YES}
    after |= {onward for name in after for onward in leads[name]}
    for name in flow.blocks:
        if name in after and name in leads[name]:
            return NotCounted(name, LOOPS_BACK)
    if again := _runs_again(document, flow, ask, leads):
        return NotCounted(again, RUNS_AGAIN)
    within = after_yes(flow, ask)
    on_the_way = [
        b for b in flow.blocks.values() if b.name in within and _changes(b, leads, changes)
    ]
    for block in on_the_way:
        if any(
            edge.source not in within and not (edge.source == ask and edge.exit == YES)
            for edge in flow.edges
            if edge.target == block.name
        ):
            return NotCounted(block.name, SKIPS_THE_STEP)
        if why := _can_t_count(block, block.name in changes):
            return NotCounted(block.name, why)
    second = _changed_twice(flow, ask, within, changes)
    return None if second is None else NotCounted(second, SECOND_CHANGE)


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


def _changes(block: Block, leads: Mapping[str, frozenset[str]], changes: frozenset[str]) -> bool:
    """The block is one that could change something, or is on the way to one."""
    return block.name in changes or bool(leads[block.name] & changes)


def _can_t_count(block: Block, changes: bool) -> str | None:
    if not changes:
        passes = ONE_RECORD.passes_one(block.type, block.version, block.parameters)
        # n8n gives an empty item out of a block that has none, when it is set to.
        return None if passes and not block.options.get("alwaysOutputData") else MORE_ITEMS
    match ONE_RECORD.change(block.type, block.version, block.parameters):
        case None:
            return MANY_RECORDS
        case "creates" if block.options.get("retryOnFail"):
            return MADE_TWICE
        case _:
            return None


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
