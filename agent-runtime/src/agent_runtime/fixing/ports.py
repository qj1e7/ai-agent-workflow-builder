"""What the coordinator hands work to (ADR 0055, section 3), each behind a port.

The AI troubleshooter, the Fix drafter and the Scenario writer are sub-agents. The simulation, the
scope check, the checker and the store of revisions are code. The Fix drafter
(`fixing/drafter.py`) and the scope check (`fixing/scope.py`) are built. The Scenario writer, the
simulation, the checker and the recorder are platform-api's (`fixing/platform_parts.py`). None
of them writes to a real system or a live workflow. Each takes data and gives data back, and the
coordinator's code checks what comes back before the model reads it.

Every port but the scope check, which is pure code, gets `seconds`: what is left before the fix's
deadline. It must stop by then. The coordinator stops waiting for it at the deadline anyway. The
Fix drafter, the Scenario writer, the simulation and the checker also get `dollars_left`, what is
left of the fix's cost cap as code counts it, and ask no model the fix can't pay for."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Literal, Protocol

from pydantic import Field, JsonValue, StringConstraints

from agent_runtime.contract import (
    CauseFound,
    NoteKind,
    RunBlockName,
    ScenarioKind,
    WireModel,
    WorkflowPlan,
)
from agent_runtime.fixing.events import FixRecorder, FixWidening

type ScenarioName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]


class Scenario(WireModel):
    """A situation to try a version in (ADR 0054), in the simulation's schema: its kind, and how
    each block that reads, and each Agent block, is served. The plays are the simulation's to
    check. Code checks only that each block it names is a block of the version."""

    name: ScenarioName
    kind: ScenarioKind
    reads: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue], max_length=100)
    agents: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue], max_length=100)

    def blocks(self) -> set[str]:
        return {*self.reads, *self.agents}


type Verdict = Literal["passed", "failed", "not_tried"]
type Reach = Annotated[str, StringConstraints(min_length=1, max_length=300)]


class ScenarioNote(WireModel):
    """The explainer's picks for one failure, which code checked against the scenario's facts."""

    block: RunBlockName
    kind: NoteKind
    source: RunBlockName | None = None


class ScenarioResult(WireModel):
    """One scenario's grade, as the simulation's grader gives it. A scenario that is not tried
    doesn't apply."""

    name: str
    verdict: Verdict
    step: str | None = Field(default=None, description="The block where it failed, if it did.")
    why: str | None = Field(default=None, max_length=40, description="The grader's reason code.")
    ran: list[str] = Field(
        default_factory=list[str],
        max_length=200,
        description="The blocks that ran, pinned ones left out.",
    )
    reached: list[Reach] = Field(
        default_factory=list[str],
        max_length=200,
        description="What the run reached, from the gateway's and n8n's records, such as "
        "read:github_releases, mock:github or host:example.com.",
    )
    note: ScenarioNote | None = Field(
        default=None, description="The explainer's picks, when its model was asked."
    )


class Simulated(WireModel):
    results: list[ScenarioResult]
    not_reached: list[str] = Field(
        default_factory=list[str], description="Blocks no scenario reached: a gap in coverage."
    )
    named: list[Reach] = Field(
        default_factory=list[str],
        max_length=200,
        description="What the version names in plain values, in the words `reached` uses.",
    )


@dataclass(frozen=True)
class FixDraftRequest:
    """One round's ask of the Fix drafter: change only `change_only`, inside the failed part of
    the stopped version, with the scenarios that failed in the round before and why."""

    stopped: WorkflowPlan
    cause: CauseFound
    change_only: tuple[str, ...]
    failed: tuple[ScenarioResult, ...]
    round: int
    of_a_draft: bool = False
    """A refinement of a drafted workflow's Check: `stopped` is the draft as the Check tried it,
    and `cause` names the blocks where a scenario failed on it."""
    fields: Mapping[str, Sequence[str]] = field(default_factory=dict[str, Sequence[str]])
    """The names of the fields each read passed on when the run stopped, never their values."""


type NotDrafted = Literal["not_in_catalogue", "no_answer"]

type ChangeValue = str | int | float | bool | None
"""A value a change sets: one value, never an object or a list."""


@dataclass(frozen=True)
class FixChange:
    """One value the Fix drafter sets (ADR 0055, amended 12 Dec 2026): in `block`, at `path` in
    its parameters, as conditions.conditions[0].operator.operation."""

    block: str
    path: str
    value: ChangeValue


type FixChanges = tuple[FixChange, ...]
"""What the Fix drafter proposes. Code applies it to the stopped version, which gives every
other block, wire, setting and the name."""


@dataclass(frozen=True)
class Inside:
    """The change stays inside the blocks named. `changed` names the blocks it changed, and `plan`
    is the draft as the check read it, which is the one that goes on to be simulated and stored."""

    changed: tuple[str, ...]
    plan: WorkflowPlan


@dataclass(frozen=True)
class Widened:
    by: FixWidening
    at: tuple[str, ...] = field(default=(), compare=False)
    """Where the draft differs from the stopped version, by block and parameter path with no
    value, for the log. It never changes what the check found."""
    plan: WorkflowPlan | None = field(default=None, compare=False)
    """The version the changes made, when code could make one, which a fix keeps as refused."""


type Scope = Inside | Widened


@dataclass(frozen=True)
class StoredRevision:
    version: int
    digest: str


class Troubleshooter(Protocol):
    """Names the cause and the failed part of the stopped run, or looks again at one block."""

    def find_cause(self, look_at: str | None, seconds: float) -> CauseFound | None: ...


class FixDrafter(Protocol):
    """Proposes the changes to the stopped version, in `request.change_only` alone."""

    def draft(
        self, request: FixDraftRequest, seconds: float, dollars_left: Callable[[], float]
    ) -> FixChanges | NotDrafted: ...


class ScenarioWriter(Protocol):
    """Writes scenarios for the version, or more that reach the blocks in `cover`."""

    def write(
        self,
        version: WorkflowPlan,
        cover: Sequence[str],
        seconds: float,
        dollars_left: Callable[[], float],
    ) -> list[Scenario] | None: ...


class Simulation(Protocol):
    """Runs scenarios on a version in the simulation n8n, which holds no real key (ADR 0054)."""

    def run(
        self,
        version: WorkflowPlan,
        scenarios: Sequence[Scenario],
        seconds: float,
        dollars_left: Callable[[], float],
    ) -> Simulated | None: ...


class ScopeCheck(Protocol):
    """Code's check that a fixed version changes only the blocks the coordinator named, which are
    all in the failed part of the stopped one."""

    def apply(
        self, stopped: WorkflowPlan, changes: FixChanges, change_only: Sequence[str]
    ) -> Scope:
        """The stopped version with the changes set, or why they widen it."""
        ...

    def check(
        self, stopped: WorkflowPlan, fixed: WorkflowPlan, change_only: Sequence[str]
    ) -> Scope: ...


class Checker(Protocol):
    """The platform's grade of a version: the node allow list and the safety checker."""

    def passes(
        self, version: WorkflowPlan, seconds: float, dollars_left: Callable[[], float]
    ) -> bool: ...


class Revisions(Protocol):
    """Stores a fixed version under the fix's id, with the cause code confirmed. It waits for a
    yes only once the fix's proposal names it. It turns nothing on and approves nothing. For a
    refinement it keeps a new revision of the drafted workflow, which goes through the normal
    Check, and the cause is None when no scenario failed on the draft it hands in unchanged."""

    def store(
        self, fixed: WorkflowPlan, cause: CauseFound | None, seconds: float
    ) -> StoredRevision: ...

    def keep_refused(
        self, refused: WorkflowPlan, cause: CauseFound | None, by: FixWidening, seconds: float
    ) -> None:
        """Keeps the draft code's scope check refused, with the cause the Fix drafter was asked
        to fix and how the draft widened the change, so the refusal can be checked later (P3).
        It is never a version and never runs."""
        ...


@dataclass(frozen=True)
class FixParts:
    """Everything a fix hands work to, and the recorder its events go to."""

    troubleshooter: Troubleshooter
    drafter: FixDrafter
    scenario_writer: ScenarioWriter
    simulation: Simulation
    scope: ScopeCheck
    checker: Checker
    revisions: Revisions
    recorder: FixRecorder
