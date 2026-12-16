"""A Planner layout before it goes live: the safety checker's grade, the lines of the build log
the set-up card replays (ENGINE-PLAN 2.5, section 1 row 1), and its approval steps. The words are
the sketch's.

Pure. The service stamps each line with the moment it happened and keeps the layout, which only
Deploy to live moves into the platform's n8n (ADR 0061).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from platform_api.builder.ask_words import when_asked
from platform_api.builder.models import N8nBlockKind, N8nBlockView, N8nExitView
from platform_api.orchestration import (
    ASK_EXITS,
    CANT_DESCRIBE,
    BlockKind,
    Document,
    Edge,
    Face,
    Finding,
    Graded,
    KnownOptions,
    Unreadable,
    asked_before_writes,
    face,
    fewest_approvers,
    grade,
    guarded_by_asks,
    read_flow,
    runs_here,
    skipped_in_tests,
    writes,
)

ADDING = "Adding blocks in n8n…"
FIT = "The blocks fit together."
CHECKING = "Safety checker is checking the write…"
READY = "Ready to deploy to live."
WHAT_IS_WRITTEN: Mapping[str, str] = {
    "Create ticket": "each ticket",
    "Create tickets": "each ticket",
    "Update page": "each page update",
}
"""What each write makes, in the words of the approval step's line. A write not here is "each
change", never a quoted block name."""


@dataclass(frozen=True)
class ApprovalStep:
    """The Ask an Approver step before one write, as the set-up card's Approval step row shows
    it (ADR 0061, section 2)."""

    write: str
    kept: bool
    """It stands before the write on every path. The Planner lays it out, the Operator may remove
    it, and code never adds it back."""
    words: str


type LineKind = Literal["status", "check", "note"]
"""status: what the builder is doing now. check: a check that passed. note: what the safety
checker changed."""


@dataclass(frozen=True)
class Checked:
    document: Document
    graded: Graded
    lines: tuple[tuple[LineKind, str], ...]
    """What happened between "Adding blocks in n8n…" and "Ready to deploy to live."."""


@dataclass(frozen=True)
class N8nNotReady:
    """n8n could not do what was asked, so nothing changed here."""

    detail: str


NO_ERROR_WORKFLOW = "n8n is not ready yet: its error workflow is not loaded."


@dataclass(frozen=True)
class NotSafe:
    """The version on record did not grade safe, so it never goes live."""


@dataclass(frozen=True)
class DraftRefused:
    """The checker would not let this layout be saved."""

    findings: tuple[Finding, ...]


def not_run_in_tests(name: str) -> str:
    return f"A check doesn’t run “{name}”, so that step changes and posts nothing during the test."


def added_line(write: str) -> str:
    return (
        "I added an approval step. "
        f"Before {WHAT_IS_WRITTEN.get(write, 'each change')} is made, "
        "an Approver must approve it in the Portal."
    )


def approval_steps(document: Mapping[str, Any]) -> tuple[ApprovalStep, ...]:
    """One step for each of our writes, in the document's order, with whether an Ask an Approver
    step stands before it on every path. None for a layout that writes nothing. n8n's own writes
    have no row: the deploy page names each with whether it is asked, and each is a risk note."""
    try:
        asked = asked_before_writes(document)
        guarded = guarded_by_asks(document)
    except Unreadable:
        return ()

    def waits(block: str) -> str:
        count = fewest_approvers(guarded, block) or 1
        when = when_asked((g.when for g in guarded if block in g.blocks), (g.when for g in guarded))
        return (
            f"It waits for {_approvers(count)} {when.words}, before {_made(block)} is made."
            f"{when.then}"
        )

    return tuple(
        ApprovalStep(
            write.block,
            write.asked,
            waits(write.block)
            if write.asked
            else f"Nothing waits for an Approver on each run before {_made(write.block)} is made.",
        )
        for write in asked
        if write.ours
    )


def _approvers(count: int) -> str:
    return "an Approver" if count == 1 else f"{count} Approvers, one after the other,"


def _made(write: str) -> str:
    return WHAT_IS_WRITTEN.get(write, "each change")


def check_draft(
    laid: Mapping[str, Any],
    error_workflow: str,
    time_zone: str,
    known: KnownOptions | None = None,
) -> Checked | DraftRefused:
    """The checker grades the layout as the Planner laid it out, and adds nothing to it. Only a
    layout that grades Safe is kept."""
    try:
        changes = bool(writes(laid))
        steps = approval_steps(laid)
    except Unreadable as unreadable:
        return DraftRefused((Finding("unreadable", None, str(unreadable)),))
    graded = grade(laid, error_workflow, time_zone, known)
    if graded.grade != "can_run":
        return DraftRefused(graded.stops)
    lines: list[tuple[LineKind, str]] = [("check", FIT)]
    if changes:
        lines.append(("status", CHECKING))
    lines.extend(("note", added_line(step.write)) for step in steps if step.kept)
    lines.extend(("note", not_run_in_tests(name)) for name in skipped_in_tests(laid))
    return Checked(dict(laid), graded, tuple(lines))


STARTS_FIRST: tuple[BlockKind, ...] = ("schedule", "start", "manual", "error")
BRANCH_EXITS = ("true", "false")


def blocks_of(document: Mapping[str, Any]) -> list[N8nBlockView]:
    """The blocks in the order a run meets them: the blocks that start a run, the schedule
    first, then each path in exit order, so the way to the write comes before the quiet end. A
    block no run reaches comes last. Sticky notes are not blocks a run meets."""
    try:
        flow = read_flow(document)
    except Unreadable:
        return []
    starts = [b.name for kind in STARTS_FIRST for b in flow.of_kind(kind)]
    order: dict[str, None] = dict.fromkeys(starts)
    stack = [edge.target for name in reversed(starts) for edge in reversed(flow.after(name))]
    while stack:
        name = stack.pop()
        if name in order:
            continue
        order[name] = None
        stack.extend(edge.target for edge in reversed(sorted(flow.after(name), key=_exit)))
    order.update(dict.fromkeys(flow.blocks))
    views: list[N8nBlockView] = []
    for name in order:
        block = flow.blocks[name]
        seen = face(block.type, block.version, block.parameters)
        if seen.kind == "note":
            continue
        kind = view_kind(seen, block.type)
        exits = ASK_EXITS if kind == "ask" else BRANCH_EXITS if kind == "branch" else ()
        views.append(
            N8nBlockView(
                name=name,
                kind=kind,
                badge="ours" if seen.ours else "n8n",
                tag=tag_of(seen, kind),
                next=[
                    N8nExitView(
                        exit=exits[edge.exit] if edge.exit < len(exits) else None, to=edge.target
                    )
                    for edge in flow.after(name)
                ],
            )
        )
    return views


def view_kind(seen: Face, node_type: str) -> N8nBlockKind:
    """A sticky note, a data block, a system block and one of n8n's own blocks the checker can't
    describe are all other to the run line, which tells them apart by their tag. Off is only a
    block that can't run on this platform: one n8n never loads, or one the platform holds."""
    match seen.kind:
        case None:
            return "other" if runs_here(node_type) and not seen.ours else "off"
        case "note" | "shape" | "system":
            return "other"
        case known:
            return known


def tag_of(seen: Face, kind: N8nBlockKind) -> str | None:
    return CANT_DESCRIBE if seen.kind is None and kind == "other" else seen.tag


def _exit(edge: Edge) -> int:
    return edge.exit
