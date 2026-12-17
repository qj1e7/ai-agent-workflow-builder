"""The lines of AI usage: what a model call counts for, in a month read from Langfuse and in a day
saved before its traces are deleted (ADR 0050)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from platform_api.monitoring.langfuse_calls import CallGroup, Tally
from platform_api.shared import RunId, UseCaseId

RUN_TRACES: Final = frozenset({"agent-run", "fix"})
"""The agent runtime's traces of an agent's step in a run, and of a fix for a stopped run. Their
session is the run's id."""
CHAT_TRACE: Final = "planner-turn"
"""The agent runtime's trace of one Planner answer. Its session is the chat's id."""

type Kind = Literal["workflow", "planner_chat", "judge", "untied"]


@dataclass(frozen=True)
class UsageLine:
    kind: Kind
    use_case_id: UseCaseId | None
    model: str | None
    failed: bool
    without_price: bool
    """Tokens that cost nothing at all, the sign of a model Langfuse holds no price for."""


type Usage = Mapping[UsageLine, Tally]


def runs_in(ours: Mapping[CallGroup, Tally]) -> set[RunId]:
    return {RunId(g.session) for g in ours if g.trace in RUN_TRACES and g.session}


def usage_lines(
    ours: Mapping[CallGroup, Tally],
    judges: Mapping[CallGroup, Tally],
    workflow_of: Mapping[RunId, UseCaseId],
) -> dict[UsageLine, Tally]:
    """Each call in one line only, so the total is the sum of the lines."""
    lines: dict[UsageLine, Tally] = {}
    for group, tally in ours.items():
        kind: Kind = "planner_chat" if group.trace == CHAT_TRACE else "untied"
        use_case_id = None
        if group.trace in RUN_TRACES and group.session:
            use_case_id = workflow_of.get(RunId(group.session))
            kind = kind if use_case_id is None else "workflow"
        _add(lines, _line(kind, use_case_id, group, tally), tally)
    for group, tally in judges.items():
        _add(lines, _line("judge", None, group, tally), tally)
    return lines


def added(first: Usage, second: Usage) -> dict[UsageLine, Tally]:
    lines = dict(first)
    for line, tally in second.items():
        _add(lines, line, tally)
    return lines


def _line(kind: Kind, use_case_id: UseCaseId | None, group: CallGroup, tally: Tally) -> UsageLine:
    without_price = (
        bool(tally.calls_without_cost and tally.tokens_in + tally.tokens_out)
        and not group.failed
        and not tally.cost
    )
    return UsageLine(kind, use_case_id, group.model, group.failed, without_price)


def _add(lines: dict[UsageLine, Tally], line: UsageLine, tally: Tally) -> None:
    lines[line] = lines.get(line, Tally()) + tally
