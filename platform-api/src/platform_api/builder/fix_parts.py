"""What platform-api answers for a fix (ADR 0055, PR 5 and PR 6).

The coordinator runs in the agent runtime, which holds no simulation secret and can't reach the
simulation gateway (ADR 0054, "What the link chose"). So it asks platform-api, for one fix on one
stopped run, for four things:

- scenarios for the stopped version: code's template for each kind that applies, or, with
  Simulation mode's model turned on and the fix able to pay for it, the Scenario writer's;
- a simulation of a plan in those scenarios, with each run's grade, where it stopped, why, and
  what it reached, and, with the model on and paid for, the explainer's picks for each failure;
- the checker's grade of a plan;
- one of the fix's events, written on the stopped run.

Each plan is laid out first as any drafted plan is, with the yes before each write and the
platform's keys, so the simulation and the checker see what an Approver would approve. Nothing
here writes to a real system, stores a version, or turns anything on.

Each call carries a token for one fix on one stopped run. It ends a few minutes after the fix's
deadline, since after the deadline the hand-back for time is still written.

platform-api counts the Scenario writer's and the explainer's model calls for each fix itself
(MOST_CALLS), whatever the runtime says the fix can pay for, and keeps each simulation it ran
with its plan, so a fix is stored only once a simulation here passed it (`fixes.py`)."""

import asyncio
import hashlib
import hmac
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Final, Literal, Protocol, cast

import httpx
from pydantic import Field, StringConstraints

from platform_api.builder.layout import DraftedLayout, lay_out_drafted
from platform_api.builder.stopped_reads import serving
from platform_api.monitoring import FixData, FixRefused
from platform_api.orchestration import (
    DIDNT_ANSWER,
    DONT_FIT,
    CauseFound,
    CoverBlock,
    FailureNote,
    KnownOptions,
    N8nError,
    NotSimulated,
    PlanOut,
    ResultOut,
    Sample,
    ScenarioSpec,
    SimulationOut,
    WorkflowPlan,
    attach_keys,
    grade,
    never_proposes,
    version_of,
)
from platform_api.shared import RunId
from platform_api.wire import WireIn, WireModel

log = logging.getLogger(__name__)

FIX_TOKEN_HEADER: Final = "X-Fix-Token"
FIX_TOKEN_GRACE: Final = timedelta(minutes=5)
"""How long a fix's token lasts after its deadline, so the hand-back for time can be written."""
MOST_SECONDS: Final = 20 * 60
MOST_SCENARIOS: Final = 20
"""As many as the coordinator holds in one fix, its replay of the stop included."""
type ModelCall = Literal["writer", "explainer"]
MOST_CALLS: Final[Mapping[ModelCall, int]] = {"writer": 3, "explainer": 4}
"""The model calls one fix, or one refinement, may make here: the Scenario writer once for its
first scenarios and twice more to reach blocks no scenario reached, and the explainer a few
times, at most one for each simulation of a draft."""
NOT_HERE: Final = "Practice copies aren’t available here."
"""The Check card's words for a platform with no simulation gateway (ADR 0054, PR 7)."""

type FixId = Annotated[str, StringConstraints(pattern=r"^fix_[0-9A-Za-z]{1,40}$")]
type Document = dict[str, Any]


def fix_token(key: str, run_id: str, fix_id: str, ends_by: datetime) -> str:
    """The token for one fix on one stopped run, which ends FIX_TOKEN_GRACE after its deadline."""
    expires = int((ends_by + FIX_TOKEN_GRACE).timestamp())
    return f"{expires}.{_signature(key, run_id, fix_id, expires)}"


def fix_token_ok(key: str, run_id: str, fix_id: str, token: str, now: datetime) -> bool:
    expires_text, dot, signature = token.partition(".")
    if dot != "." or not expires_text.isdigit():
        return False
    expires = int(expires_text)
    if int(now.timestamp()) >= expires:
        return False
    return hmac.compare_digest(signature, _signature(key, run_id, fix_id, expires))


def _signature(key: str, run_id: str, fix_id: str, expires: int, what: str = "fix") -> str:
    message = f"{what}|{run_id}|{fix_id}|{expires}".encode()
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


def refine_token(
    key: str, drafted_id: str, fix_id: str, ends_by: datetime, what: str = "refine"
) -> str:
    """The token for one refinement of one drafted workflow's Check (ADR 0054, section 7), or
    with `what` CHANGE_REFINE of one change's candidate (ADR 0055, amended 9 Dec 2026). It is
    signed for that kind of refinement, so it never opens a fix's routes or the other kind's,
    and theirs never open these."""
    expires = int((ends_by + FIX_TOKEN_GRACE).timestamp())
    return f"{expires}.{_signature(key, drafted_id, fix_id, expires, what)}"


CHANGE_REFINE: Final = "refine_change"


def refine_token_ok(
    key: str, drafted_id: str, fix_id: str, token: str, now: datetime, what: str = "refine"
) -> bool:
    expires_text, dot, signature = token.partition(".")
    if dot != "." or not expires_text.isdigit():
        return False
    expires = int(expires_text)
    if int(now.timestamp()) >= expires:
        return False
    expected = _signature(key, drafted_id, fix_id, expires, what)
    return hmac.compare_digest(signature, expected)


# What the coordinator sends and gets back


Seconds = Annotated[float, Field(gt=0, le=MOST_SECONDS)]


class FixScenariosIn(WireIn):
    version: WorkflowPlan = Field(description="The stopped version, with each key kept out.")
    cover: list[str] = Field(
        default_factory=list[str],
        max_length=100,
        description="Blocks no scenario reached, for the Scenario writer to reach. Without its "
        "model, code's templates can't aim at a block, so the answer holds no scenario.",
    )
    may_ask_model: bool = Field(
        default=False,
        description="Whether the fix can still pay for the writer's call at its most.",
    )
    within_seconds: Seconds


class FixScenariosOut(WireModel):
    scenarios: list[ScenarioSpec]
    asked_model: bool = Field(description="Whether the Scenario writer's model was asked.")


class FixSimulationIn(WireIn):
    version: WorkflowPlan = Field(description="The plan to try: a draft, or the stopped version.")
    scenarios: list[ScenarioSpec] = Field(min_length=1, max_length=MOST_SCENARIOS)
    may_ask_model: bool = Field(
        default=False,
        description="Whether the fix can still pay for the explainer's call at its most.",
    )
    within_seconds: Seconds


class FixNoteOut(WireModel):
    """The explainer's picks for one failure, checked against the scenario's facts."""

    block: str
    kind: str
    source: str | None


class FixResultOut(WireModel):
    name: str
    verdict: Literal["passed", "failed", "not_tried"]
    step: str | None = Field(
        description="The block where the run stopped, or where a case that had to reach the "
        "approval step turned away from it."
    )
    why: str | None = Field(description="How a failed run ended, as code read it.")
    ran: list[str] = Field(
        description="The blocks that ran, pinned ones left out, so the coordinator can tell "
        "whether a case ran each block a fix changed."
    )
    reached: list[str] = Field(description="What the run reached, as the gateway's words say it.")
    note: FixNoteOut | None = Field(description="The explainer's picks, when it was asked.")


class FixSimulationOut(WireModel):
    results: list[FixResultOut]
    not_reached: list[str] = Field(description="Blocks that could run, but no scenario reached.")
    named: list[str] = Field(description="What the plan names in plain values.")
    asked_model: bool = Field(description="Whether the explainer's model was asked.")


class FixCheckOut(WireModel):
    passes: bool = Field(description="The checker graded the laid-out plan safe.")
    findings: list[str] = Field(description="The rule of each finding, when it didn't.")


class FixRevisionIn(WireIn):
    version: WorkflowPlan = Field(description="The fixed version, which code accepted.")
    cause: CauseFound = Field(description="The cause code confirmed, the failed part in it.")


class FixRevisionOut(WireModel):
    version: int = Field(description="The version it would be once turned on.")
    digest: str = Field(description="Its digest, which the fix's proposal names.")


# What platform-api answers with


class Facts(Protocol):
    async def known(self) -> KnownOptions: ...


class ErrorWorkflow(Protocol):
    async def error_workflow_id(self) -> str | None: ...


class Gateway(Protocol):
    async def plan(self, version: Mapping[str, Any]) -> PlanOut | NotSimulated: ...

    async def simulate(
        self,
        version: Mapping[str, Any],
        scenarios: Sequence[ScenarioSpec] | None = None,
        *,
        fall_back: bool = False,
        never_propose: frozenset[str] = frozenset(),
        samples: Sequence[Sample] = (),
    ) -> SimulationOut | NotSimulated: ...


class Model(Protocol):
    """The Scenario writer and the explainer, as SimulationModel asks them."""

    async def write(
        self, plan: PlanOut, cover: Sequence[CoverBlock] = ()
    ) -> list[ScenarioSpec] | None: ...

    async def notes(self, results: Sequence[ResultOut]) -> dict[str, FailureNote]: ...


class FixLog(Protocol):
    async def note_fix(self, run_id: RunId, data: FixData) -> FixRefused | None: ...


class FixRecords(Protocol):
    """platform-api's own record of each fix: its model calls and its simulations."""

    async def time_zone(self, fix_id: str) -> str | None:
        """The time zone the version a fix starts from runs on, which the fix keeps. None for
        the team's."""
        ...

    async def take_call(self, fix_id: str, kind: ModelCall) -> bool:
        """True, and counted, while the fix has a call of this kind left."""
        ...

    async def simulated_on(
        self, fix_id: str, plan: WorkflowPlan, results: Mapping[str, Any]
    ) -> None: ...


class Stopped(Protocol):
    async def of_fix(self, fix_id: str) -> Sequence[Sample]:
        """What the run the fix is for read, with private details removed (ADR 0072). Raises
        N8nError, httpx.HTTPError or ValueError when n8n didn't answer as it should."""
        ...


@dataclass(frozen=True)
class Laid:
    document: Document
    known: KnownOptions
    error_workflow: str


class FixLayouts:
    """A fix's plan laid out as any drafted plan is: what every layout adds, the yes before each
    write, and the platform's keys."""

    def __init__(
        self, facts: Facts, n8n: ErrorWorkflow | None, public_base_url: str, time_zone: str
    ) -> None:
        self._facts = facts
        self._n8n = n8n
        self._link = f"{public_base_url.rstrip('/')}/workflows"
        self.time_zone = time_zone

    async def laid(self, fix_id: str, plan: WorkflowPlan, time_zone: str | None) -> Laid | None:
        """Laid out on `time_zone`, else the team's. None for a plan the layout can't read."""
        error_workflow = (None if self._n8n is None else await self._n8n.error_workflow_id()) or ""
        known = await self._facts.known()
        values = {s.id: s.value for s in plan.settings if s.value is not None}
        zone = time_zone or self.time_zone
        layout = DraftedLayout(fix_id, self._link, plan, error_workflow, zone)
        try:
            document = attach_keys(lay_out_drafted(layout, values), known.keys)
        except (ValueError, KeyError, TypeError) as error:
            log.warning("fix %s: a plan the layout can't read: %s", fix_id, type(error).__name__)
            return None
        return Laid(document, known, error_workflow)


class FixParts:
    def __init__(
        self,
        layouts: FixLayouts,
        gateway: Gateway | None,
        model: Model | None,
        log: FixLog | None,
        records: FixRecords,
        stopped: Stopped | None = None,
    ) -> None:
        """`log` is the stopped run's activity log, and `stopped` what that run read. A
        refinement's parts have neither: its events go to the drafted workflow's own record
        (`refinements.py`), and no run stopped. Without `stopped` every case plays made-up data."""
        self._layouts = layouts
        self._gateway = gateway
        self._model = model
        self._log = log
        self._records = records
        self._stopped = stopped

    async def scenarios(self, fix_id: str, asked: FixScenariosIn) -> FixScenariosOut | NotSimulated:
        """Code's template for each kind that applies to the stopped version, named by its kind,
        or the Scenario writer's when the model is on, paid for, and a call of it is still left
        here. With blocks to cover, only the writer's, aimed at them and named by how they play:
        code's templates can't aim at a block, so without the model the answer is empty."""
        if asked.cover and self._model is None:
            return FixScenariosOut(scenarios=[], asked_model=False)
        if self._gateway is None:
            return NotSimulated(NOT_HERE, again=False)
        gateway = self._gateway
        laid = await self._layouts.laid(
            fix_id, asked.version, await self._records.time_zone(fix_id)
        )
        if laid is None:
            return NotSimulated(DONT_FIT, again=False)
        model, asks = self._model, False
        try:
            async with asyncio.timeout(asked.within_seconds):
                plan = await gateway.plan(version_of(laid.document))
                if isinstance(plan, NotSimulated):
                    return plan
                asks = await self._may_ask(fix_id, "writer", asked.may_ask_model)
                cover = _cover(asked.cover, laid.document)
                written = None if model is None or not asks else await model.write(plan, cover)
        except TimeoutError:
            return NotSimulated(DIDNT_ANSWER, again=True)
        if asked.cover:
            return FixScenariosOut(scenarios=written or [], asked_model=asks)
        specs = written or [ScenarioSpec(kind=kind, name=kind) for kind in plan.kinds]
        return FixScenariosOut(scenarios=specs, asked_model=asks)

    async def simulate(
        self, fix_id: str, asked: FixSimulationIn
    ) -> FixSimulationOut | NotSimulated:
        """The plan run in the scenarios exactly as given: one that doesn't fit is refused, never
        swapped for code's templates, so each grade is the coordinator's own scenario's. Its reads
        serve what the stopped run read, or made-up data in that shape (`stopped_reads.py`)."""
        if self._gateway is None:
            return NotSimulated(NOT_HERE, again=False)
        gateway = self._gateway
        laid = await self._layouts.laid(
            fix_id, asked.version, await self._records.time_zone(fix_id)
        )
        if laid is None:
            return NotSimulated(DONT_FIT, again=False)
        notes: dict[str, FailureNote] = {}
        asks = False
        try:
            async with asyncio.timeout(asked.within_seconds):
                reads = await self._reads(fix_id)
                if reads is None:
                    return NotSimulated(DIDNT_ANSWER, again=True)
                blocks = {block.name for block in asked.version.blocks}
                scenarios, samples = serving(asked.scenarios, reads, blocks)
                done = await gateway.simulate(
                    version_of(laid.document),
                    scenarios,
                    never_propose=never_proposes(laid.known),
                    samples=samples,
                )
                if isinstance(done, NotSimulated):
                    return done
                failed = any(r.verdict == "failed" for r in done.results)
                asks = failed and await self._may_ask(fix_id, "explainer", asked.may_ask_model)
                if self._model is not None and asks:
                    notes = await self._model.notes(done.results)
        except TimeoutError:
            return NotSimulated(DIDNT_ANSWER, again=True)
        kinds = {scenario.name: scenario.kind for scenario in asked.scenarios}
        missed = done.coverage.not_reached
        await self._records.simulated_on(
            fix_id,
            asked.version,
            {r.name: _kept(r, kinds.get(r.name), missed) for r in done.results},
        )
        return FixSimulationOut(
            results=[_result(r, notes.get(r.name)) for r in done.results],
            not_reached=list(done.coverage.not_reached),
            named=list(done.named),
            asked_model=asks,
        )

    async def _reads(self, fix_id: str) -> Sequence[Sample] | None:
        """What the stopped run read, or None when n8n didn't say."""
        if self._stopped is None:
            return ()
        try:
            return await self._stopped.of_fix(fix_id)
        except (N8nError, httpx.HTTPError, ValueError) as error:
            log.warning("fix %s: couldn't read the stopped run: %s", fix_id, type(error).__name__)
            return None

    async def _may_ask(self, fix_id: str, kind: ModelCall, paid_for: bool) -> bool:
        """Only with the model on, the runtime saying the fix can pay, and a call left here."""
        return self._model is not None and paid_for and await self._records.take_call(fix_id, kind)

    async def check(self, fix_id: str, version: WorkflowPlan) -> FixCheckOut:
        """The checker's grade of the laid-out plan, as it grades any version, with the time zone
        the fix keeps."""
        zone = await self._records.time_zone(fix_id)
        laid = await self._layouts.laid(fix_id, version, zone)
        if laid is None:
            return FixCheckOut(passes=False, findings=["unreadable"])
        graded = grade(
            laid.document, laid.error_workflow, self._layouts.time_zone, laid.known, kept_zone=zone
        )
        findings = list(dict.fromkeys(str(f.rule) for f in graded.stops))
        return FixCheckOut(passes=graded.grade == "can_run", findings=findings)

    async def note(self, run_id: RunId, data: FixData) -> str | None:
        """Writes one event of the fix on the stopped run, or gives the log's refusal."""
        assert self._log is not None, "a refinement’s events go to the drafted workflow"
        refused = await self._log.note_fix(run_id, data)
        return None if refused is None else refused.why


def _cover(names: Sequence[str], document: Mapping[str, Any]) -> list[CoverBlock]:
    """Each block to cover, with the blocks whose exits lead straight to it in the laid-out
    version, so the Scenario writer can see how a run gets there."""
    before: dict[str, list[str]] = {}
    connections = cast(Mapping[str, Any], document.get("connections") or {})
    for source, outputs in connections.items():
        for links in cast(list[Any], cast(Mapping[str, Any], outputs).get("main") or []):
            for link in cast(list[Any], links or []):
                target = str(cast(Mapping[str, Any], link).get("node"))
                if source not in before.setdefault(target, []):
                    before[target].append(source)
    return [CoverBlock(name=name, after=before.get(name, [])[:20]) for name in names]


def _kept(result: ResultOut, kind: str | None, missed: Sequence[str]) -> dict[str, Any]:
    """One scenario's grade as platform-api keeps it for the approval page: code's own fields,
    with the blocks it ran and those no case of its simulation reached (`missed`), so a proof
    can tell whether a case reached the blocks a fix changed and its failed part (`all_clear`)."""
    failed = result.verdict == "failed"
    return {
        "kind": kind,
        "verdict": result.verdict,
        "step": result.step,
        "why": result.ending if failed else None,
        "ran": list(result.ran),
        "not_reached": list(missed),
    }


def _result(result: ResultOut, note: FailureNote | None) -> FixResultOut:
    return FixResultOut(
        name=result.name,
        verdict=result.verdict,
        step=result.step,
        why=result.ending if result.verdict == "failed" else None,
        ran=list(result.ran),
        reached=list(result.reached),
        note=None
        if note is None
        else FixNoteOut(block=note.block, kind=note.kind, source=note.source),
    )
