"""Deploy to live again (DEPLOY-GATE-PLAN DG15), for a workflow the versions sweep turned off
because a system its deployed version uses has another address or account now (ADR 0061,
section 4). Put back writes the same record back, so only a new record turns it back on.

It moves nothing. The version in use is the one n8n holds, checked by its version id against the
record, and the press describes it again with the places held today, so its record names them.
While approval is on, an Approver who isn't a party approves. The real test run then runs
it although the workflow is still marked changed outside, for this target only, and the turn on
puts it live and clears the mark (`lifecycle.deployed_again`). While it goes the sweep holds off
the workflow (`deploys.deploying_again`): until its record reaches on, the record that counts
still names the places that moved."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol, cast

import httpx
from pydantic import Field

from platform_api.builder.card_store import CardLibrary
from platform_api.builder.checks_before_deploy import (
    Check,
    Places,
    WritesRead,
    read_writes,
    refusal,
    version_checks,
)
from platform_api.builder.deploy_compared import SAME_VERSION
from platform_api.builder.deploys import (
    AGAIN,
    GONE,
    NOT_SAFE_NOW,
    TELL_SYSTEMS,
    Deploy,
    Deploys,
    Moved,
    Pressing,
    Rules,
    Stop,
    SystemPlace,
    Systems,
    TurnsOn,
    again_of,
    counted,
    counted_before,
    key_removed,
    moved_places,
    tell_words,
)
from platform_api.builder.drafted_views import (
    AgainEvidenceView,
    DeployNeedsView,
    DeployView,
    MovedSystemView,
)
from platform_api.builder.drafted_workflows import (
    NotFound,
    Refused,
    SideApproval,
    as_presser,
    deploy_view,
    needs_view,
)
from platform_api.builder.explain import WorkflowExplained, view_of
from platform_api.builder.held_before import held_before
from platform_api.builder.lifecycle import ChangedOutside, Lifecycle, lifecycle_of
from platform_api.builder.sweep import CHANGE_THROUGH_SANDBOX, CHANGED_IN_N8N_TOO, what_moved
from platform_api.builder.versions import authors_from, is_yes_to, run_digest
from platform_api.builder.watchlist import nothing_watched
from platform_api.builder.workflow_report import SetUp, WorkflowReport, workflow_report
from platform_api.db import Connection, Database
from platform_api.orchestration import (
    ApprovedSetUp,
    DeployApprovals,
    DeployAsk,
    N8nError,
    N8nWorkflow,
    SetUpFinished,
    SetUpState,
    TryAgain,
    deploy_link,
    grade,
)
from platform_api.shared import ApprovalId, Digest, Principal, UserId
from platform_api.wire import WireModel

WAITING: Final = "Waiting for an Approver. You can’t approve your own deploy."
DEPLOYING: Final = "It’s being deployed to live now."
ANOTHER_DEPLOY: Final = "Another deploy of this workflow is on its way. Wait for it to end first."
NOTHING_MOVED: Final = (
    "No system it uses has changed since it was deployed, so put back the approved version instead."
)
NOTHING_WATCHED: Final = (
    "The watchlist is empty, so its check would have nothing to do. Add software first, then "
    "press Deploy to live again."
)
"""ADR 0082: refused before anyone is asked, as its test run could never start."""
NOT_OFF: Final = "It isn’t off for a changed system any more, so nothing went live."
CHANGED: Final = (
    "The live version changed after the press, so this deploy never went live. The workflow "
    "stays as it was."
)
CHANGED_IN_N8N: Final = CHANGED_IN_N8N_TOO
NO_N8N: Final = "This platform isn’t connected to n8n, so nothing can go live."
MOVED_AGAIN: Final = (
    "A system it uses changed again since this was asked, so it can’t be approved. An Operator "
    "can press Deploy to live again to ask again."
)
TURN_BACK_ON: Final = "Deploy to live again to turn it back on."
AS_IT_IS: Final = "It can’t go live again as it is."
THEN_DEPLOY: Final = "Then deploy the change to live."


def as_it_is(checks: Sequence[Check]) -> bool:
    """A check refuses the version as it is: a place it names isn't found, or its words say what to
    change in it. Only a change through a sandbox copy clears that."""
    return any(c.state == "not_found" or c.says_the_change for c in checks)


def refused_again(checks: Sequence[Check]) -> str | None:
    """Why the checks before deploy refuse Deploy to live again, as one refusal. A version refused
    as it is (`as_it_is`) says so, then each check's line, then the way back that works: a change
    through a sandbox copy, deployed to live. A line that already says what to change through a
    sandbox copy, as a practice address's does, leaves only the deploy to add, so the step is said
    once. A
    system that isn't added, isn't working or didn't answer says so alone: once it is fixed,
    Deploy to live again goes."""
    refused = refusal(checks)
    if refused is None or not as_it_is(checks):
        return refused
    said = any(c.says_the_change for c in checks if not c.passed)
    return f"{AS_IT_IS} {refused} {THEN_DEPLOY if said else CHANGE_THROUGH_SANDBOX}"


class DeployAgainView(WireModel):
    """A workflow on its way back after a system it uses changed: whether Deploy to live again
    may be pressed now, each system that moved, and its newest Deploy to live again."""

    use_case_id: str
    can_deploy: bool = Field(description="Deploy to live again may be pressed now.")
    why_not_deploy: str | None = Field(
        description="Why it can't be pressed now, in words to show in its place. Null when it "
        "can, and while the workflow isn't off for a change."
    )
    approval_off: bool = Field(
        description="Approval is off, so a press goes live with no Approver."
    )
    needs: DeployNeedsView | None = Field(
        default=None,
        description="How many Approvers a press asks now, and why when it is two. Null when there "
        "is no version to deploy.",
    )
    changed_in_n8n: bool = Field(
        description="n8n holds another version of it than the one in use, so it can't go live "
        "again as it was, and Put back can't either. The one way back is a change through a "
        "copy in n8n, which why_not_deploy says."
    )
    through_sandbox: bool = Field(
        description="The one way back is a change with Open in n8n, deployed to live, which "
        "why_not_deploy says: n8n holds another version of it (changed_in_n8n), or a check "
        "refuses the version as it is, for a place it names that isn't found or a practice "
        "address it calls. False while Deploy to live again may be pressed, while one is on its "
        "way, and while a fix elsewhere, as a system that isn't working, lets it go."
    )
    moved: list[MovedSystemView] = Field(
        description="Each system the version's deploy record names whose address or account the "
        "platform holds otherwise now. Empty when none moved."
    )
    deploy: DeployView | None = Field(
        description="Its newest Deploy to live again, or null before the first."
    )
    approval_link: str | None = Field(
        description="The deploy approval's page while its deploy waits for an Approver."
    )


class Reading(Protocol):
    """The platform's n8n, as the check of its copy needs it: N8nWorkflows."""

    async def look(self, workflow_id: str) -> N8nWorkflow | None: ...

    async def as_run(self, workflow: N8nWorkflow, version_id: str) -> dict[str, Any] | None: ...


@dataclass(frozen=True)
class InUse:
    """A workflow's version in use, as the builder keeps it."""

    use_case_id: str
    name: str
    version: int
    digest: str
    document: dict[str, Any]
    state: Lifecycle
    n8n_workflow_id: str | None
    n8n_version_id: str | None
    authors: frozenset[UserId]
    """Its publisher and every earlier author: none of them may approve it again."""
    digests_before: frozenset[str] = frozenset()
    """The digests the same stored document had under earlier releases (`digest_again`)."""


async def _the_version_in_use(conn: Connection, in_use: InUse, draft_id: str) -> bool:
    """n8n's draft is the version in use: its own id, or the id n8n gave the version in use when
    the platform put it back over the draft after a change's or a fix's deploy ended without
    going live, kept with the same run digest (ADR 0061, amended 6 Dec 2026, m6; the Fable
    review of D5, m7)."""
    if draft_id == in_use.n8n_version_id:
        return True
    row = await (
        await conn.execute(
            "SELECT 1 FROM builder.drafts_put_back WHERE use_case_id = %s"
            " AND n8n_version_id = %s AND version = %s AND digest = %s",
            (in_use.use_case_id, draft_id, in_use.version, in_use.digest),
        )
    ).fetchone()
    return row is not None


class Redeploys:
    def __init__(
        self,
        db: Database,
        approvals: DeployApprovals,
        deploys: Deploys,
        rules: Rules,
        systems: Systems,
        n8n: Reading | None,
        turns_on: TurnsOn,
        places: Places | None = None,
    ) -> None:
        self._db = db
        self._places = places
        self._approvals = approvals
        self._deploys = deploys
        self._rules = rules
        self._systems = systems
        self._n8n = n8n
        self._cards = CardLibrary(db)
        self.side = AgainApprovals(self)
        deploys.serve(self, turns_on, tests_marked=True)

    async def view(
        self,
        use_case_id: str,
        writes: WritesRead | None = None,
        viewer: Principal | None = None,
    ) -> DeployAgainView | None:
        """None for a workflow the platform's n8n doesn't carry, or one that is deleted. `writes`
        is what a caller that holds a lock read of its version's writes before it took it. With
        none, they are read here before the connection is taken (#495)."""
        if writes is None:
            writes = await self.writes_before(use_case_id)
        async with self._db.connection("builder") as conn:
            in_use = await _in_use(conn, use_case_id)
            if in_use is None:
                return None
            return await self._viewed(conn, in_use, writes, viewer)

    async def writes_before(self, use_case_id: str) -> WritesRead:
        """The writes of the version in use, asked about before any connection is taken."""
        async with self._db.connection("builder") as conn:
            in_use = await _in_use(conn, use_case_id)
        return await read_writes(self._places, [None if in_use is None else in_use.document])

    async def way_back(self, use_case_id: str, writes: WritesRead) -> str | None:
        """The one next step for a workflow off for a system that moved, from this answer, as Put
        back's refusal names it: Deploy to live again while it may be pressed, else why it can't
        be, which names what works instead, such as a change through a sandbox copy or waiting for
        the deploy on its way. None for a workflow this answer doesn't cover. Put back asks it
        under the workflow's lock, with the writes it read before it took the lock."""
        view = await self.view(use_case_id, writes)
        if view is None:
            return None
        return TURN_BACK_ON if view.can_deploy else view.why_not_deploy

    async def press(
        self, use_case_id: str, person: Principal
    ) -> DeployAgainView | Refused | NotFound:
        """Deploy to live again, while the workflow is off for a system that moved. Its parties
        are the person who pressed, the version's authors and whoever last saved the key of a
        system that moved, whose change is all it deploys. Its writes are asked about before the
        lock, and the checks inside only look them up (#495)."""
        writes = await self.writes_before(use_case_id)
        async with self._db.holding("builder", use_case_id) as uow:
            in_use = await _in_use(uow.conn, use_case_id)
            if in_use is None:
                return NotFound()
            view = await self._viewed(uow.conn, in_use, writes, person)
            if not view.can_deploy:
                return Refused(view.why_not_deploy or DEPLOYING)
            going = await self._deploys.going(use_case_id)
            if going is not None and await self._out_of_date(going):
                await self._approvals.withdraw_waiting(again_of(use_case_id))
                await self._deploys.withdraw(going, person.user_id)
            pressed = await self._deploys.press(
                Pressing(
                    use_case_id=use_case_id,
                    subject_id=again_of(use_case_id),
                    revision=in_use.version,
                    digest=in_use.digest,
                    ask=await self._ask(in_use, person.user_id, [m.system for m in view.moved]),
                    document=in_use.document,
                ),
                person,
            )
            if isinstance(pressed, Stop):
                return Refused(pressed.words)
        found = await self.view(use_case_id, viewer=person)
        assert found is not None
        return found

    async def _moved_now(self, conn: Connection, in_use: InUse) -> list[MovedSystemView]:
        """Each system that moved since the record that counts for the version in use."""
        record = await counted(conn, in_use.use_case_id, in_use.digest)
        held = await self._systems.held()
        return [_moved(was, now) for was, now in moved_places(record and record.described, held)]

    async def _out_of_date(self, deploy: Deploy) -> bool:
        """A Deploy to live again that waits for an Approver while a system it described moved
        again: the places its Approver would approve are not today's."""
        return deploy.state == "waiting" and await self._moved_again(deploy)

    async def _moved_again(self, deploy: Deploy) -> bool:
        return self.owns(deploy) and bool(
            moved_places(deploy.described, await self._systems.held())
        )

    async def _viewed(
        self, conn: Connection, in_use: InUse, writes: WritesRead, viewer: Principal | None
    ) -> DeployAgainView:
        subject = again_of(in_use.use_case_id)
        latest = await self._deploys.of_subject(subject)
        going = await self._deploys.going(in_use.use_case_id)
        off = await self._deploys.approval_off()
        moved = await self._moved_now(conn, in_use)
        why_not: str | None = None
        if self._n8n is None:
            why_not = NO_N8N
        elif (held := await held_before(conn, in_use.use_case_id)) is not None:
            why_not = held.words
        elif going is not None and going.subject_id != subject:
            why_not = ANOTHER_DEPLOY
        elif (
            going is not None
            and going.state == "waiting"
            and not off
            and not await self._out_of_date(going)
        ):
            why_not = WAITING
        elif going is not None and going.state != "waiting" and not going.gave_up:
            why_not = DEPLOYING
        elif not moved:
            why_not = NOTHING_MOVED
        elif await nothing_watched(conn, in_use.use_case_id, in_use.version):
            why_not = NOTHING_WATCHED
        marked = isinstance(in_use.state, ChangedOutside)
        changed_in_n8n = marked and why_not is None and await self._held_otherwise(in_use)
        if changed_in_n8n:
            why_not = CHANGED_IN_N8N
        through_sandbox = changed_in_n8n
        if marked and why_not is None:
            report = await self._report(in_use)
            checks = await version_checks(self._places, in_use.document, report, writes=writes)
            why_not = refused_again(checks)
            through_sandbox = why_not is not None and as_it_is(checks)

        needs = None
        if marked:
            savers = await self._savers([m.system for m in moved])
            parties = in_use.authors | savers | as_presser(viewer)
            needs = await self._deploys.needs(in_use.document, parties, again=True)
            if why_not is None:
                needs = await self._deploys.enough(needs, parties)
                why_not = needs.too_few
        waiting = going if going is not None and going.state == "waiting" else None
        return DeployAgainView(
            use_case_id=in_use.use_case_id,
            can_deploy=marked and why_not is None,
            why_not_deploy=why_not if marked else None,
            approval_off=off,
            needs=None if needs is None else needs_view(needs),
            changed_in_n8n=changed_in_n8n,
            through_sandbox=through_sandbox,
            moved=moved,
            deploy=None if latest is None else await deploy_view(self._approvals, latest),
            approval_link=None
            if waiting is None or waiting.approval_id is None or waiting.subject_id != subject
            else deploy_link(waiting.approval_id),
        )

    async def _held_otherwise(self, in_use: InUse) -> bool:
        """n8n holds another version of the workflow than the one in use, as the move finds it.
        n8n not answering finds nothing, and the move looks again."""
        if self._n8n is None or in_use.n8n_workflow_id is None:
            return False
        try:
            workflow = await self._n8n.look(in_use.n8n_workflow_id)
        except N8nError, httpx.HTTPError:
            return False
        if workflow is None:
            return False
        async with self._db.connection("builder") as conn:
            return not await _the_version_in_use(conn, in_use, workflow.version_id)

    async def _savers(self, moved: list[str]) -> frozenset[UserId]:
        """Whoever last saved the key of each system that moved."""
        savers = await self._systems.key_savers()
        return frozenset(savers[s] for s in moved if s in savers)

    async def _ask(self, in_use: InUse, by: UserId, moved: list[str]) -> DeployAsk:
        return DeployAsk(
            drafted_id=again_of(in_use.use_case_id),
            revision=in_use.version,
            digest=Digest(in_use.digest),
            name=in_use.name,
            in_short=f"{what_moved(moved)} {SAME_VERSION}" if moved else SAME_VERSION,
            parties=in_use.authors | {by} | await self._savers(moved),
            sent_by=by,
        )

    # Deploys' target

    def owns(self, deploy: Deploy) -> bool:
        return deploy.subject_id is not None and deploy.subject_id.startswith(AGAIN)

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        """The deploy approval again, for a press a restart cut off, while the version it named
        is still in use."""
        async with self._db.connection("builder") as conn:
            in_use = await _in_use(conn, deploy.use_case_id)
            if in_use is None:
                return Stop(GONE)
            if (in_use.version, in_use.digest) != (deploy.revision, deploy.digest):
                return Stop(CHANGED)
            moved = await self._moved_now(conn, in_use)
        return await self._ask(in_use, deploy.pressed_by, [m.system for m in moved])

    async def document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT document FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (deploy.use_case_id, deploy.revision),
                )
            ).fetchone()
        return None if row is None else row["document"]

    async def newest(self, deploy: Deploy) -> bool | None:
        """Deploy to live again is for a live workflow, never a new workflow's draft."""
        return None

    async def move(self, deploy: Deploy, by: Principal) -> Moved | Stop | TryAgain:
        """Nothing moves. n8n's copy of the version in use, read by its version id with the
        workflow's settings, must have the record's run digest, and must be the draft a test run
        runs, so the test tries exactly what goes live."""
        async with self._db.connection("builder") as conn:
            in_use = await _in_use(conn, deploy.use_case_id)
        if in_use is None:
            return Stop(GONE)
        if (in_use.version, in_use.digest) != (deploy.revision, deploy.digest):
            return Stop(CHANGED)
        if not isinstance(in_use.state, ChangedOutside):
            return Stop(NOT_OFF)
        n8n = self._n8n
        if n8n is None or in_use.n8n_workflow_id is None or in_use.n8n_version_id is None:
            return Stop(NO_N8N)
        try:
            workflow = await n8n.look(in_use.n8n_workflow_id)
            if workflow is None:
                return Stop(GONE)
            async with self._db.connection("builder") as conn:
                in_n8n = await _the_version_in_use(conn, in_use, workflow.version_id)
            if not in_n8n:
                return Stop(CHANGED_IN_N8N)
            held = await n8n.as_run(workflow, in_use.n8n_version_id)
        except (N8nError, httpx.HTTPError) as error:
            return TryAgain(f"n8n did not answer ({type(error).__name__})")
        if held is None or run_digest(held) != deploy.digest:
            return Stop(CHANGED_IN_N8N)
        settings = held.get("settings")
        return Moved(
            in_use.version,
            workflow.id,
            in_use.n8n_version_id,
            dict(cast(Mapping[str, Any], settings)) if isinstance(settings, Mapping) else {},
            held,
        )

    async def evidence(self, use_case_id: str, approval: SetUpState) -> AgainEvidenceView | None:
        """What changed, for the approval page: the places the record before named, against the
        ones this press described, so the page reads the same after the deploy went on."""
        deploy = await self._deploys.of_approval(approval.request.id)
        async with self._db.connection("builder") as conn:
            in_use = await _in_use(conn, use_case_id, deleted_too=True)
            if in_use is None:
                return None
            if deploy is None or deploy.described is None:
                moved = await self._moved_now(conn, in_use)
            else:
                before = await counted_before(conn, deploy)
                pressed = {p.system: p for p in deploy.described.systems}
                described = None if before is None else before.described
                moved = [_moved(was, now) for was, now in moved_places(described, pressed)]
        return AgainEvidenceView(
            use_case_id=use_case_id, version=approval.request.revision, moved=moved
        )

    async def decided(self, approved: ApprovedSetUp) -> None:
        await self._deploys.decided(approved.approval_id)

    async def report(self, in_use: InUse) -> WorkflowExplained:
        return view_of(await self._report(in_use), in_use.use_case_id, in_use.name)

    async def _report(self, in_use: InUse) -> WorkflowReport:
        library = {c.card_id: c for c in await self._cards.list()}
        return workflow_report(
            SetUp("n8n", in_use.document, library), await self._rules.todays_rules()
        )

    async def held_now(self, use_case_id: str, digest: str, approval_id: str) -> str | None:
        """Why a yes can't be taken today: it was deleted, its version in use changed since the
        press, it is no longer off for a changed system, a system it uses moved again since the
        press, or it fails today's safety check."""
        async with self._db.connection("builder") as conn:
            in_use = await _in_use(conn, use_case_id)
        if in_use is None:
            return GONE
        deploy = await self._deploys.of_approval(ApprovalId(approval_id))
        pressed = None if deploy is None else deploy.digest
        if not is_yes_to(in_use.digest, in_use.digests_before, digest, pressed):
            return CHANGED
        if not isinstance(in_use.state, ChangedOutside):
            return NOT_OFF
        if (
            deploy is not None
            # One still pressed has sent its request but not kept it yet.
            and deploy.state in ("pressed", "waiting")
            and await self._moved_again(deploy)
        ):
            return MOVED_AGAIN
        rules = await self._rules.todays_rules()
        if rules.error_workflow is not None:
            graded = grade(in_use.document, rules.error_workflow, rules.time_zone, rules.known)
            if graded.grade != "can_run":
                return NOT_SAFE_NOW
        return None

    async def in_use(self, use_case_id: str) -> InUse | None:
        async with self._db.connection("builder") as conn:
            return await _in_use(conn, use_case_id, deleted_too=True)


class AgainApprovals:
    """Deploy to live again's side of deploy approvals, which the approval page and Home read
    through DraftedWorkflows (`ApprovalSide`): filed under `again_of` the workflow's id."""

    def __init__(self, redeploys: Redeploys) -> None:
        self._redeploys = redeploys

    def owns(self, drafted_id: str) -> bool:
        return drafted_id.startswith(AGAIN)

    async def approval(self, state: SetUpState, reworded: bool) -> SideApproval | None:
        use_case_id = state.request.drafted_id.removeprefix(AGAIN)
        in_use = await self._redeploys.in_use(use_case_id)
        if in_use is None:
            return None
        return SideApproval(
            name=in_use.name,
            use_case_id=use_case_id,
            report=await self._redeploys.report(in_use),
            held=await self.held_now(state),
            after_yes=None,
            again=await self._redeploys.evidence(use_case_id, state),
            document=in_use.document,
            in_use=state.request.revision,
        )

    async def held_now(self, state: SetUpState) -> str | None:
        return await self._redeploys.held_now(
            state.request.drafted_id.removeprefix(AGAIN), state.request.digest, state.request.id
        )

    async def approved(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain:
        """Deploys takes it on from the approval."""
        await self._redeploys.decided(approved)
        return SetUpFinished()

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None:
        """A deploy keeps its own tries, so nothing gives up here."""


def _moved(was: SystemPlace, now: SystemPlace) -> MovedSystemView:
    if was.system in TELL_SYSTEMS:
        # A Tell's place is its flow, said by the flow's end, never its mark (ADR 0063).
        return MovedSystemView(
            system=was.system,
            was_address=tell_words(was),
            was_account=None,
            address=tell_words(now),
            account=None,
            less_access=False,
            key_removed=False,
        )
    was_account, account = was.account_said, now.account_said
    if was_account == account and was.account != now.account:
        # Two accounts with one name, which only their ids tell apart.
        was_account, account = was.account, now.account
    return MovedSystemView(
        system=was.system,
        was_address=was.address,
        was_account=was_account,
        address=now.address,
        account=account,
        less_access=was == now and not key_removed(was, now),
        key_removed=key_removed(was, now),
    )


async def _in_use(conn: Connection, use_case_id: str, deleted_too: bool = False) -> InUse | None:
    """The version in use of a workflow the platform's n8n carries."""
    row = await (
        await conn.execute(
            "SELECT u.use_case_id, u.owner, u.paused_at, u.paused_by, u.deleted_at, u.deleted_by,"
            " u.draft, u.changed_outside_at, u.changed_outside, u.n8n_workflow_id,"
            " v.version, v.name, v.document, v.digest, v.n8n_version_id, v.published_by, v.also,"
            " v.digests_before"
            " FROM builder.use_cases u JOIN builder.use_case_versions v"
            " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
            " WHERE u.use_case_id = %s AND u.engine = 'own' AND u.n8n_workflow_id IS NOT NULL",
            (use_case_id,),
        )
    ).fetchone()
    if row is None or row["document"] is None or row["digest"] is None:
        return None
    if row["deleted_at"] is not None and not deleted_too:
        return None
    # A Planner layout's version names no author, so whoever described it is one as its owner.
    authors = {UserId(row["owner"])}
    authors |= {UserId(a.by) for a in authors_from(row["also"]) if a.by is not None}
    if row["published_by"] is not None:
        authors.add(UserId(row["published_by"]))
    return InUse(
        use_case_id=row["use_case_id"],
        name=row["name"],
        version=int(row["version"]),
        digest=row["digest"],
        document=cast(dict[str, Any], row["document"]),
        state=lifecycle_of(row),
        n8n_workflow_id=row["n8n_workflow_id"],
        n8n_version_id=row["n8n_version_id"],
        authors=frozenset(authors),
        digests_before=frozenset(row["digests_before"]),
    )
