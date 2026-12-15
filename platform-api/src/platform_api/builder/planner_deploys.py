"""Deploy to live for a Planner layout (ADR 0061, section 1; DEPLOY-GATE-PLAN DG5).

The Planner lays a workflow out from our own blocks, and the builder keeps the layout as the
workflow's version 1: a Draft that the platform's n8n doesn't hold. Deploy to live is the one way
it gets there. This target moves the version into the platform's n8n under the deploy's record,
as the drafted workflow's target does for a drafted one, and Deploys then tests it and turns it
on in the name of the person who pressed.

Its deploy approval, and its deploy's `subject_id`, are filed under the workflow's own id, where
a drafted workflow's are filed under its drafted id. So the approval page and Home read it as one
more side of deploy approvals, beside a fix's and a change's."""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol, cast

import httpx
from pydantic import Field

from platform_api.builder.card_store import CardLibrary
from platform_api.builder.checks_before_deploy import (
    ASK_NOW,
    Check,
    Places,
    Writes,
    checks_wait,
    read_writes,
    version_checks,
)
from platform_api.builder.deploys import (
    GONE,
    NEVER_LIVE,
    NOT_AS_DRAWN,
    NOT_SAFE_NOW,
    Deploy,
    Deploys,
    Moved,
    Pressing,
    Rules,
    Stop,
)
from platform_api.builder.drafted_views import (
    CheckView,
    DeployNeedsView,
    DeployView,
    check_views,
)
from platform_api.builder.drafted_workflows import (
    AN_APPROVER,
    BEFORE_THE_MOVE,
    NotFound,
    Refused,
    SideApproval,
    approved_first,
    as_presser,
    deploy_view,
    needs_view,
    waiting_words,
)
from platform_api.builder.explain import WorkflowExplained, view_of
from platform_api.builder.held_before import held_before
from platform_api.builder.lifecycle import Draft, lifecycle_of
from platform_api.builder.models import ApprovalStepView
from platform_api.builder.n8n_draft import approval_steps
from platform_api.builder.sweep import grading_mark
from platform_api.builder.templates import AGENT_CARDS
from platform_api.builder.use_case_simulations import UseCaseSimulations
from platform_api.builder.versions import authors_from, is_yes_to, run_digest
from platform_api.builder.workflow_report import SetUp, WorkflowReport, workflow_report
from platform_api.db import Connection, Database, hold_workflow, json
from platform_api.orchestration import (
    ApprovedSetUp,
    DeployApprovals,
    DeployAsk,
    N8nError,
    N8nWorkflow,
    NotKeptAsSent,
    SavedDraft,
    SetUpFinished,
    SetUpState,
    TryAgain,
    deploy_link,
    grade,
    workflow_digest,
)
from platform_api.shared import Digest, Principal, UserId
from platform_api.wire import WireIn, WireModel

log = logging.getLogger(__name__)

OURS: Final = "uc_"
"""How a workflow's id starts (`new_id("uc")`): a deploy approval filed under one is a Planner
layout's."""

DEPLOYING: Final = "It’s being deployed to live now."
NO_N8N: Final = "This platform isn’t connected to n8n, so nothing can go live."
CHANGED: Final = "It changed since Deploy to live was pressed, so it never went live."
CHANGED_IN_N8N: Final = (
    "It was changed in n8n since it was laid out, so it never went live. Delete it and set it "
    "up again."
)


class PlannerDeployView(WireModel):
    """A Planner layout's way to live (ADR 0061): whether Deploy to live may be pressed now, its
    newest deploy, and the approval steps the set-up card shows."""

    use_case_id: str
    can_deploy: bool = Field(description="Deploy to live may be pressed now.")
    why_not_deploy: str | None = Field(
        description="Why it can't be pressed now, in words to show in its place. Null once it went "
        "live, when the deploy says how."
    )
    approval_off: bool = Field(
        description="Approval is off, so a press goes live with no Approver."
    )
    needs: DeployNeedsView | None = Field(
        default=None,
        description="How many Approvers a press asks now, and why when it is two. Null when there "
        "is no version to deploy.",
    )
    deploy: DeployView | None = Field(description="Its newest deploy, or null before the first.")
    approval_link: str | None = Field(
        description="The deploy approval's page while its deploy waits for an Approver."
    )
    approval_steps: list[ApprovalStepView]
    checks: list[CheckView] = Field(
        default_factory=list[CheckView],
        description="Checks before deploy, as the draft card shows them (DG15): one line per "
        "place it reads or posts to and per system n8n's own blocks call. Only while nothing is "
        "on its way to live.",
    )


class PlannerDeployIn(WireIn):
    digest: str | None = Field(
        default=None,
        max_length=128,
        description="The digest of the version the page drew, as the workflow's view gives it. "
        "The press is refused unless that is the version it would put live.",
    )


class Moving(Protocol):
    """The platform's n8n, as the move needs it: N8nWorkflows."""

    async def save_draft(
        self,
        document: Mapping[str, Any],
        created: Callable[[str], Awaitable[None]] | None = None,
    ) -> SavedDraft: ...

    async def look(self, workflow_id: str) -> N8nWorkflow | None: ...

    async def remove(self, workflow_id: str) -> None: ...


@dataclass(frozen=True)
class Layout:
    """A Planner layout's version in use as the builder keeps it: version 1, or a later one made
    in the sandbox while it was a draft (ADR 0058, amended 9 Dec 2026)."""

    use_case_id: str
    owner: UserId
    name: str
    version: int
    document: dict[str, Any]
    digest: str
    draft: bool
    """Never turned on: a Draft."""
    in_n8n: bool
    """The platform carries its workflows in n8n, so it can go live."""
    n8n_workflow_id: str | None
    n8n_version_id: str | None
    authors: frozenset[UserId] = frozenset()
    """Everyone whose work the version also is, such as whoever saved its time on the draft's
    page (I8) and everyone who edited the draft in the sandbox (I1): each is a party to its
    Deploy to live beside the owner and the presser."""
    digests_before: frozenset[str] = frozenset()
    """The digests the same stored document had under earlier releases (`digest_again`)."""


def _of_what_it_no_longer_is(deploy: Deploy, layout: Layout) -> bool:
    """A press of the layout that put nothing live, on what the layout no longer is: an older
    version, or the same version a time saved on the draft changed in place. Its line spoke of
    that, so it says nothing once the layout is something newer (walk, 12 Dec 2026), as a drafted
    workflow's deploy of an older revision says nothing. A change's, a fix's or a deploy again's
    record keeps its own words."""
    if deploy.subject_id != layout.use_case_id or deploy.state not in NEVER_LIVE:
        return False
    return deploy.revision != layout.version or deploy.digest != layout.digest


class PlannerDeploys:
    def __init__(
        self,
        db: Database,
        approvals: DeployApprovals,
        deploys: Deploys,
        rules: Rules,
        n8n: Moving | None,
        places: Places | None = None,
        simulations: UseCaseSimulations | None = None,
    ) -> None:
        self._db = db
        self._approvals = approvals
        self._deploys = deploys
        self._rules = rules
        self._n8n = n8n
        self._places = places
        self._cards = CardLibrary(db)
        self.side = PlannerApprovals(db, rules, deploys, simulations)
        deploys.serve(self)

    async def deleted(self, use_case_id: str, by: UserId) -> None:
        """A deleted layout's deploy that waits for an Approver ends withdrawn, as a drafted
        workflow's discard does, so nobody is left a request they can't decide. One that gave up
        before its move is withdrawn too. A restore leaves it a Draft to press again."""
        going = await self._deploys.going(use_case_id)
        if going is None or going.subject_id != use_case_id:
            return
        if going.state == "waiting":
            await self._approvals.withdraw_waiting(use_case_id)
            await self._deploys.follow(use_case_id)
        elif going.gave_up and going.state in BEFORE_THE_MOVE:
            await self._deploys.withdraw(going, by)

    async def draft_changed(self, use_case_id: str) -> None:
        """A layout's request that waits for an Approver ends once its version changed, as a
        schedule saved on the draft (I8) or Done in the sandbox (I1) changes it, and as a drafted
        workflow's new revision ends one. Nobody is left a request for a version that would never
        go live, and the Operator presses again to ask about the new one. One for the same
        version stays."""
        going = await self._deploys.going(use_case_id)
        if going is None or going.subject_id != use_case_id or going.state != "waiting":
            return
        if await self.newest(going) is not False:
            return
        await self._approvals.replace_waiting(use_case_id)
        await self._deploys.follow(use_case_id)

    async def view(self, use_case_id: str, viewer: Principal) -> PlannerDeployView | None:
        """None for a workflow that is not a Planner layout, or is deleted."""
        async with self._db.connection("builder") as conn:
            layout = await _layout(conn, use_case_id)
            if layout is None:
                return None
            held = await held_before(conn, use_case_id)
        return await self._viewed(layout, None if held is None else held.words, viewer, ASK_NOW)

    async def press(
        self, use_case_id: str, person: Principal, drawn: str | None = None
    ) -> PlannerDeployView | Refused | NotFound:
        """Deploy to live, while the layout may go. Its parties are the person who set it up and
        the person who pressed. `drawn` is the digest of the version the page drew, which must be
        the version it puts live: a draft in n8n changes its version in place. Its writes are
        asked about before the lock, and the checks inside only look them up (#495)."""
        async with self._db.connection("builder") as conn:
            before = await _layout(conn, use_case_id)
        writes = await read_writes(self._places, [None if before is None else before.document])
        async with self._db.holding("builder", use_case_id) as uow:
            layout = await _layout(uow.conn, use_case_id)
            if layout is None:
                return NotFound()
            held = await held_before(uow.conn, use_case_id)
            view = await self._viewed(layout, None if held is None else held.words, person, writes)
            if not view.can_deploy:
                return Refused(view.why_not_deploy or DEPLOYING)
            if drawn is not None and drawn != workflow_digest(layout.document):
                return Refused(NOT_AS_DRAWN)
            pressed = await self._deploys.press(
                Pressing(
                    use_case_id=use_case_id,
                    subject_id=use_case_id,
                    revision=layout.version,
                    digest=layout.digest,
                    ask=await self._ask(layout, person.user_id),
                    document=layout.document,
                ),
                person,
            )
            if isinstance(pressed, Stop):
                return Refused(pressed.words)
        found = await self.view(use_case_id, person)
        assert found is not None
        return found

    async def _viewed(
        self, layout: Layout, held: str | None, viewer: Principal, writes: Writes
    ) -> PlannerDeployView:
        latest = await self._deploys.latest(layout.use_case_id)
        going = await self._deploys.going(layout.use_case_id)
        off = await self._deploys.approval_off()
        parties = frozenset({layout.owner, *layout.authors}) | as_presser(viewer)
        needs = await self._deploys.needs(layout.document, parties) if layout.draft else None
        at_once = needs is not None and needs.approvers == 0
        why_not: str | None = None
        if not layout.in_n8n:
            why_not = NO_N8N
        elif held is not None:
            why_not = held
        elif going is not None and going.state == "waiting" and not at_once:
            why_not = await self._waiting(going, layout, viewer)
        elif going is not None and going.state != "waiting" and not going.gave_up:
            why_not = DEPLOYING
        checks: tuple[Check, ...] = ()
        # Whatever is left goes at a press: nothing on its way, one waiting for an Approver it
        # no longer needs, which the press withdraws (`ends_at_a_press`), or one that gave up,
        # which it tries again. So each runs the checks.
        if layout.draft and why_not is None:
            checks = await self._checks(layout, writes)
            why_not = checks_wait(checks)
        if needs is not None and why_not is None:
            needs = await self._deploys.enough(needs, parties)
            why_not = needs.too_few
        waiting = going if going is not None and going.state == "waiting" else None
        if latest is not None and _of_what_it_no_longer_is(latest, layout):
            latest = None
        return PlannerDeployView(
            use_case_id=layout.use_case_id,
            can_deploy=layout.draft and why_not is None,
            why_not_deploy=why_not if layout.draft else None,
            approval_off=off,
            needs=None if needs is None else needs_view(needs),
            deploy=None if latest is None else await deploy_view(self._approvals, latest),
            approval_link=None
            if waiting is None or waiting.approval_id is None
            else deploy_link(waiting.approval_id),
            approval_steps=[
                ApprovalStepView(write=s.write, kept=s.kept, words=s.words)
                for s in approval_steps(layout.document)
            ],
            checks=check_views(checks),
        )

    async def _waiting(self, going: Deploy, layout: Layout, viewer: Principal) -> str:
        """The waiting line for this person, from the gate's own answer to whether they may
        decide the request the deploy waits on."""
        state = None if going.approval_id is None else await self._approvals.get(going.approval_id)
        if state is None:
            return AN_APPROVER
        return waiting_words(
            await self._approvals.why_not(state, viewer),
            made=viewer.user_id == layout.owner,
            sent=viewer.user_id == going.pressed_by,
            first=approved_first(state),
        )

    async def _checks(self, layout: Layout, writes: Writes) -> tuple[Check, ...]:
        """Checks before deploy (DG15), each place its agents read and each system n8n's own
        blocks call, through the team's keys, and each write."""
        report = await _report(self._cards, self._rules, layout)
        return await version_checks(self._places, layout.document, report, writes=writes)

    async def _ask(self, layout: Layout, by: UserId) -> DeployAsk:
        report = await _explained(self._cards, self._rules, layout)
        return DeployAsk(
            drafted_id=layout.use_case_id,
            revision=layout.version,
            digest=Digest(layout.digest),
            name=layout.name,
            in_short="".join(s.text for s in report.summary),
            parties=frozenset({layout.owner, by, *layout.authors}),
            sent_by=by,
        )

    # Deploys' target

    def owns(self, deploy: Deploy) -> bool:
        return deploy.subject_id is not None and deploy.subject_id.startswith(OURS)

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        """The deploy approval for the version the press named, while it is still the one kept."""
        async with self._db.connection("builder") as conn:
            layout = await _layout(conn, deploy.use_case_id)
        if layout is None:
            return Stop(GONE)
        if layout.version != deploy.revision or layout.digest != deploy.digest:
            return Stop(CHANGED)
        return await self._ask(layout, deploy.pressed_by)

    async def document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        async with self._db.connection("builder") as conn:
            layout = await _layout(conn, deploy.use_case_id)
        return None if layout is None else layout.document

    async def newest(self, deploy: Deploy) -> bool | None:
        async with self._db.connection("builder") as conn:
            layout = await _layout(conn, deploy.use_case_id)
        return layout is not None and (layout.version, layout.digest) == (
            deploy.revision,
            deploy.digest,
        )

    async def move(self, deploy: Deploy, by: Principal) -> Moved | Stop | TryAgain:
        """The pressed version as a Draft in the platform's n8n: created through n8n's API, read
        back, and kept only when its run digest equals the pressed one. A workflow n8n already
        holds for it with that digest is taken as it is: one laid out there before ADR 0061, one
        an earlier deploy moved before its test failed, or one a try cut off after n8n created it.
        So a retry never makes a second one."""
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, deploy.use_case_id, alone=True)
            layout = await _layout(uow.conn, deploy.use_case_id)
            if layout is None:
                return Stop(GONE)
            if layout.version != deploy.revision or layout.digest != deploy.digest:
                return Stop(CHANGED)
            n8n = self._n8n
            if n8n is None or not layout.in_n8n:
                return Stop(NO_N8N)
            rules = await self._rules.todays_rules()
            if rules.error_workflow is None:
                return TryAgain("n8n’s error workflow is not loaded")
            graded = grade(layout.document, rules.error_workflow, rules.time_zone, rules.known)
            if graded.grade != "can_run":
                return Stop(NOT_SAFE_NOW)
            try:
                held = await self._held(n8n, layout)
                if isinstance(held, Stop):
                    return held
                if held is None:

                    async def created(workflow_id: str) -> None:
                        await self._named(layout.use_case_id, workflow_id)

                    saved = await n8n.save_draft(layout.document, created)
                    if run_digest(saved.document) != layout.digest:
                        await n8n.remove(saved.workflow_id)
                        return Stop(CHANGED)
                    held = N8nWorkflow(saved.workflow_id, saved.version_id, None, saved.document)
            except NotKeptAsSent:
                return Stop(CHANGED)
            except (N8nError, httpx.HTTPError) as error:
                return TryAgain(f"n8n did not answer ({type(error).__name__})")
            await uow.conn.execute(
                "UPDATE builder.use_cases SET n8n_workflow_id = %s WHERE use_case_id = %s",
                (held.id, layout.use_case_id),
            )
            # The grade made just now, so the turn on never reads one made under other rules,
            # as builder 0042 leaves it (the Fable review of DG10, minor 4). The document goes
            # with its own run digest, the pressed one, as every writer stores them (the Fable
            # review of W9b, finding 5).
            await uow.conn.execute(
                "UPDATE builder.use_case_versions SET n8n_version_id = %s, document = %s,"
                " digest = %s, digests_before = '{}', grade = %s, findings = %s, graded_by = %s"
                " WHERE use_case_id = %s AND version = %s",
                (
                    held.version_id,
                    json(held.document),
                    run_digest(held.document),
                    graded.grade,
                    json([f.text for f in graded.findings]),
                    grading_mark(rules.error_workflow, rules.time_zone),
                    layout.use_case_id,
                    layout.version,
                ),
            )
        log.info(
            "moved %s into n8n as %s, a draft, for deploy %s",
            layout.use_case_id,
            held.id,
            deploy.deploy_id,
        )
        settings = held.document.get("settings")
        return Moved(
            layout.version,
            held.id,
            held.version_id,
            dict(cast(Mapping[str, Any], settings)) if isinstance(settings, Mapping) else {},
            held.document,
        )

    async def _held(self, n8n: Moving, layout: Layout) -> N8nWorkflow | Stop | None:
        """The workflow n8n holds for it already, when it is the kept version and nothing of it
        is live. One a try created and never recorded a version of is removed, so the move makes
        it again. One recorded before that n8n holds changed is never written over."""
        if layout.n8n_workflow_id is None:
            return None
        found = await n8n.look(layout.n8n_workflow_id)
        if (
            found is not None
            and found.active_version_id is None
            and run_digest(found.document) == layout.digest
        ):
            return found
        if found is not None and layout.n8n_version_id is not None:
            return Stop(CHANGED_IN_N8N)
        if found is not None:
            await n8n.remove(found.id)
        await self._named(layout.use_case_id, None)
        return None

    async def _named(self, use_case_id: str, workflow_id: str | None) -> None:
        """Kept at once, outside the move's own transaction, so a try cut off after n8n created
        the workflow leaves the next try the id to look for."""
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.use_cases SET n8n_workflow_id = %s WHERE use_case_id = %s",
                (workflow_id, use_case_id),
            )


class PlannerApprovals:
    """The deploy approval's side for a Planner layout, which the approval page and Home read
    through DraftedWorkflows (`ApprovalSide`): filed under the workflow's own id."""

    def __init__(
        self,
        db: Database,
        rules: Rules,
        deploys: Deploys,
        simulations: UseCaseSimulations | None = None,
    ) -> None:
        self._db = db
        self._rules = rules
        self._deploys = deploys
        self._cards = CardLibrary(db)
        self._simulations = simulations

    def owns(self, drafted_id: str) -> bool:
        return drafted_id.startswith(OURS)

    async def approval(
        self, state: SetUpState, viewer: Principal, reworded: bool
    ) -> SideApproval | None:
        async with self._db.connection("builder") as conn:
            layout = await _layout(conn, state.request.drafted_id, deleted_too=True)
        if layout is None:
            return None
        return SideApproval(
            name=layout.name,
            use_case_id=layout.use_case_id,
            report=await _explained(self._cards, self._rules, layout),
            held=await self.held_now(state),
            after_yes=None,
            document=layout.document,
            simulation=None
            if self._simulations is None
            else await self._simulations.of_version(layout.document),
            owner=layout.owner,
        )

    async def held_now(self, state: SetUpState) -> str | None:
        """Why a yes can't be taken on it today: it was deleted, its version changed since the
        press, or it no longer passes today's safety check."""
        async with self._db.connection("builder") as conn:
            layout = await _layout(conn, state.request.drafted_id)
        if layout is None:
            return GONE
        deploy = await self._deploys.of_approval(state.request.id)
        pressed = None if deploy is None else deploy.digest
        if not is_yes_to(layout.digest, layout.digests_before, state.request.digest, pressed):
            return CHANGED
        rules = await self._rules.todays_rules()
        if rules.error_workflow is not None:
            graded = grade(layout.document, rules.error_workflow, rules.time_zone, rules.known)
            if graded.grade != "can_run":
                return NOT_SAFE_NOW
        return None

    async def approved(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain:
        """Deploys takes it on from the approval."""
        await self._deploys.decided(approved.approval_id)
        return SetUpFinished()

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None:
        """A deploy keeps its own tries, so nothing gives up here."""


async def _report(cards: CardLibrary, rules: Rules, layout: Layout) -> WorkflowReport:
    library = {c.card_id: c for c in await cards.list()}
    return workflow_report(SetUp("planner", layout.document, library), await rules.todays_rules())


async def _explained(cards: CardLibrary, rules: Rules, layout: Layout) -> WorkflowExplained:
    return view_of(await _report(cards, rules, layout), layout.use_case_id, layout.name)


async def _layout(conn: Connection, use_case_id: str, deleted_too: bool = False) -> Layout | None:
    """The Planner's layout, kept with the cards it was laid out from, which each edit of the
    draft in the sandbox keeps. A drafted workflow's version has no cards, and one made in n8n
    has a maker there."""
    row = await (
        await conn.execute(
            "SELECT u.use_case_id, u.owner, u.paused_at, u.paused_by, u.deleted_at,"
            " u.deleted_by, u.draft, u.changed_outside_at, u.changed_outside, u.engine,"
            " u.n8n_workflow_id, v.version, v.name, v.document, v.digest, v.n8n_version_id,"
            " v.also, v.made, v.made_by, v.digests_before"
            " FROM builder.use_cases u JOIN builder.use_case_versions v"
            " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
            " WHERE u.use_case_id = %s AND v.template = %s AND u.made_in_n8n_by IS NULL"
            " AND EXISTS (SELECT 1 FROM builder.use_case_cards c"
            " WHERE c.use_case_id = v.use_case_id AND c.version = v.version)",
            (use_case_id, AGENT_CARDS.key),
        )
    ).fetchone()
    if row is None or row["document"] is None or row["digest"] is None:
        return None
    if row["deleted_at"] is not None and not deleted_too:
        return None
    return Layout(
        use_case_id=row["use_case_id"],
        owner=UserId(row["owner"]),
        name=row["name"],
        version=int(row["version"]),
        document=cast(dict[str, Any], row["document"]),
        digest=row["digest"],
        draft=isinstance(lifecycle_of(row), Draft),
        in_n8n=row["engine"] == "own",
        n8n_workflow_id=row["n8n_workflow_id"],
        n8n_version_id=row["n8n_version_id"],
        authors=_authors(row),
        digests_before=frozenset(row["digests_before"]),
    )


def _authors(row: Mapping[str, Any]) -> frozenset[UserId]:
    """Everyone the version names as its authors, and whoever made it through a sandbox copy,
    whom a version kept before its authors held the editor names only as its maker."""
    authors = {a.by for a in authors_from(row["also"]) if a.by is not None}
    if row["made"] == "changed" and row["made_by"] is not None:
        authors.add(UserId(row["made_by"]))
    return frozenset(authors)
