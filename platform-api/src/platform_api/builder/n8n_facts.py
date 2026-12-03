"""What our node pack's calls need from the use case builder (ENGINE-PLAN 2.2 and 2.3): which use
case an n8n workflow carries, how each of its versions graded and who published it, the agents
a block may run, and the places a Read block may read.

Orchestration may not import the builder, so it asks through its WorkflowFacts and SourceReads
ports, and wiring hands it this.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Protocol

from platform_api.builder.card_store import CardLibrary
from platform_api.builder.cards import card_spec
from platform_api.builder.deploys import (
    Deploy,
    HeldNow,
    Systems,
    moved_for_its_test,
    record_of,
    still_in_place,
)
from platform_api.builder.lifecycle import is_on, lifecycle_of
from platform_api.builder.templates import SOFTWARE_WATCHLIST, TAG_PATTERN
from platform_api.builder.versions import authors_from, same_settings
from platform_api.db import Database
from platform_api.orchestration import (
    GITHUB_RELEASES,
    REPO_INPUT,
    TYPE_OF,
    VERSION_CHECKER_ID,
    WATCHLIST_CHECKER,
    WATCHLIST_PLACE,
    AgentRejected,
    AgentToRun,
    AgentUnavailable,
    AlreadyCompared,
    CannotRun,
    CardInput,
    CardRun,
    CardSpec,
    Deployed,
    KnownOptions,
    NodeOption,
    NotFoundAtSource,
    NothingToRun,
    OwnWorkflow,
    Publisher,
    RanVersion,
    RanWith,
    ReadFailed,
    ReadReleasesRequest,
    ReadReleasesResult,
    ReadSources,
    ReleasesNotFound,
    ReleasesNotRead,
    RunSpec,
    SettingsCheck,
    SourceRead,
    SourceReads,
    WriteEntry,
    card_bindings,
    known_options,
    release_of,
)
from platform_api.shared import UseCaseId, UserId

_PLACES = """
    SELECT s.source_ref AS repo, s.name FROM builder.use_cases u
    JOIN builder.watched_software s
      ON s.use_case_id = u.use_case_id AND s.version = u.current_version
    WHERE u.deleted_at IS NULL AND s.source_kind = 'github'
    UNION
    SELECT c."values" ->> %(input)s, c."values" ->> %(input)s FROM builder.use_cases u
    JOIN builder.use_case_cards c
      ON c.use_case_id = u.use_case_id AND c.version = u.current_version
    WHERE u.deleted_at IS NULL AND c.card_id = %(card)s AND c."values" ? %(input)s
    UNION
    SELECT n -> 'parameters' ->> 'place', n -> 'parameters' ->> 'place'
    FROM builder.drafted_workflows d
    JOIN builder.use_cases u ON u.use_case_id = d.use_case_id
    JOIN builder.drafted_revisions r
      ON r.drafted_id = d.drafted_id AND r.revision = d.set_up_revision
    CROSS JOIN LATERAL jsonb_array_elements(r.document -> 'nodes') AS n
    WHERE u.deleted_at IS NULL AND d.set_up_at IS NOT NULL
      AND n ->> 'type' = %(read)s AND n -> 'parameters' ->> 'source' = %(source)s
      AND n -> 'parameters' ->> 'place' IS NOT NULL
    UNION
    SELECT n -> 'parameters' ->> 'place', n -> 'parameters' ->> 'place'
    FROM builder.fixes f
    JOIN builder.use_cases u ON u.use_case_id = f.use_case_id
    CROSS JOIN LATERAL jsonb_array_elements(f.document -> 'nodes') AS n
    WHERE u.deleted_at IS NULL
      AND (f.turned_on_at IS NOT NULL
           OR (f.test_failed_at IS NULL AND f.dropped_at IS NULL AND EXISTS (
               SELECT 1 FROM builder.deploys d WHERE d.subject_id = f.fix_id
                 AND (d.state IN ('moved', 'tested')
                      OR d.state IN ('approved', 'approval_off') AND d.next_at IS NOT NULL))))
      AND n ->> 'type' = %(read)s AND n -> 'parameters' ->> 'source' = %(source)s
      AND n -> 'parameters' ->> 'place' IS NOT NULL
"""
"""A fix adds what its version reads once its deploy is past the approval and due to move, which
starts its test run, and keeps it once it is the version in use (ADR 0055, PR 6), so its test run
and its runs may read a repository a person renamed. A test run that failed, a fix dropped, or one
approved before Deploy to live that nobody pressed yet (held, with no next step) adds nothing."""


NOTHING_ON_THE_LIST = "Nothing on the list to check."


class Specs(Protocol):
    async def run_spec_for(self, use_case_id: UseCaseId) -> object: ...


class ReleaseReader(Protocol):
    async def read_releases(
        self, request: ReadReleasesRequest
    ) -> ReadReleasesResult | AgentUnavailable | AgentRejected: ...


def missing_target(card_name: str, inputs: Sequence[CardInput], values: Mapping[str, str]) -> str:
    gaps = [i.name for i in inputs if i.kind == "jira_project" and i.name not in values]
    named = f'"{gaps[0]}"' if gaps else "where it writes"
    return f'"{card_name}" needs {named}, so our platform knows where its change goes.'


def _ran_as(check: SettingsCheck, deployed: Mapping[str, Any] | None) -> bool:
    """Whether the execution runs with the settings deployed. A record that keeps none says
    nothing about them, so it never matches. Only the write and retry checks, after the first
    call compared them, skip the comparison, and only by saying so."""
    if deployed is None:
        return False
    match check:
        case AlreadyCompared():
            return True
        case RanWith(settings=None):
            return False
        case RanWith(settings=ran):
            return same_settings(ran, deployed)


def _deployed(record: Deploy | None) -> Deployed | None:
    if record is None:
        return None
    writes = () if record.described is None else record.described.writes
    asked = {block for write in writes if write.asked for block in write.fed_by}
    unasked = {w.block: frozenset(w.fed_by) - asked for w in writes if not w.asked}
    return Deployed(record.deploy_id, record.pressed_by, unasked)


def _publisher(by: str | None, where: str | None) -> Publisher | None:
    if where is None:
        return None
    return Publisher(None if by is None else UserId(by))


class MadeKeys(Protocol):
    async def made(self) -> dict[str, str]:
        """Each key the platform made in n8n, by id, with its n8n credential type."""
        ...


class BuilderWorkflowFacts:
    def __init__(
        self,
        db: Database,
        specs: Specs,
        releases: ReleaseReader | None,
        writes: Sequence[WriteEntry],
        keys: MadeKeys | None = None,
        reads: Mapping[str, SourceReads] | None = None,
        systems: Systems | None = None,
    ) -> None:
        self._db = db
        self._systems = systems or HeldNow({})
        """Where each system a deploy record names is now. With none given, no record's systems
        are in place, so no version runs."""
        self._specs = specs
        self._releases = releases
        self._writes = writes
        self._keys = keys
        self._cards = CardLibrary(db)
        self._read_sources = (GITHUB_RELEASES, *(reads or {}))
        self.sources = ReadSources(reads or {}, self)
        """Where a Read block reads: GitHub's releases here, and each other source with its own
        reader. A run's reads, the editor's options and the checker all ask these."""

    async def known(self, adding: Mapping[str, Iterable[str]]) -> KnownOptions:
        """What the editor's lists hold now, and the places a use case about to be saved adds,
        since saving it lists them, and the keys the platform made in n8n, the only ones a block
        may name."""
        cards = await self._cards.list()
        listed = {
            source: [option.id for option in await self.sources.places(source)]
            for source in self._read_sources
        }
        listed[GITHUB_RELEASES].append(WATCHLIST_PLACE.id)
        places = {source: [*ids, *adding.get(source, ())] for source, ids in listed.items()}
        agents = {WATCHLIST_CHECKER.id: [], **{c.card_id: card_spec(c).inputs for c in cards}}
        keys = {} if self._keys is None else await self._keys.made()
        return known_options(agents, places, self._writes, keys)

    async def workflow(self, n8n_workflow_id: str) -> OwnWorkflow | NothingToRun | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT use_case_id, draft, paused_at, paused_by, deleted_at, deleted_by,"
                    " changed_outside_at, changed_outside FROM builder.use_cases"
                    " WHERE n8n_workflow_id = %s AND engine = 'own' AND deleted_at IS NULL",
                    (n8n_workflow_id,),
                )
            ).fetchone()
        if row is None:
            return None
        spec = await self._specs.run_spec_for(UseCaseId(row["use_case_id"]))
        if spec is None:
            return None
        if not isinstance(spec, RunSpec):
            return NothingToRun(NOTHING_ON_THE_LIST)
        return OwnWorkflow(spec, on=is_on(lifecycle_of(row)))

    async def version(
        self, n8n_workflow_id: str, version_id: str, settings: SettingsCheck
    ) -> RanVersion | None:
        """The version, as "Hold one meaning of deployed version" (DEPLOY-GATE-PLAN) lets it
        run: deployed by the record that counts for it (`deploys.record_of`), with each system
        that record names still in place, or one that runs only as its own deploy's test run.
        A run's first call passes RanWith, what n8n runs with: those settings must be the ones
        that record or deploy names, and none from n8n never are. Any other n8n version is none
        of ours, a version the platform stored with no record included.

        Its grade is the newest stored version's that holds this n8n version, with its
        publisher. A version nobody published has none, and one published in n8n by someone we
        cannot match has Publisher(None). Every version that holds the same n8n version holds
        the same workflow, so all their publishers and earlier authors are its authors too, and
        a run of it is their work (ADR 0026). A version an Approver said yes to, which the
        builder put beside the version in use for its test run, is safe, with no publisher."""
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT v.grade, v.published_by, v.published_in, v.also"
                    " FROM builder.use_case_versions v JOIN builder.use_cases u"
                    " ON u.use_case_id = v.use_case_id"
                    " WHERE u.n8n_workflow_id = %s AND v.n8n_version_id = %s"
                    " ORDER BY v.version DESC",
                    (n8n_workflow_id, version_id),
                )
            ).fetchall()
            record = await record_of(conn, n8n_workflow_id, version_id)
            testing = (
                await moved_for_its_test(conn, n8n_workflow_id, version_id)
                if record is None
                else None
            )
            tried = None
            if not rows:
                tried = await (
                    await conn.execute(
                        "SELECT 1 FROM builder.tried_versions t JOIN builder.use_cases u"
                        " ON u.use_case_id = t.use_case_id"
                        " WHERE u.n8n_workflow_id = %s AND t.n8n_version_id = %s",
                        (n8n_workflow_id, version_id),
                    )
                ).fetchone()
        if record is not None:
            if not _ran_as(settings, record.settings):
                return None
            if not still_in_place(record.described, await self._systems.held()):
                return None
        elif testing is not None:
            if not _ran_as(settings, testing.settings):
                return None
        elif tried is None:
            return None
        if not rows:
            return RanVersion("safe", None)
        newest, *before = rows
        authors = [
            *(_publisher(row["published_by"], row["published_in"]) for row in before),
            *(_publisher(a.by, a.where) for row in rows for a in authors_from(row["also"])),
        ]
        also = tuple(dict.fromkeys(a for a in authors if a is not None))
        publisher = _publisher(newest["published_by"], newest["published_in"])
        return RanVersion(newest["grade"], publisher, also, _deployed(record))

    async def agents(self) -> Sequence[NodeOption]:
        return [NodeOption(card.card_id, card.name) for card in await self._cards.list()]

    async def watchlist(self, n8n_workflow_id: str) -> bool:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT 1 FROM builder.use_cases u JOIN builder.use_case_versions v"
                    " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
                    " WHERE u.n8n_workflow_id = %s AND u.engine = 'own' AND v.template = %s",
                    (n8n_workflow_id, SOFTWARE_WATCHLIST.key),
                )
            ).fetchone()
        return row is not None

    async def deleted(self, n8n_workflow_id: str) -> bool:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT 1 FROM builder.use_cases WHERE n8n_workflow_id = %s"
                    " AND engine = 'own' AND deleted_at IS NOT NULL",
                    (n8n_workflow_id,),
                )
            ).fetchone()
        return row is not None

    async def agent_inputs(self, agent_id: str) -> Sequence[CardInput]:
        card = await self._cards.get(agent_id)
        return [] if card is None else card_spec(card).inputs

    async def agent_run(
        self, agent_id: str, values: Mapping[str, str], pinned: CardSpec | None = None
    ) -> AgentToRun | CannotRun | None:
        """None for an agent nobody saved. The card the use case pinned runs, and the newest
        version only for an agent the use case does not pin. A write whose target the block left
        out is refused in words, never sent to a default place."""
        if pinned is not None and pinned.id == agent_id:
            spec = pinned
        else:
            card = await self._cards.get(agent_id)
            if card is None:
                return None
            spec = card_spec(card)
        try:
            bindings = card_bindings(spec, values)
        except ValueError:
            return CannotRun(missing_target(spec.name, spec.inputs, values))
        return AgentToRun(CardRun(spec, dict(values), bindings), release_of(agent_id, values))

    async def places(self, source: str) -> Sequence[NodeOption]:
        """GitHub releases: the watched software, the repositories the Version checker
        watches, and those a drafted workflow that is set up reads in the revision its set-up
        approval named, which no later version can add to. Nothing else is set up to be read
        yet. The watchlist as a whole is offered only
        in its own workflow (NodeCatalog)."""
        if source != GITHUB_RELEASES:
            return []
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    _PLACES,
                    {
                        "input": REPO_INPUT,
                        "card": VERSION_CHECKER_ID,
                        "read": TYPE_OF["read"],
                        "source": GITHUB_RELEASES,
                    },
                )
            ).fetchall()
        named = {str(row["repo"]): str(row["name"]) for row in rows}
        return [NodeOption(repo, name) for repo, name in sorted(named.items())]

    async def read(self, source: str, place: str, query: str | None) -> SourceRead:
        """A repository's counted releases, newest first, through the agent runtime, which holds
        GitHub's key. A repository GitHub doesn't have is not found at the source."""
        if source != GITHUB_RELEASES or self._releases is None:
            return ReadFailed("Our platform does not read this source yet.")
        answer = await self._releases.read_releases(
            ReadReleasesRequest(repo=place, tag_pattern=TAG_PATTERN)
        )
        match answer:
            case AgentUnavailable(detail) | AgentRejected(detail):
                return ReadFailed(detail)
            case ReleasesNotRead(message=message):
                return ReadFailed(message)
            case ReleasesNotFound():
                return NotFoundAtSource("GitHub", place)
            case _:
                return [
                    {
                        "kind": "release",
                        "id": release.tag,
                        "name": release.name,
                        "published_at": release.published_at,
                    }
                    for release in answer.releases
                ]
