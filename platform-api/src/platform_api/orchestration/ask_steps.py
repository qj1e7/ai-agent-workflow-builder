"""What each Ask an Approver step guards (ADR 0061, section 4, DG-ASK).

A step guards the blocks a run reaches from its Yes exit before the next Ask an Approver step.
The deploy record keeps each step with its Approver count and those blocks, as the Approver reads
them, and the gateway reads the step from the record of the version that runs, never from the
block's call. With nothing proposed, a step asks only when it guards one of n8n's own blocks that
could change something, so a step that guards only our blocks asks about nothing.

Pure."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from pydantic import JsonValue

from platform_api.orchestration.workflow_check import YES, Flow, asked_before_writes, read_flow

APPROVERS: Final = "approvers"
"""The block's setting for how many Approvers decide, one after the other."""
MOST_APPROVERS: Final = 2


@dataclass(frozen=True)
class Guarded:
    """One enabled Ask an Approver step and every block its Yes exit leads to before the next
    one, in the document's order."""

    ask: str
    approvers: int
    blocks: tuple[str, ...]
    changes: frozenset[str]
    """Those of them that are one of n8n's own blocks that could change something."""


def approvers_of(parameters: Mapping[str, JsonValue]) -> int:
    """The step's Approver count. The block's own setting holds 1 or 2, and anything else, such as
    an expression, asks the most Approvers, since more Approvers never let a step through."""
    match parameters.get(APPROVERS, 1):
        case 1 | "1":
            return 1
        case 2 | "2":
            return 2
        case _:
            return MOST_APPROVERS


def guarded_by_asks(document: Mapping[str, Any]) -> tuple[Guarded, ...]:
    """Each enabled Ask an Approver step of the document, in its order. A disabled one asks
    nobody, so it guards nothing, and the blocks after it count as the step before it guards
    them. Raises Unreadable for a document that is not an n8n workflow's shape."""
    flow = read_flow(document)
    changes = frozenset(w.block for w in asked_before_writes(document) if not w.ours)
    order = list(flow.blocks)
    return tuple(
        Guarded(
            block.name,
            approvers_of(block.parameters),
            tuple(name for name in order if name in (after := _after_yes(flow, block.name))),
            frozenset(after) & changes,
        )
        for block in flow.blocks.values()
        if _asks(flow, block.name)
    )


def fewest_approvers(guarded: Sequence[Guarded], block: str) -> int | None:
    """The fewest Approvers any step that guards the block asks, or None when none guards it."""
    counts = [g.approvers for g in guarded if block in g.blocks]
    return min(counts) if counts else None


def _asks(flow: Flow, name: str) -> bool:
    block = flow.blocks[name]
    return block.spec is not None and block.spec.kind == "ask" and not block.disabled


def _after_yes(flow: Flow, ask: str) -> set[str]:
    """Every block reached from the step's Yes exit before another enabled step, a block n8n runs
    from inside one of them included, as an agent's tool."""
    reached: set[str] = set()
    stack = [edge.target for edge in flow.after(ask) if edge.exit == YES]
    while stack:
        name = stack.pop()
        if name in reached or _asks(flow, name):
            continue
        reached.add(name)
        stack.extend(edge.target for edge in flow.after(name))
        stack.extend(inside for by, inside in flow.run_by if by == name)
    return reached
