"""What each Ask an Approver step guards (ADR 0061, section 4, DG-ASK).

A step guards the blocks a run reaches from its Yes exit before the next Ask an Approver step.
The deploy record keeps each step with its Approver count and those blocks, as the Approver reads
them, and the gateway reads the step from the record of the version that runs, never from the
block's call. With nothing proposed, a step after a proposal asks only when it guards one of n8n's
own blocks that could change something, so the release check with no new release asks nobody. Any
other step asks about the items it holds on each run (walk 9, major M1).

Pure."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from pydantic import JsonValue

from platform_api.orchestration.ask_number import asks_when
from platform_api.orchestration.n8n_calls import EVERY_TIME, AsksWhen
from platform_api.orchestration.workflow_check import (
    Flow,
    after_a_proposal,
    after_yes,
    asked_before_writes,
    asks,
    read_flow,
)

APPROVERS: Final = "approvers"
"""The block's setting for how many Approvers decide, one after the other."""
MOST_APPROVERS: Final = 2
RESHAPES: Final = frozenset({"shape", "merge"})
"""n8n's data blocks, such as Edit Fields or Filter, and Merge: they can change the items that pass
through them."""


@dataclass(frozen=True)
class Guarded:
    """One enabled Ask an Approver step and every block its Yes exit leads to before the next
    one, in the document's order."""

    ask: str
    approvers: int
    blocks: tuple[str, ...]
    changes: frozenset[str]
    """Those of them that are one of n8n's own blocks that could change something."""
    reshapes: frozenset[str] = frozenset()
    """Those of them that can change the items on their way to one that changes something, as an
    Edit Fields between the step and a removal, so the Approvers' items may not be what it acts
    on (the Fable review of DG-ASK, major 2)."""
    after_a_proposal: bool = False
    """Every path to the step passes one of our blocks that adds to a run's proposal
    (`workflow_check.after_a_proposal`)."""
    when: AsksWhen = EVERY_TIME
    """On each run, or only above the step's number of records (ADR 0070, section 5)."""

    @property
    def asks_with_nothing_proposed(self) -> bool:
        return not self.after_a_proposal or bool(self.changes)


def approvers_of(parameters: Mapping[str, JsonValue]) -> int:
    """The step's Approver count. The block's own setting holds 1 or 2, and anything else, such as
    an expression or true, asks the most Approvers, since more Approvers never let a step
    through."""
    match parameters.get(APPROVERS, 1):
        case bool():
            return MOST_APPROVERS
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
    proposed = after_a_proposal(flow)
    return tuple(
        _guarded(document, flow, block.name, changes, proposed)
        for block in flow.blocks.values()
        if asks(flow, block.name)
    )


def _guarded(
    document: Mapping[str, Any],
    flow: Flow,
    ask: str,
    changes: frozenset[str],
    proposed: frozenset[str],
) -> Guarded:
    after = after_yes(flow, ask)
    changed = after & changes
    return Guarded(
        ask,
        approvers_of(flow.blocks[ask].parameters),
        tuple(name for name in flow.blocks if name in after),
        changed,
        frozenset(
            name
            for name in after
            if _kind(flow, name) in RESHAPES and _leads_to(flow, name, after, changed)
        ),
        ask in proposed,
        asks_when(document, flow, ask, changed),
    )


def _kind(flow: Flow, name: str) -> str | None:
    spec = flow.blocks[name].spec
    return None if spec is None else spec.kind


def _leads_to(flow: Flow, start: str, within: frozenset[str], targets: frozenset[str]) -> bool:
    """Whether a run goes on from `start` to one of `targets` through `within` only."""
    seen: set[str] = set()
    stack = [edge.target for edge in flow.after(start)]
    while stack:
        name = stack.pop()
        if name in targets:
            return True
        if name in seen or name not in within:
            continue
        seen.add(name)
        stack.extend(edge.target for edge in flow.after(name))
        stack.extend(inside for by, inside in flow.run_by if by == name)
    return False


def fewest_approvers(guarded: Sequence[Guarded], block: str) -> int | None:
    """The fewest Approvers any step that guards the block asks, or None when none guards it."""
    counts = [g.approvers for g in guarded if block in g.blocks]
    return min(counts) if counts else None
