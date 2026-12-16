"""Code grades each scenario (ADR 0054, section 5, and spike S7). It reads two records: the
gateway's record of the simulated run (each call, what was proposed, what Ask an Approver got and
what the write would have made) and n8n's record of the execution (its status, which blocks ran,
and the block and words of a failure). The model never grades. Its words, from PR 6, only help
the reader.

What code expects of each kind:

- Happy path: it reaches the yes, and asks to make every change proposed, each the one its
  Propose a change block names.
- Nothing new: it ends with nothing proposed, nobody asked and nothing written.
- Source not found, and Timeout: a block the scenario played that way stops it, with words, and
  nothing is written. At one of n8n's own blocks, a timeout's words are ones the troubleshooter
  names (block_sources.source_stop).
- Approver says no: it ends as Declined, with nothing written.
- Odd data: it ends in one of the cases above, never in a failure with no reason. A stop
  counts only with our own words, or words the troubleshooter names: a block that throws on the
  odd data fails.

A version with no write, or no Ask for a yes, proposes a change only when its data and its blocks
lead it to one, so code doesn't hold it to the yes (walk 8, 4 Dec 2026). A version has no write
whenever the safety checker finds no known write step in it (`known_writes`, ADR 0055, amended
6 Dec 2026): our Make the approved changes and Propose a change, an Agent that can propose, and
every other block the deploy record names as a change, such as a Jira create, a post an
expression aims or words, a block turned off or one the class file doesn't know, though no run of
it ever asks our gateway to write (the Fable review of W10a, major 1). HTTP Request, Code, a post
with its place and words written out, and a trigger named only because it registers are no known
write step, so practice doesn't show that a run reaches the Ask before one of them. Its happy
path and its "Approver says no" pass when the run ends as the version says: at the yes, declined,
run to the end or with nothing to approve, with each change it proposed the one its block names.
A failure still fails, so a fix of a version with no write passes once the run gets past where it
stopped. Its "Approver says no" must still end as Declined when one of its steps asks with
nothing proposed, as one with nothing before it that proposes does, or one before n8n's own
change, HTTP Request and Code included, since every run is asked there (walk 9, major M1).

Whatever the kind, a run that asks to write with no yes fails. A pinned block never counts as run,
since n8n shows it as run although it never ran. It is listed as not tried, with why.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from platform_api.monitoring import missing_field_words, stop_words
from platform_api.orchestration.block_sources import source_stop
from platform_api.orchestration.n8n import ExecutionRecord
from platform_api.orchestration.node_classes import OURS
from platform_api.orchestration.scenarios import (
    NotTried,
    Played,
    ScenarioKind,
    SimulationPlan,
    Staged,
)
from platform_api.orchestration.simulated_calls import SimulatedRun

type Verdict = Literal["passed", "failed", "not_tried"]
type Ending = Literal[
    "reached_yes",
    "finished",
    "nothing_new",
    "declined",
    "no_answer",
    "stopped",
    "failed",
    "wrong_write",
    "did_not_end",
]

WAIT_LIMIT_SECONDS: Final = 120
"""How long code waits for one scenario's run to end."""
GRADE_RULE: Final = "2026-12-13"
"""The grade a practice result keeps, as of the day it last changed: on 12 Dec 2026 a case that
turned away from the approval step names where it turned, and on 13 Dec 2026 a release check's
Nothing new to report runs on to its end past the Version checker (I27). Change it whenever the
grade or code's cases change, so each result an older grade graded is tried again."""
ENDED: Final = frozenset({"success", "error", "crashed", "canceled"})
AFTER_WRITE: Final = "Practice never writes, so a block after a write never runs."
OUT_OF_REACH: Final = "No case can reach it, as practice has nothing for “{read}” to read."
FORGOTTEN_RUN: Final = "Practice no longer keeps this run."
NOT_PLAYED: Final = "No block here can play this case, so it was not tried."
EXPECTED: Final[Mapping[ScenarioKind, str]] = {
    "happy_path": "It reaches the approval step with the expected change.",
    "nothing_new": "It ends with nothing new to report, and proposes nothing.",
    "source_not_found": "It stops with a reason when the source is not found, and writes nothing.",
    "timeout": "It stops with a reason when the source is too slow, and writes nothing.",
    "approver_says_no": "It ends as Declined, with nothing written.",
    "odd_data": "It ends in one of the cases above, never in a failure with no reason.",
}
NO_WRITE_ENDINGS: Final[Mapping[ScenarioKind, tuple[Ending, ...]]] = {
    "happy_path": ("reached_yes", "finished", "nothing_new"),
    "approver_says_no": ("declined", "finished", "nothing_new"),
}
"""How a version with no write may end in the cases about the yes: as the version says."""
ASKED_ENDINGS: Final[frozenset[Ending]] = frozenset({"reached_yes", "declined"})
"""The endings only a version with an Ask an Approver step can reach."""
ENDS_AS: Final[Mapping[Ending, str]] = {
    "reached_yes": "reaches the approval step",
    "finished": "runs to the end",
    "nothing_new": "ends with nothing new",
    "declined": "ends as Declined",
}


def _no_write_endings(plan: SimulationPlan, kind: ScenarioKind) -> tuple[Ending, ...]:
    """The endings code passes a case about the yes at, for a version with no write: only those
    the version can reach, so a version with no Ask an Approver step never ends at the yes."""
    endings = NO_WRITE_ENDINGS[kind]
    if plan.having("ask"):
        return endings
    return tuple(ending for ending in endings if ending not in ASKED_ENDINGS)


def _ends_in(endings: Sequence[Ending]) -> str:
    *first, last = (ENDS_AS[ending] for ending in endings)
    return f"It {', '.join(first)}, or {last}."


WITH_A_REASON: Final[frozenset[Ending]] = frozenset(
    {"reached_yes", "finished", "nothing_new", "declined", "stopped"}
)


@dataclass(frozen=True)
class Graded:
    name: str
    kind: ScenarioKind
    verdict: Verdict
    expected: str
    happened: str
    ran: tuple[str, ...]
    """The blocks that ran, pinned ones left out."""
    not_tried: tuple[NotTried, ...]
    ending: Ending | None = None
    """How code read the run's end. None for a scenario that never ran."""
    stopped_at: str | None = None
    """The block that stopped the run, when one did."""
    plays: tuple[Played, ...] = ()
    """How the scenario played each block other than as recorded."""
    reached: tuple[str, ...] = ()
    """What the run reached, from the gateway's record and n8n's (reach.py)."""
    turned_at: str | None = None
    """For a case that had to reach the approval step and failed as its run ended before it, the
    last block whose exit led the run away from it, as an IF that took its other exit."""

    @property
    def step(self) -> str | None:
        """The block a refinement may change for this case: where its run stopped, or where it
        turned away from the approval step it had to reach (walk of 12 Dec 2026)."""
        return self.stopped_at or self.turned_at


@dataclass(frozen=True)
class Coverage:
    """The coverage gaps code finds (ADR 0054, section 7)."""

    not_reached: tuple[str, ...]
    """Blocks that could run in a simulation, but no scenario reached."""
    not_tried: tuple[NotTried, ...]
    """Blocks no simulation runs: pinned ones, those after a write, and those no case can reach
    (`out_of_reach`)."""
    kinds_without_a_scenario: tuple[ScenarioKind, ...]


@dataclass(frozen=True)
class _Seen:
    ending: Ending
    happened: str
    at: str | None = None
    """The block that stopped it."""
    named: bool = False
    """Whether the stop is in our own words, or words the troubleshooter names."""
    said: str = ""
    """The words of the stop."""


def _changes(count: int) -> str:
    return f"{count} change" + ("" if count == 1 else "s")


def _seen(
    plan: SimulationPlan,
    run: SimulatedRun | None,
    execution: ExecutionRecord | None,
    true_to_life: frozenset[str],
) -> _Seen:
    if execution is None or execution.status not in ENDED:
        return _Seen("did_not_end", f"It did not end within {WAIT_LIMIT_SECONDS} seconds.")
    if run is None:
        return _Seen("failed", FORGOTTEN_RUN)
    for gone in execution.missing:
        # n8n goes on with nothing in the field's place, and a real run is stopped for it.
        fed_by = plan.fed_by.get(gone.block, frozenset[str]())
        if (fed_by if gone.source in fed_by else {gone.source}) <= true_to_life:
            said = missing_field_words(gone.block, gone.field, gone.source)
            return _Seen("stopped", said, gone.block, named=True, said=said)
    written = run.would_have_written
    if written is not None and run.approver != "yes":
        return _Seen("wrong_write", "It asked to make changes without approval from an Approver.")
    if written is not None and written < len(run.proposed):
        proposed = len(run.proposed)
        made = f"It would have made {written} of the {proposed} changes proposed."
        return _Seen("wrong_write", made)
    match execution.status:
        case "crashed":
            return _Seen("failed", "n8n crashed while it ran.")
        case "canceled":
            return _Seen("failed", "n8n canceled it.")
        case "error":
            return _stopped(plan, run, execution)
        case _:
            return _ended(run)


def _stopped(plan: SimulationPlan, run: SimulatedRun, execution: ExecutionRecord) -> _Seen:
    at = execution.failed_node
    block = None if at is None else plan.block(at)
    words = (execution.error or "").strip()
    if block is not None and block.role == "write" and run.would_have_written is not None:
        made = _changes(run.would_have_written)
        happened = (
            f"It reached the approval step and would have made {made}, which the simulation "
            "refused."
        )
        return _Seen("reached_yes", happened, at)
    if at is None or block is None:
        return _Seen("failed", _unnamed(execution, words))
    if block.node_type.startswith(OURS):
        stop = source_stop(at, execution.failed_block, words)
        if stop is not None:
            # A place not found, in the words a real run's stop says it with (failure_words).
            said = stop_words(stop)
            return _Seen("stopped", f"“{at}” stopped it: {said}", at, named=True, said=said)
        # The gateway's own words, as n8n shows only its status for an answer to try again.
        said = next((c.detail for c in reversed(run.calls) if c.block == at and c.detail), words)
        if said:
            return _Seen("stopped", f"“{at}” stopped it: {said}", at, named=True, said=said)
    if not words:
        return _Seen("failed", f"It failed at “{at}” with no words for why.", at)
    if block.role in ("read", "notice") and block.mode != "pinned":
        stop = source_stop(at, execution.failed_block, words)
        said = words if stop is None else stop_words(stop)
        named = stop is not None
        return _Seen("stopped", f"“{at}” stopped it: {said}", at, named=named, said=said)
    return _Seen("failed", _n8n_said(at, words), at)


def _n8n_said(at: str, words: str) -> str:
    """A failure with no reason of ours: the block, then n8n's own words, with one full stop and
    curly apostrophes between letters (W16h B1)."""
    said = re.sub(r"(?<=\w)'(?=\w)", "’", words.strip()).rstrip(".")
    return f"It failed at “{at}”. n8n said: {said}."


def _unnamed(execution: ExecutionRecord, words: str) -> str:
    """A failure n8n names no block for, by what n8n's record does say: whether any block ran,
    and n8n's own words, such as its refusal to run a workflow whose blocks have issues."""
    ran = list(execution.ran)
    if not ran:
        lead = "n8n stopped it before any block ran"
        return f"{lead}, and said: {words}" if words else f"{lead}, and gave no reason."
    lead = f"It failed after “{ran[-1]}”"
    if words:
        return f"{lead}, at a block n8n doesn’t name. n8n said: {words}"
    return f"{lead}, and n8n gave no block or reason."


def _ended(run: SimulatedRun) -> _Seen:
    match run.approver:
        case "no":
            return _Seen("declined", "It ended as Declined, with nothing written.")
        case "no_answer":
            return _Seen("no_answer", "It ended with no answer from an Approver.")
        case "yes":
            made = _changes(len(run.proposed))
            return _Seen("reached_yes", f"It reached the approval step with {made} proposed.")
        case None if not run.proposed:
            return _Seen("nothing_new", "It ended with nothing new and proposed nothing.")
        case None:
            return _Seen("finished", "It ran to the end.")


def _literal(value: object) -> str | None:
    """A parameter as the block writes it out. None for an expression, which could be anything."""
    return value if isinstance(value, str) and not value.startswith("=") else None


def _wrong_change(plan: SimulationPlan, run: SimulatedRun) -> str | None:
    for change in run.proposed:
        block = plan.block(change.block)
        if block is None or block.role != "propose":
            continue
        action, place = (_literal(block.parameters.get(k)) for k in ("action", "place"))
        said = f"“{change.block}” proposed"
        if action is not None and change.action != action:
            return f"{said} {change.action}, but the block names {action}."
        if place is not None and change.place != place:
            return f"{said} a change in {change.place}, but the block names {place}."
    return None


_GATEWAY_SERVES: Final[Mapping[ScenarioKind, str]] = {
    "source_not_found": "not_found",
    "timeout": "timeout",
}
_GITHUB_PLAYS: Final[Mapping[ScenarioKind, str]] = {
    "source_not_found": "not_found",
    "timeout": "drop",
}


def _played(staged: Staged, plan: SimulationPlan) -> frozenset[str]:
    """The blocks the scenario played as not found, or as too slow, for its kind."""
    played = {
        name
        for name, answer in staged.gateway.blocks.items()
        if answer.serve == _GATEWAY_SERVES[staged.kind]
    }
    if staged.github is not None and staged.github.mode == _GITHUB_PLAYS[staged.kind]:
        played |= {b.name for b in plan.reads if b.mode == "mock" and b.mock == "github"}
    return frozenset(played)


def _problem(
    plan: SimulationPlan,
    staged: Staged,
    run: SimulatedRun | None,
    seen: _Seen,
    ran: tuple[str, ...],
) -> str | None:
    """None when the run is what the kind expects, else the words of what happened instead."""
    match staged.kind:
        case "happy_path" | "approver_says_no" if _as_the_version_says(plan, staged.kind, ran):
            if seen.ending not in _no_write_endings(plan, staged.kind):
                return seen.happened
            return _wrong_change(plan, run) if seen.ending == "reached_yes" and run else None
        case "happy_path":
            if seen.ending != "reached_yes" or run is None:
                return seen.happened
            if plan.having("write") and run.would_have_written is None:
                return "It reached the approval step, but never asked to make the changes."
            return _wrong_change(plan, run)
        case "nothing_new":
            return None if seen.ending == "nothing_new" else seen.happened
        case "source_not_found" | "timeout":
            if seen.ending != "stopped" or seen.at not in _played(staged, plan):
                return seen.happened
            block = plan.block(seen.at)
            own = block is not None and not block.node_type.startswith(OURS)
            if staged.kind == "timeout" and own and not seen.named:
                return f"“{seen.at}” stopped it, but not as a slow source: {seen.said}"
            return None
        case "approver_says_no":
            return None if seen.ending == "declined" else seen.happened
        case "odd_data" if seen.ending == "stopped" and not seen.named:
            return _n8n_said(seen.at or "", seen.said)
        case "odd_data":
            return None if seen.ending in WITH_A_REASON else seen.happened


def _writes(plan: SimulationPlan) -> bool:
    """Whether the version asks for a yes and has a known write step, so its happy path must reach
    the yes."""
    return bool(plan.having("ask")) and bool(plan.known_writes)


def _as_the_version_says(plan: SimulationPlan, kind: ScenarioKind, ran: tuple[str, ...]) -> bool:
    """Whether a case about the yes may end as the version says, not only at the yes: the version
    has no write, and for "Approver says no", the run reached no step that asks with nothing
    proposed, whose No exit the case must then take."""
    if kind == "approver_says_no" and plan.asks_with_nothing_proposed.intersection(ran):
        return False
    return not _writes(plan)


def grade(
    plan: SimulationPlan,
    staged: Staged,
    run: SimulatedRun | None,
    execution: ExecutionRecord | None,
) -> Graded:
    """One scenario's verdict, from the gateway's record and n8n's."""
    seen = _seen(plan, run, execution, staged.true_to_life)
    pinned = {b.name for b in plan.blocks if b.mode == "pinned"}
    ran = () if execution is None else tuple(n for n in execution.ran if n not in pinned)
    failed = seen.ending in ("failed", "wrong_write", "did_not_end")
    problem = seen.happened if failed else _problem(plan, staged, run, seen, ran)
    expected = EXPECTED[staged.kind]
    if _as_the_version_says(plan, staged.kind, ran) and staged.kind in NO_WRITE_ENDINGS:
        # Named from the endings code passes the case at, so the words never promise other
        # than the grade (walk 10, minor 3, and walk 12).
        expected = _ends_in(_no_write_endings(plan, staged.kind))
    verdict: Verdict = "passed" if problem is None else "failed"
    happened = seen.happened if problem is None else problem
    stopped_at = seen.at if seen.ending in ("stopped", "failed") else None
    turned = _turned_at(plan, staged.kind, seen.ending, ran) if verdict == "failed" else None
    if verdict == "failed" and seen.ending == "finished" and happened == seen.happened and ran:
        # A bare "It ran to the end." on a failed case leaves out the way it took (walk, 12 Dec).
        way = f"turning away at “{turned}”" if turned is not None else f"last at “{ran[-1]}”"
        happened = f"It ran to the end, {way}."
    return Graded(
        staged.name,
        staged.kind,
        verdict,
        expected,
        happened,
        ran,
        staged.not_tried,
        seen.ending,
        stopped_at,
        staged.plays,
        turned_at=turned,
    )


def _turned_at(
    plan: SimulationPlan, kind: ScenarioKind, ending: Ending, ran: tuple[str, ...]
) -> str | None:
    """Where a case about the yes, whose run ended with no Ask an Approver step run, turned away
    from one: the last block that ran and sent the run on only to a block with no way to the
    step. A block that sent it toward the step too chose nothing, and a run that ended as a read
    found nothing took no such exit, so neither is named: a fix never changes a read for what
    its data held."""
    if kind not in ("happy_path", "approver_says_no") or ending not in ("finished", "nothing_new"):
        return None
    if any(block.name in ran for block in plan.having("ask")):
        return None
    went = set(ran)
    turned = [
        name
        for name in ran
        if (fork := plan.forks.get(name)) and fork.away & went and not fork.toward & went
    ]
    return turned[-1] if turned else None


def not_tried(staged: Staged) -> Graded:
    """A scenario no block could play, which never ran."""
    expected = EXPECTED[staged.kind]
    return Graded(
        staged.name,
        staged.kind,
        "not_tried",
        expected,
        NOT_PLAYED,
        (),
        staged.not_tried,
        plays=staged.plays,
    )


def coverage(
    plan: SimulationPlan,
    results: Sequence[Graded],
    kinds: Sequence[ScenarioKind],
    out_of_reach: Mapping[str, str] | None = None,
) -> Coverage:
    """`out_of_reach` is each block no case can reach, with the read in front of it that reads
    nothing (scenarios.out_of_reach). Such a block is one practice didn't run, never one a new
    case could reach, so a refinement isn't offered for it (walk of 12 Dec 2026)."""
    behind = out_of_reach or {}
    reached = {name for graded in results for name in graded.ran}
    pinned = [NotTried(b.name, b.why or "") for b in plan.blocks if b.mode == "pinned"]
    after = [
        NotTried(b.name, AFTER_WRITE)
        for b in plan.blocks
        if b.name in plan.after_write and b.mode != "pinned"
    ]
    could_run = [
        b.name
        for b in plan.blocks
        if b.role != "idle" and b.mode != "pinned" and b.name not in plan.after_write
    ]
    starved = [
        NotTried(name, OUT_OF_REACH.format(read=behind[name]))
        for name in could_run
        if name in behind and name not in reached
    ]
    given = {graded.kind for graded in results}
    return Coverage(
        tuple(name for name in could_run if name not in reached and name not in behind),
        (*pinned, *after, *starved),
        tuple(kind for kind in kinds if kind not in given),
    )
