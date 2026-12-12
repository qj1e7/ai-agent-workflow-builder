"""What the In n8n tabs draw (ENGINE-PLAN E7, E8): a workflow's blocks and edges as the version
in use holds them and who published it, and for a run, each block's state."""

from collections.abc import Mapping
from typing import Any, Literal, Protocol

from pydantic import AwareDatetime, Field

from platform_api.builder.card_store import CardLibrary
from platform_api.builder.models import BlockView, N8nBadge, N8nBlockKind, N8nBlockView
from platform_api.builder.n8n_draft import blocks_of, tag_of, view_kind
from platform_api.builder.service import use_case_plan
from platform_api.builder.templates import AGENT_CARDS, TEMPLATES
from platform_api.db import Database
from platform_api.orchestration import (
    NodeState,
    RunInN8n,
    Unreadable,
    face,
    read_flow,
)
from platform_api.shared import RunId, UserId
from platform_api.wire import WireModel


class N8nNodeView(WireModel):
    name: str
    type: str
    kind: N8nBlockKind = Field(
        description="What the block does, as on the set-up card. other is a sticky note or one "
        "of n8n's own blocks that shapes the data, reads a system, posts a notice or does "
        "something the checker can't describe, which runs once deployed (ADR 0061), and off a "
        "block that can't run on this platform, as n8n never loads it or the platform holds it; "
        "type and tag say which."
    )
    badge: N8nBadge = Field(
        default="ours",
        description="ours for a block of our node pack, n8n for one of n8n's own (ADR 0045).",
    )
    tag: str | None = Field(
        default=None,
        description="What one of n8n's own blocks does, by its class: Reads Jira, Posts in "
        "Slack, Shapes the data. Null for our blocks, n8n's flow blocks and sticky notes.",
    )
    position: list[float] = Field(description="Where n8n's editor draws it, as x and y.")
    disabled: bool


class N8nEdgeView(WireModel):
    source: str
    exit: int = Field(description="Which of the source block's exits, from 0.")
    target: str


class UseCaseN8nView(WireModel):
    use_case_id: str
    workflow_id: str
    version: int = Field(description="The version in use.")
    n8n_version_id: str | None
    published_by: UserId | None = Field(
        description="Who published the version in use, or for a draft nobody published yet, who "
        "made it. Null for one nobody could be matched to."
    )
    published_by_name: str | None
    published_in: Literal["portal", "n8n"] | None
    published_at: AwareDatetime = Field(
        description="When the version in use was made, as the versions list says it."
    )
    nodes: list[N8nNodeView]
    edges: list[N8nEdgeView]


class RunN8nView(WireModel):
    run_id: RunId
    use_case_id: str
    workflow_id: str | None
    execution_id: str | None = Field(description="The run's last n8n execution.")
    n8n_version_id: str | None = Field(description="The n8n version that execution ran.")
    nodes: list[N8nNodeView]
    edges: list[N8nEdgeView]
    blocks: list[N8nBlockView] = Field(
        description="The same blocks in the order a run meets them, as the set-up card and a "
        "workflow's blocks list them, which the canvas draws."
    )
    states: dict[str, NodeState] = Field(
        description="Each block's state by its name. A block that is not here has not run, or "
        "is not known to have run. Until n8n's own record is read, a block that never calls the "
        "platform, such as an IF, is done when it is the one way into a block that ran "
        "(ENGINE-PLAN section 1, row 9)."
    )
    from_n8n: bool = Field(
        description="n8n's own record of the ended run was read, so n8n's blocks are here too."
    )


class RunBlocksView(WireModel):
    """The steps of the version a run ran, and which of its blocks ran, by name, as RunN8nView
    says it, for the steps everyone reads. It names no more than those steps already show."""

    run_id: RunId
    plan: list[BlockView] | None = Field(
        description="The steps of the version the run ran, as a workflow's plan draws them for "
        "its version in use, so a run of an older version draws its own steps. Null when the "
        "platform can't read the version."
    )
    blocks: list[N8nBlockView] = Field(
        description="That version's blocks in the order a run meets them, as a workflow's blocks "
        "list them for its version in use."
    )
    states: dict[str, NodeState] = Field(description="As RunN8nView's states.")
    from_n8n: bool = Field(
        description="n8n's own record of the ended run was read, so a block that is not in "
        "states never ran."
    )


class RunsReader(Protocol):
    async def read(self, run_id: RunId) -> RunInN8n | None: ...


class Names(Protocol):
    async def display_of(self, person: UserId) -> str: ...


def graph(document: Mapping[str, Any] | None) -> tuple[list[N8nNodeView], list[N8nEdgeView]]:
    """The blocks and edges of an n8n workflow, or none for one the platform cannot read."""
    if document is None:
        return [], []
    try:
        flow = read_flow(document)
    except Unreadable:
        return [], []
    nodes: list[N8nNodeView] = []
    for node in document["nodes"]:
        block = flow.blocks[node["name"]]
        seen = face(block.type, block.version, block.parameters)
        position = node.get("position") or [0, 0]
        nodes.append(
            N8nNodeView(
                name=node["name"],
                type=str(node.get("type", "")),
                kind=(kind := view_kind(seen, block.type)),
                badge="ours" if seen.ours else "n8n",
                tag=tag_of(seen, kind),
                position=[float(position[0]), float(position[1])],
                disabled=bool(node.get("disabled", False)),
            )
        )
    edges = [N8nEdgeView(source=e.source, exit=e.exit, target=e.target) for e in flow.edges]
    return nodes, edges


QUIET: frozenset[N8nBlockKind] = frozenset(
    {"schedule", "start", "manual", "error", "branch", "merge", "other"}
)
"""Blocks that never call the platform: the starts, and n8n's own blocks before a run's end."""


def with_quiet_blocks(
    states: Mapping[str, NodeState], nodes: list[N8nNodeView], edges: list[N8nEdgeView]
) -> dict[str, NodeState]:
    """Before n8n's own record is read, a quiet block is done when it is the one way into a
    block that ran, so an IF is not drawn as not run while the run waits past it. Where two
    blocks lead in, either may have run, so neither is guessed."""
    kinds = {node.name: node.kind for node in nodes}
    into: dict[str, set[str]] = {}
    for edge in edges:
        into.setdefault(edge.target, set()).add(edge.source)
    found = dict(states)
    grown = True
    while grown:
        grown = False
        for target, sources in into.items():
            if target not in found or len(sources) != 1:
                continue
            [source] = sources
            if source not in found and kinds.get(source) in QUIET:
                found[source] = "done"
                grown = True
    return found


_IN_USE = """
    SELECT u.n8n_workflow_id, u.current_version, v.version, v.template, v.document,
           v.n8n_version_id, v.published_in, v.created_at,
           CASE WHEN u.draft AND v.published_in IS NULL THEN u.owner ELSE v.published_by END
             AS published_by
    FROM builder.use_cases u
    JOIN builder.use_case_versions v
      ON v.use_case_id = u.use_case_id AND v.version = u.current_version
    WHERE u.use_case_id = %s AND u.deleted_at IS NULL
"""
_RAN = """
    SELECT version, template, document FROM builder.use_case_versions
    WHERE use_case_id = %s AND n8n_version_id = %s AND document IS NOT NULL
    ORDER BY version DESC LIMIT 1
"""


class InN8nViews:
    def __init__(self, db: Database, names: Names, runs: RunsReader) -> None:
        self._db = db
        self._names = names
        self._runs = runs
        self._cards = CardLibrary(db)

    async def use_case(self, use_case_id: str) -> UseCaseN8nView | None:
        async with self._db.connection("builder") as conn:
            row = await (await conn.execute(_IN_USE, (use_case_id,))).fetchone()
        if row is None or row["n8n_workflow_id"] is None:
            return None
        nodes, edges = graph(row["document"])
        publisher = None if row["published_by"] is None else UserId(row["published_by"])
        return UseCaseN8nView(
            use_case_id=use_case_id,
            workflow_id=str(row["n8n_workflow_id"]),
            version=row["current_version"],
            n8n_version_id=row["n8n_version_id"],
            published_by=publisher,
            published_by_name=None
            if publisher is None
            else await self._names.display_of(publisher),
            published_in=row["published_in"],
            published_at=row["created_at"],
            nodes=nodes,
            edges=edges,
        )

    async def run(self, run_id: RunId) -> RunN8nView | None:
        found = await self._ran(run_id)
        if found is None:
            return None
        ran, row = found
        document = None if row is None else row["document"]
        nodes, edges = graph(document)
        return RunN8nView(
            run_id=run_id,
            use_case_id=ran.use_case_id,
            workflow_id=ran.workflow_id,
            execution_id=ran.execution_id,
            n8n_version_id=ran.version_id,
            nodes=nodes,
            edges=edges,
            blocks=[] if document is None else blocks_of(document),
            states=_states(ran, nodes, edges),
            from_n8n=ran.read_n8n,
        )

    async def blocks(self, run_id: RunId) -> RunBlocksView | None:
        found = await self._ran(run_id)
        if found is None:
            return None
        ran, row = found
        document = None if row is None else row["document"]
        nodes, edges = graph(document)
        return RunBlocksView(
            run_id=run_id,
            plan=None if row is None else await self._plan(ran.use_case_id, row),
            blocks=[] if document is None else blocks_of(document),
            states=_states(ran, nodes, edges),
            from_n8n=ran.read_n8n,
        )

    async def _ran(self, run_id: RunId) -> tuple[RunInN8n, Mapping[str, Any] | None] | None:
        """The run as n8n carried it, with the version its last execution ran, or the version in
        use while no execution names one the platform keeps."""
        ran = await self._runs.read(run_id)
        if ran is None:
            return None
        async with self._db.connection("builder") as conn:
            row = None
            if ran.version_id is not None:
                found = await conn.execute(_RAN, (ran.use_case_id, ran.version_id))
                row = await found.fetchone()
            if row is None:
                row = await (await conn.execute(_IN_USE, (ran.use_case_id,))).fetchone()
        return ran, row

    async def _plan(self, use_case_id: str, row: Mapping[str, Any]) -> list[BlockView]:
        template = TEMPLATES[row["template"]]
        pins = [(use_case_id, row["version"])] if template.key == AGENT_CARDS.key else []
        agents = (await self._cards.agents_of(pins)).get((use_case_id, row["version"]), [])
        return use_case_plan(template, [agent.card for agent in agents], row["document"])


def _states(
    ran: RunInN8n, nodes: list[N8nNodeView], edges: list[N8nEdgeView]
) -> dict[str, NodeState]:
    return dict(ran.nodes) if ran.read_n8n else with_quiet_blocks(ran.nodes, nodes, edges)
