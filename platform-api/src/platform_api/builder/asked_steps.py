"""Each Ask an Approver step of a version as its deploy record keeps it (DG-ASK): its Approver
count, when it asks, and the steps after its Yes exit, each by name and in code's plain words with
its system, as the run's approval page and the Teams card show them. And for each write, the
fewest Approvers any step that guards it asks.

Pure."""

import re
from collections.abc import Mapping
from typing import Any, Final

from platform_api.builder.workflow_report import (
    READ_SOURCES,
    TELL_PLACES,
    TOOL_PLACES,
    called_host,
    tag_of,
)
from platform_api.orchestration import (
    CATALOGUE,
    KEY_FOR_TYPE,
    AskStep,
    Block,
    GuardedStep,
    asked_before_writes,
    face,
    fewest_approvers,
    guarded_by_asks,
    read_flow,
)

ONLY_SHAPES: Final = frozenset({"branch", "merge", "end", "note", "shape", "record"})
"""Blocks that only route or reshape items, or Record the run. The Approver's list leaves them out,
since they change nothing anywhere, except one that can change the items on their way to a change
(`Guarded.reshapes`)."""
RESHAPES_WORDS: Final = "Changes the items before the steps after it use them"


def ask_steps(document: Mapping[str, Any]) -> dict[str, AskStep]:
    """Each enabled step by block name. Raises Unreadable for a document that is not an n8n
    workflow's shape."""
    flow = read_flow(document)
    return {
        g.ask: AskStep(
            g.approvers,
            tuple(
                GuardedStep(name, RESHAPES_WORDS, None, False)
                if name in g.reshapes and name not in g.changes
                else _guarded(flow.blocks[name], name in g.changes)
                for name in g.blocks
                if name in g.changes
                or name in g.reshapes
                or face_kind(flow.blocks[name]) not in ONLY_SHAPES
            ),
            g.after_a_proposal,
            g.when,
        )
        for g in guarded_by_asks(document)
    }


def write_approvers(document: Mapping[str, Any]) -> dict[str, int]:
    """Each write, ours and n8n's own, with the fewest Approvers any step that guards it asks,
    or 1 when none does. Whether every path asks is the record's `asked`."""
    guarded = guarded_by_asks(document)
    return {
        write.block: fewest_approvers(guarded, write.block) or 1
        for write in asked_before_writes(document)
    }


def face_kind(block: Block) -> str | None:
    return face(block.type, block.version, block.parameters).kind


def system_called(document: Mapping[str, Any], step: str) -> str | None:
    """The system a step calls, as the workflow report names it, or the host an HTTP Request
    writes out. None for a step that calls none, and for an agent, whose card names its systems.
    Raises Unreadable, as `ask_steps` does."""
    block = read_flow(document).blocks.get(step)
    if block is None:
        return None
    seen = face(block.type, block.version, block.parameters)
    if seen.kind == "write":
        return TOOL_PLACES["jira.create_ticket"][0]
    host = called_host(block)
    return _system(block, seen.ours) or (None if host is None else host.text)


def system_named(node_type: str) -> str | None:
    """The system one of n8n's blocks reaches, as Settings, Systems names it, or else as n8n
    names the block's type, such as "Microsoft Entra" for microsoftEntra."""
    known = _catalogued(node_type)
    if known is not None:
        return known
    name = node_type.rpartition(".")[2]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return words[:1].upper() + words[1:] if words else None


def _catalogued(node_type: str) -> str | None:
    for system in CATALOGUE.values():
        if node_type in system.blocks:
            return system.said
    key = KEY_FOR_TYPE.get(node_type)
    return None if key is None else key.said


def _guarded(block: Block, changes: bool) -> GuardedStep:
    seen = face(block.type, block.version, block.parameters)
    if not seen.ours and seen.kind is None:
        system = system_named(block.type)
        words = f"Could change data in {system}" if system else "Could change or send data"
        return GuardedStep(block.name, words, system, changes)
    return GuardedStep(block.name, tag_of(block), _system(block, seen.ours), changes)


def _system(block: Block, ours: bool) -> str | None:
    if not ours:
        return _catalogued(block.type)
    match face_kind(block):
        case "read":
            return READ_SOURCES.get(str(block.parameters.get("source")))
        case "tell":
            return TELL_PLACES.get(str(block.parameters.get("where")), ("Teams", ""))[0]
        case _:
            return None
