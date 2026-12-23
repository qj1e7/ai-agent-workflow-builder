"""The Planner's planning, as the builder sees it: choose saved agents, or draft a new one.

The builder owns the library and the checks. This side owns the model and the runtime, so the
model key goes from the settings store into the request to the runtime and nowhere else.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from platform_api.db import Database
from platform_api.orchestration.agents import (
    AgentRejected,
    AgentUnavailable,
    AnswerRequest,
    AnswerResult,
    CapabilityList,
    CheckPartRequest,
    CheckPartResult,
    ChooseRequest,
    ChooseResult,
    CodeWording,
    DrafterFacts,
    DraftReporter,
    DraftRequest,
    DraftResult,
    ExplainWordingRequest,
    ExplainWordingResult,
    FindSoftwareRequest,
    FindSoftwareResult,
    HttpAgentRuntime,
    LibraryCard,
    PlannerFacts,
    PlatformReady,
    PreviousTurn,
    RowKind,
    TurnTrace,
    WorkflowDraftRequest,
    WorkflowDraftResult,
    WorkflowPlan,
)
from platform_api.orchestration.service import ActiveModel


@dataclass(frozen=True)
class NoModel:
    """No AI model is connected, so nothing can be planned or run."""


@dataclass(frozen=True)
class RuntimeDown:
    """The agent runtime did not give a usable answer. The detail is for the log, not for people."""

    detail: str


class CardPlanning:
    def __init__(self, db: Database, models: ActiveModel, agents: HttpAgentRuntime) -> None:
        self._db = db
        self._models = models
        self._agents = agents

    async def has_model(self) -> bool:
        async with self._db.transaction("orchestration") as uow:
            return await self._models.access(uow) is not None

    async def choose(
        self, task: str, library: Sequence[LibraryCard]
    ) -> ChooseResult | NoModel | RuntimeDown:
        async with self._db.transaction("orchestration") as uow:
            model = await self._models.access(uow)
        if model is None:
            return NoModel()
        reply = await self._agents.choose(
            ChooseRequest(task=task, library=list(library), model=model)
        )
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return RuntimeDown(reply.detail)
        return reply

    async def draft(self, task: str) -> DraftResult | NoModel | RuntimeDown:
        async with self._db.transaction("orchestration") as uow:
            model = await self._models.access(uow)
        if model is None:
            return NoModel()
        reply = await self._agents.draft(DraftRequest(task=task, model=model))
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return RuntimeDown(reply.detail)
        return reply


class PlannerAnswers:
    """The Planner's answer to a request typed on Home, and its by-code check of one part."""

    def __init__(
        self,
        db: Database,
        models: ActiveModel,
        agents: HttpAgentRuntime,
        ready_here: Sequence[PlatformReady] = (),
    ) -> None:
        self._db = db
        self._models = models
        self._agents = agents
        self._ready_here = list(ready_here)
        """What the platform turned on here, so the Planner's prompts call only those Ready."""

    async def answer(
        self,
        task: str,
        facts: PlannerFacts | None = None,
        previous: PreviousTurn | None = None,
        changes_workflows: bool = True,
        trace: TurnTrace | None = None,
        not_ready_here: Sequence[str] = (),
    ) -> AnswerResult | NoModel | RuntimeDown:
        async with self._db.transaction("orchestration") as uow:
            model = await self._models.access(uow)
        if model is None:
            return NoModel()
        reply = await self._agents.answer(
            AnswerRequest(
                task=task,
                model=model,
                trace=trace,
                facts=facts,
                previous=previous,
                changes_workflows=changes_workflows,
                ready_here=self._ready_here,
                not_ready_here=list(not_ready_here),
            )
        )
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return RuntimeDown(reply.detail)
        return reply

    async def check_part(
        self, kind: RowKind, text: str, not_ready_here: Sequence[str] = ()
    ) -> CheckPartResult | RuntimeDown:
        request = CheckPartRequest(kind=kind, text=text, not_ready_here=list(not_ready_here))
        reply = await self._agents.check_part(request)
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return RuntimeDown(reply.detail)
        return reply


class ExplainWordings:
    def __init__(self, db: Database, models: ActiveModel, agents: HttpAgentRuntime) -> None:
        self._db = db
        self._models = models
        self._agents = agents

    async def reword(self, asked: CodeWording) -> ExplainWordingResult | NoModel | RuntimeDown:
        async with self._db.transaction("orchestration") as uow:
            model = await self._models.access(uow)
        if model is None:
            return NoModel()
        reply = await self._agents.explain_wording(
            ExplainWordingRequest(wording=asked.wording, facts=asked.facts, model=model)
        )
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return RuntimeDown(reply.detail)
        return reply


class WorkflowDrafting:
    """The workflow drafter (ADR 0051), with the model key added here and nowhere else."""

    def __init__(self, db: Database, models: ActiveModel, agents: HttpAgentRuntime) -> None:
        self._db = db
        self._models = models
        self._agents = agents

    async def draft(
        self,
        words: str,
        facts: DrafterFacts,
        current: WorkflowPlan | None,
        *,
        report: DraftReporter | None = None,
    ) -> WorkflowDraftResult | NoModel | RuntimeDown:
        async with self._db.transaction("orchestration") as uow:
            model = await self._models.access(uow)
        if model is None:
            return NoModel()
        reply = await self._agents.draft_workflow(
            WorkflowDraftRequest(words=words, facts=facts, current=current, model=model),
            report=report,
        )
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return RuntimeDown(reply.detail)
        return reply


class CapabilityRegistry:
    """The runtime's capability registry. The runtime can scale to zero, so the last good answer
    is kept and served while the runtime is waking up."""

    def __init__(self, agents: HttpAgentRuntime) -> None:
        self._agents = agents
        self._last_good: CapabilityList | None = None

    async def get(self) -> CapabilityList | RuntimeDown:
        reply = await self._agents.capabilities()
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return self._last_good or RuntimeDown(reply.detail)
        self._last_good = reply
        return reply


class ProjectFinding:
    """Finds where a software's name is published. The runtime does it from a reviewed list, or
    else GitHub's repository search, and checks each match on GitHub. No model and no model key
    are involved."""

    def __init__(self, agents: HttpAgentRuntime) -> None:
        self._agents = agents

    async def find(self, name: str, tag_pattern: str) -> FindSoftwareResult | RuntimeDown:
        reply = await self._agents.find_software(
            FindSoftwareRequest(name=name, tag_pattern=tag_pattern)
        )
        if isinstance(reply, AgentUnavailable | AgentRejected):
            return RuntimeDown(reply.detail)
        return reply
