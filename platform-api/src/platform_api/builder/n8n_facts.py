"""What our node pack's calls need from the use case builder (ENGINE-PLAN 2.2 and 2.3): which use
case an n8n workflow carries, how each of its versions graded and who published it, the agents
a block may run, and the places a Read block may read.

Orchestration may not import the builder, so it asks through its WorkflowFacts and SourceReads
ports, and wiring hands it this.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from platform_api.builder.card_store import CardLibrary
from platform_api.builder.cards import card_spec
from platform_api.builder.deploys import (
    Deploy,
    HeldNow,
    Systems,
    pressed_for,
    record_of,
    runs_with,
    still_in_place,
    test_starting,
    tested_by,
)
from platform_api.builder.draft_tests import DraftTests
from platform_api.builder.lifecycle import Deleted, is_on, is_paused, lifecycle_of
from platform_api.builder.templates import SOFTWARE_WATCHLIST, TAG_PATTERN
from platform_api.builder.versions import authors_from
from platform_api.db import Connection, Database
from platform_api.orchestration import (
    GITHUB_RELEASES,
    REPO_INPUT,
    TYPE_OF,
    VERSION_CHECKER_ID,
    WATCHLIST_CHECKER,
    AgentToRun,
    CannotRun,
    CardInput,
    CardRun,
    CardSpec,
    Deployed,
    GitHubNotRead,
    GitHubReleases,
    KnownOptions,
    MadeKey,
    NodeOption,
    NotFoundAtSource,
    NothingToRun,
    OtherRepository,
    OwnWorkflow,
    PinnedReleases,
    PlatformAddresses,
    Publisher,
    RanVersion,
    ReadFailed,
    ReadRefused,
    ReadSources,
    RunSpec,
    SettingsCheck,
    SourceRead,
    SourceReads,
    WriteEntry,
    card_bindings,
    counted,
    github_answered,
    known_options,
    not_read,
    not_read_words,
    other_repository,
    release_of,
    write_tools_used,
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
                      OR d.state IN ('approved', 'approval_off', 'approval_not_needed')
                          AND d.next_at IS NOT NULL))))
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


class GitHubReads(Protocol):
    async def releases(self, repo: str) -> GitHubReleases | GitHubNotRead:
        """A repository's newest releases, with GitHub's System key now (system_github)."""
        ...

    async def pinned_releases(
        self, repo: str, pinned: int
    ) -> PinnedReleases | OtherRepository | GitHubNotRead:
        """The same, read by GitHub's id while the name still leads to it (ADR 0065)."""
        ...


def missing_target(card_name: str, inputs: Sequence[CardInput], values: Mapping[str, str]) -> str:
    gaps = [i.name for i in inputs if i.kind == "jira_project" and i.name not in values]
    named = f"“{gaps[0]}”" if gaps else "where it writes"
    return f"“{card_name}” needs {named}, so our platform knows where its change goes."


def _deployed(record: Deploy, pressed: Deploy) -> Deployed:
    """The record as a run reads it, in the name of `pressed`, the press it was carried from."""
    writes = () if record.described is None else record.described.writes
    ours = [write for write in writes if write.ours]
    asked = {block for write in ours if write.asked for block in write.fed_by}
    unasked = {w.block: frozenset(w.fed_by) - asked for w in ours if not w.asked}
    systems = () if record.described is None else record.described.systems
    return Deployed(
        record.deploy_id,
        pressed.pressed_by,
        unasked,
        pressed.approvers,
        tuple(place.system for place in systems),
        pressed.pressed_at,
        record.asks,
        record.repositories,
    )


def _publisher(by: str | None, where: str | None) -> Publisher | None:
    if where is None:
        return None
    return Publisher(None if by is None else UserId(by))


class MadeKeys(Protocol):
    async def made(self) -> dict[str, MadeKey]:
        """Each key the platform made in n8n, by id, with its n8n credential type."""
        ...


class BuilderWorkflowFacts:
    def __init__(
        self,
        db: Database,
        specs: Specs,
        github: GitHubReads | None,
        writes: Sequence[WriteEntry],
        keys: MadeKeys | None = None,
        reads: Mapping[str, SourceReads] | None = None,
        systems: Systems | None = None,
        addresses: PlatformAddresses | None = None,
    ) -> None:
        self._db = db
        self._addresses = addresses
        """The platform's own addresses, which the checker stops any block from calling."""
        self._systems = systems or HeldNow({})
        """Where each system a deploy record names is now. With none given, no record's systems
        are in place, so no version runs."""
        self._specs = specs
        self._github = github
        self._writes = writes
        self._keys = keys
        self._cards = CardLibrary(db)
        self.draft_tests: DraftTests | None = None
        """A new workflow's draft test-run again by an Operator (ADR 0061, amended 6 Dec 2026),
        served by the builder once Deploy to live is made. With none, no such run counts."""
        self.sources = ReadSources(reads or {}, self)
        """Where a Read block reads: GitHub's releases here, and each other source with its own
        reader. A run's reads, the editor's options and the draft card's lists all ask these."""

    async def known(self, conn: Connection | None = None) -> KnownOptions:
        """What the editor's agent and change lists hold now, and the keys the platform made in
        n8n, the only ones a block may name. A Read names any place its source's key reaches, so
        no read place is here (DG13). The agents that can propose a change are the Watchlist
        checker and each card with a write tool. The agents are read on `conn`, a builder
        connection the caller holds, when it gives one."""
        cards = await self._cards.list(conn)
        agents = {WATCHLIST_CHECKER.id: [], **{c.card_id: card_spec(c).inputs for c in cards}}
        proposes = [WATCHLIST_CHECKER.id, *(c.card_id for c in cards if write_tools_used(c.tools))]
        keys = {} if self._keys is None else await self._keys.made()
        return known_options(agents, self._writes, keys, self._addresses, proposes)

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
        that record names still in place, or, for the one test run bound to it, its deploy's own
        test run or an Operator's draft test run whose record binds it (ADR 0061, amended 6 Dec
        2026). A run's first call passes RanWith, what n8n runs
        with: those settings must be the ones that record or deploy names, and none from n8n
        never are. Its later checks pass Linked, the record that first call found, and only that
        record counts then. Any other n8n version is none of ours, a version the platform stored
        with no record included, and so is one no record makes deployed for any run but the
        test run its deploy keeps, n8n's retry of it included.

        Its grade is the newest stored version's that holds this n8n version, with its
        publisher. A version nobody published has none, and one published in n8n by someone we
        cannot match has Publisher(None). Every version that holds the same n8n version holds
        the same workflow, so all their publishers and earlier authors are its authors too, and
        a run of it is their work (ADR 0026). A version an Approver said yes to, which the
        builder put beside the version in use for its test run, is safe, with no publisher."""
        test_run = settings.test_run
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
            record = await record_of(conn, n8n_workflow_id, version_id, settings)
            pressed = None if record is None else await pressed_for(conn, record)
            testing = None
            if record is None and test_run is not None:
                testing = await tested_by(conn, n8n_workflow_id, version_id, test_run)
        if record is not None and not still_in_place(record.described, await self._systems.held()):
            # A place its record names moved, so it is deployed no longer. It runs only as
            # Deploy to live again's test run, whose deploy names today's places.
            record = None
            if test_run is not None:
                async with self._db.connection("builder") as conn:
                    testing = await tested_by(conn, n8n_workflow_id, version_id, test_run)
        deployed = None if record is None or pressed is None else _deployed(record, pressed)
        if deployed is None and testing is None and self.draft_tests is not None:
            # An Operator's test run of a draft after its deploy's test run failed, bound to its
            # record by the run's id, and read as that deploy's test run read it.
            testing = await self.draft_tests.counts(n8n_workflow_id, version_id, settings)
        if deployed is None and testing is None:
            return None
        if deployed is None and testing is not None and not runs_with(settings, testing.settings):
            return None
        trial = None if testing is None else _deployed(testing, testing)
        if not rows and deployed is not None:
            # The version in use, written back over n8n's draft after a change's or a fix's
            # deploy ended without going live (m6). It is the version in use, so it runs with
            # that version's grade, publisher and authors (the Fable review of D5, M1), and only
            # when the row's digest is that version's own (the Fable re-check, N2).
            async with self._db.connection("builder") as conn:
                rows = await (
                    await conn.execute(
                        "SELECT v.grade, v.published_by, v.published_in, v.also"
                        " FROM builder.drafts_put_back p JOIN builder.use_case_versions v"
                        " ON v.use_case_id = p.use_case_id AND v.version = p.version"
                        " AND v.digest = p.digest"
                        " JOIN builder.use_cases u ON u.use_case_id = p.use_case_id"
                        " WHERE u.n8n_workflow_id = %s AND p.n8n_version_id = %s",
                        (n8n_workflow_id, version_id),
                    )
                ).fetchall()
        if not rows:
            # A version the builder tried beside the version in use, for its own test run.
            return None if trial is None else RanVersion("can_run", None, trial=trial)
        newest, *before = rows
        authors = [
            *(_publisher(row["published_by"], row["published_in"]) for row in before),
            *(_publisher(a.by, a.where) for row in rows for a in authors_from(row["also"])),
        ]
        also = tuple(dict.fromkeys(a for a in authors if a is not None))
        publisher = _publisher(newest["published_by"], newest["published_in"])
        return RanVersion(newest["grade"], publisher, also, deployed, trial)

    async def test_starting(self, n8n_workflow_id: str) -> bool:
        async with self._db.connection("builder") as conn:
            if await test_starting(conn, n8n_workflow_id):
                return True
        return self.draft_tests is not None and await self.draft_tests.starting(n8n_workflow_id)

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

    async def set_aside(self, use_case_id: UseCaseId) -> bool:
        """An Operator paused or deleted the workflow, so nobody needs to hear that it stopped."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT draft, paused_at, paused_by, deleted_at, deleted_by,"
                    " changed_outside_at, changed_outside FROM builder.use_cases"
                    " WHERE use_case_id = %s",
                    (use_case_id,),
                )
            ).fetchone()
        if row is None:
            return False
        state = lifecycle_of(row)
        return is_paused(state) or isinstance(state, Deleted)

    async def in_use(self, n8n_workflow_id: str) -> Mapping[str, Any] | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT v.document FROM builder.use_cases u JOIN builder.use_case_versions v"
                    " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
                    " WHERE u.n8n_workflow_id = %s AND u.engine = 'own'"
                    " AND u.deleted_at IS NULL",
                    (n8n_workflow_id,),
                )
            ).fetchone()
        return None if row is None else row["document"]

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
        """A repository's counted releases, newest first: its stable releases that the tag rule
        takes, read with GitHub's System key, the place every deploy record names. A repository
        GitHub doesn't have is not found at the source."""
        if source != GITHUB_RELEASES or self._github is None:
            return ReadFailed("Our platform does not read this source yet.")
        return _release_items(await self._github.releases(place), place)

    async def read_pinned(self, repo: str, pinned: int) -> tuple[SourceRead, str | None]:
        """The releases of the repository a deploy record approved, by its id (ADR 0065)."""
        if self._github is None:
            return ReadFailed("Our platform does not read this source yet."), None
        match await self._github.pinned_releases(repo, pinned):
            case OtherRepository():
                return ReadRefused(other_repository(repo)), None
            case PinnedReleases(releases=read, moved_to=now):
                return _release_items(read, repo), now
            case GitHubNotRead() as failed:
                return _release_items(failed, repo), None

    async def note_moved(self, record: str, repo: str, now: str) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.deploys SET repositories = jsonb_set(repositories,"
                " ARRAY[%(name)s, 'moved_to'], to_jsonb(%(now)s::text))"
                " WHERE deploy_id = %(record)s AND repositories ? %(name)s",
                {"name": repo.casefold(), "now": now, "record": record},
            )


def _release_items(answer: GitHubReleases | GitHubNotRead, place: str) -> SourceRead:
    """A repository's counted releases, newest first, or why they weren't read."""
    match answer:
        case GitHubNotRead(failure="not_found"):
            return NotFoundAtSource("GitHub", place)
        case GitHubNotRead(failure="refused") as failed:
            return ReadRefused(not_read_words(failed))
        case GitHubNotRead(failure="unavailable") as failed if not github_answered(failed):
            return not_read("GitHub", failed.code)
        case GitHubNotRead() as failed:
            return ReadFailed(not_read_words(failed))
        case GitHubReleases(releases=found):
            return [
                {
                    "kind": "release",
                    "id": release.tag,
                    "name": release.name,
                    "published_at": release.published_at,
                }
                for release in counted(found, TAG_PATTERN)
            ]
