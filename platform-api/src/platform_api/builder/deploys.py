"""Deploy to live (ADR 0061, section 1): one press takes a version from the sandbox to on.

Each press is one deploy, a state machine kept in builder.deploys and logged step by step in
builder.deploy_steps. With the approval switch on, the press sends a deploy approval and waits;
with it off, it records that approval was off and goes. Then the target moves the version into the
platform's n8n, the real test run tries it, which writes nothing, and the version goes live in the
name of the person who pressed. A test that fails leaves the workflow off with the reason.

Each step is keyed by the deploy's id and asks again what is already done, so a worker restart
picks a deploy up where it stopped and never makes a second workflow. A deploy that is on is the
record of a deployed version ("Hold one meaning of deployed version", DEPLOY-GATE-PLAN): its run
digest, n8n's workflow and version ids and the settings it went live with, who pressed and who
approved or that approval was off, each system's address and account, and for each write whether
every path to it passes an Ask an Approver step."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, LiteralString, Protocol, cast, get_args

from psycopg import sql

from platform_api.builder.card_store import CardLibrary
from platform_api.builder.versions import run_digest
from platform_api.builder.workflow_report import SetUp, Team, workflow_report
from platform_api.db import Connection, Database, UnitOfWork, hold_workflow, json
from platform_api.orchestration import (
    RETRY_POLICY,
    ApprovalOff,
    Approved,
    Closed,
    Declined,
    DeployApprovals,
    DeployAsk,
    Ended,
    RetryPolicy,
    RolesNow,
    SwitchState,
    TryAgain,
    asked_before_writes,
)
from platform_api.shared import ApprovalId, Principal, Role, UserId, new_id

log = logging.getLogger(__name__)

type DeployState = Literal[
    "pressed",
    "waiting",
    "approved",
    "approval_off",
    "moved",
    "tested",
    "on",
    "test_failed",
    "failed",
    "declined",
    "withdrawn",
    "expired",
]
type Approval = Literal["asked", "off", "before_adr_0061"]
"""asked: an Approver decides, or decided. off: the switch was off at the press. before_adr_0061:
a version that went live before Deploy to live, with no Approver on record."""

ORDER: Final[tuple[DeployState, ...]] = cast(
    tuple[DeployState, ...], get_args(DeployState.__value__)
)
"""The states in the order a deploy takes them, so steps kept in the same moment read in order."""
GOING: Final[frozenset[DeployState]] = frozenset(
    {"pressed", "waiting", "approved", "approval_off", "moved", "tested"}
)
"""A deploy still on its way. A workflow has one at most."""
WORKED: Final[frozenset[DeployState]] = frozenset({"approved", "approval_off", "moved", "tested"})
"""The states whose next step the worker takes on its own."""
NEXT: Final[Mapping[DeployState, frozenset[DeployState]]] = {
    "pressed": frozenset({"waiting", "approval_off", "withdrawn", "failed"}),
    "waiting": frozenset({"approved", "declined", "withdrawn", "expired"}),
    "approved": frozenset({"moved", "failed", "withdrawn"}),
    "approval_off": frozenset({"moved", "failed", "withdrawn"}),
    "moved": frozenset({"tested", "test_failed", "failed", "withdrawn"}),
    "tested": frozenset({"on", "failed", "withdrawn"}),
}
"""Every step a deploy may take. Nothing leaves an ended state. A press withdraws a deploy that
gave up at any step before on (`ends_at_a_press`)."""
BY_THE_PRESSER: Final[frozenset[DeployState]] = frozenset({"pressed", "approval_off", "on"})
"""The steps logged in the name of the person who pressed: the press, the press with approval
off, and the turn on, which publishes the version as theirs."""
LEASE: Final = timedelta(minutes=5)
"""Long enough for a step to move a workflow into n8n and read it back."""
POLL: Final = timedelta(seconds=2)
"""How soon to look at a test run again."""
WORK_EVERY: Final = timedelta(seconds=5)

ASKED_WORDS: Final = "Waits for an Approver"
SKIPPED_WORDS: Final = "Some paths skip the Ask an Approver step"
TEST_FAILED: Final = "The test run didn't pass, so it stays off."
TEST_DIDNT_START: Final = "The test run didn't start, so it stays off."
NOT_SAFE_NOW: Final = "It no longer passes the safety check, so it stays off."
GONE: Final = "The workflow was deleted since."
NOT_THE_MOVED_VERSION: Final = (
    "Another version was saved after it moved into n8n, so it stays off. Press Deploy to live "
    "again."
)
NO_LONGER_AN_OPERATOR: Final = (
    "The person who pressed Deploy to live is no longer an Operator, so it stays off. An Operator "
    "can press Deploy to live again."
)


@dataclass(frozen=True)
class SystemPlace:
    """A system a version uses, with the address and account the platform holds for it."""

    system: str
    address: str | None
    account: str | None


@dataclass(frozen=True)
class AskedWrite:
    block: str
    asked: bool
    """Every path to it leaves an Ask an Approver step by its Yes exit."""


@dataclass(frozen=True)
class Described:
    systems: tuple[SystemPlace, ...]
    writes: tuple[AskedWrite, ...]


@dataclass(frozen=True)
class Deploy:
    deploy_id: str
    use_case_id: str
    subject_id: str | None
    """The id its deploy approval is filed under: a drafted workflow's, a Planner layout's
    workflow id, a change's or a fix's. None for a record from before Deploy to live."""
    revision: int | None
    digest: str | None
    state: DeployState
    pressed_by: UserId
    pressed_at: datetime
    approval: Approval
    approval_id: ApprovalId | None
    approved_by: UserId | None
    approval_off_by: UserId | None
    approval_off_at: datetime | None
    version: int | None
    n8n_workflow_id: str | None
    n8n_version_id: str | None
    settings: Mapping[str, Any] | None
    run_digest: str | None
    described: Described | None
    """None until the worker works it out, as for a record from before Deploy to live."""
    test_run_id: str | None
    words: str | None
    """Why it ended as it did, in words to show: the decline's reason, or why the test or the
    move didn't pass."""
    gave_up: bool
    held_for_a_press: bool
    """Its next step waits for someone to press Deploy to live, as a fix an Approver approved
    before Deploy to live waits (builder 0039)."""


@dataclass(frozen=True)
class Moved:
    version: int
    n8n_workflow_id: str
    n8n_version_id: str
    settings: Mapping[str, Any]
    document: Mapping[str, Any]
    """The version as n8n holds it, whose run digest the record keeps."""
    test_run_id: str | None = None
    """Its test run, when the move started it too, as a change's or a fix's move beside the
    version in use does."""


@dataclass(frozen=True)
class Live:
    """The version the turn on put in use, as n8n holds it."""

    version: int
    n8n_version_id: str


@dataclass(frozen=True)
class Stop:
    """It can't go on, for good, in words to show."""

    words: str


@dataclass(frozen=True)
class Passed:
    pass


class Target(Protocol):
    """What one kind of version does at its own steps: a drafted workflow's (DG4), a Planner
    layout's (DG5), and a change's or a fix's beside the version in use (DG6). Each call is for
    one deploy, so asking twice changes nothing."""

    def owns(self, deploy: Deploy) -> bool: ...

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        """The deploy approval for the version, with its parties, or why it can't go."""
        ...

    async def document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        """The version the deploy names, as it will go into n8n."""
        ...

    async def move(self, deploy: Deploy, by: Principal) -> Moved | Stop | TryAgain:
        """The version in the platform's n8n, not yet live: created, read back and its digest
        compared, or one an earlier try left there adopted. `by` pressed Deploy to live."""
        ...


class TurnsOn(Protocol):
    async def turn_on(self, deploy: Deploy, by: Principal) -> Live | Stop | TryAgain:
        """Publishes the version the deploy moved, and nothing else."""
        ...


class Trials(TurnsOn, Protocol):
    """The use case builder's test run and turn on, which the deploy runs in the name of the
    person who pressed."""

    async def start(self, use_case_id: str, by: Principal, key: str) -> str | Stop: ...

    async def outcome(self, run_id: str) -> Passed | Stop | None:
        """None while the test run still runs."""
        ...


class Rules(Protocol):
    async def todays_rules(self) -> Team: ...


class Switch(Protocol):
    async def state(self) -> SwitchState: ...


@dataclass(frozen=True)
class Pressing:
    """A version a target checked and may deploy now."""

    use_case_id: str
    subject_id: str | None
    revision: int | None
    digest: str
    ask: DeployAsk
    document: Mapping[str, Any]


@dataclass(frozen=True)
class Reached:
    state: DeployState
    fields: Mapping[str, object]
    by: UserId | None = None


@dataclass(frozen=True)
class Wait:
    pass


type Step = Reached | Wait | TryAgain


class Deploys:
    def __init__(
        self,
        db: Database,
        approvals: DeployApprovals,
        switch: Switch,
        people: RolesNow,
        trials: Trials,
        rules: Rules,
        held: Mapping[str, SystemPlace],
        retry: RetryPolicy = RETRY_POLICY,
    ) -> None:
        self._db = db
        self._approvals = approvals
        self._switch = switch
        self._people = people
        self._trials = trials
        self._rules = rules
        self._held = held
        self._retry = retry
        self._cards = CardLibrary(db)
        self._targets: list[tuple[Target, TurnsOn]] = []
        self._wake = asyncio.Event()

    def serve(self, target: Target, turns_on: TurnsOn | None = None) -> None:
        """A target, bound once both are built, with its own turn on where the builder's isn't
        the one, as for a version that replaces the one in use."""
        self._targets.append((target, turns_on or self._trials))

    def nudge(self) -> None:
        self._wake.set()

    async def press(self, pressing: Pressing, person: Principal) -> Deploy:
        """Deploy to live. With the switch on it asks an Approver; off, it goes at once. The
        switch is read under the workflow's deploy lock, so the press and its record name the
        same switch. Pressing again while a deploy is on its way answers that deploy, and tries a
        step that gave up again, unless the switch says that deploy must end and this press start
        afresh (`ends_at_a_press`)."""
        deploy_id = new_id("dep")
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"deploy:{pressing.use_case_id}", alone=True)
            off = await self._off()
            going = await _going(uow.conn, pressing.use_case_id)
            if going is not None and ends_at_a_press(going, off):
                if going.state == "waiting" and going.subject_id is not None:
                    await self._approvals.withdraw_waiting(going.subject_id)
                await self._reach(going, Reached("withdrawn", {}, person.user_id))
                going = None
            if going is None:
                described = await self._describe(pressing.document)
                await _insert(uow, deploy_id, pressing, person, off, described)
            elif going.gave_up or going.held_for_a_press:
                await _again(uow.conn, going, person.user_id, uow.now)
        self.nudge()
        if going is not None:
            return going
        log.info(
            "%s pressed Deploy to live on %s, approval %s",
            person.user_id,
            pressing.use_case_id,
            "off" if off else "asked",
        )
        deploy = await self.get(deploy_id)
        assert deploy is not None
        if off is None:
            deploy = await self._send(deploy, pressing.ask)
        return deploy

    async def decided(self, approval_id: ApprovalId) -> None:
        """The deploy approval has an answer, or ended: the deploy follows it now."""
        deploy = await self.of_approval(approval_id)
        if deploy is not None and deploy.state == "waiting":
            await self._follow(deploy)
        self.nudge()

    async def follow(self, use_case_id: str) -> None:
        """The workflow's deploy that waits for an Approver follows its request now, as when a
        new revision replaced it or a discard withdrew it."""
        going = await self.going(use_case_id)
        if going is not None and going.state == "waiting":
            await self._follow(going)

    async def withdraw(self, deploy: Deploy, by: UserId) -> None:
        """Ends a deploy that n8n stopped taking before the move, as its drafted workflow is
        discarded."""
        await self._reach(deploy, Reached("withdrawn", {}, by))

    async def get(self, deploy_id: str) -> Deploy | None:
        return await self._one("deploy_id = %s", deploy_id)

    async def latest(self, use_case_id: str) -> Deploy | None:
        """The newest deploy of the workflow, a record from before Deploy to live included."""
        return await self._one(
            "use_case_id = %s ORDER BY pressed_at DESC, deploy_id DESC LIMIT 1", use_case_id
        )

    async def of_subject(self, subject_id: str) -> Deploy | None:
        """The newest deploy filed under a drafted workflow, a change or a fix."""
        return await self._one(
            "subject_id = %s ORDER BY pressed_at DESC, deploy_id DESC LIMIT 1", subject_id
        )

    async def going(self, use_case_id: str) -> Deploy | None:
        async with self._db.connection("builder") as conn:
            return await _going(conn, use_case_id)

    async def of_approval(self, approval_id: ApprovalId) -> Deploy | None:
        return await self._one("approval_id = %s", approval_id)

    async def record_of(self, n8n_workflow_id: str, n8n_version_id: str) -> Deploy | None:
        """The record that makes this n8n version deployed, if one does: a deploy that is on.
        DG7's first call compares the settings too (spike DG-S2)."""
        return await self._one(
            "n8n_workflow_id = %s AND n8n_version_id = %s AND state = 'on'"
            " ORDER BY pressed_at DESC LIMIT 1",
            n8n_workflow_id,
            n8n_version_id,
        )

    async def steps(self, deploy_id: str) -> list[tuple[DeployState, UserId | None]]:
        """The deploy's log, in order."""
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT state, by FROM builder.deploy_steps WHERE deploy_id = %s"
                    " ORDER BY at, array_position(%s, state)",
                    (deploy_id, list(ORDER)),
                )
            ).fetchall()
        return [(r["state"], None if r["by"] is None else UserId(r["by"])) for r in rows]

    async def work_forever(self, stop: asyncio.Event, every: timedelta = WORK_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.work_once()
            except Exception:
                log.exception("the deploys' worker failed")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), every.total_seconds())

    async def work_once(self, now: datetime | None = None) -> None:
        """Sends each press still to be sent, follows each deploy waiting for an Approver, works
        out what each record is missing, then takes every step that is due."""
        now = now or self._db.clock()
        await self._each("state = 'pressed'", self._resend)
        await self._each("state = 'waiting'", self._follow)
        await self._each("systems IS NULL OR run_digest IS NULL AND state = 'on'", self._fill)
        async with self._db.transaction("builder") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT deploy_id FROM builder.deploys WHERE state = ANY(%s)"
                    " AND next_at <= %s AND gave_up_at IS NULL"
                    " ORDER BY next_at FOR UPDATE SKIP LOCKED",
                    (sorted(WORKED), now),
                )
            ).fetchall()
            for row in rows:
                await uow.conn.execute(
                    "UPDATE builder.deploys SET next_at = %s, attempt = attempt + 1"
                    " WHERE deploy_id = %s",
                    (now + LEASE, row["deploy_id"]),
                )
        for row in rows:
            deploy = await self.get(row["deploy_id"])
            assert deploy is not None
            try:
                step = await self._step(deploy)
            except Exception as error:
                log.exception("deploy %s: the %s step failed", deploy.deploy_id, deploy.state)
                step = TryAgain(f"the step could not be done ({type(error).__name__})")
            try:
                await self._after(deploy, step, now)
            except Exception:
                log.exception("deploy %s: the %s step was not kept", deploy.deploy_id, deploy.state)

    async def _each(self, where: LiteralString, take: Callable[[Deploy], Awaitable[None]]) -> None:
        """Takes each deploy alone. One the worker can't take is logged and left where it is, so
        nothing of it moves, and the rest go on."""
        for deploy in await self._all(where):
            try:
                await take(deploy)
            except Exception:
                log.exception("deploy %s: the worker could not take it", deploy.deploy_id)

    async def _step(self, deploy: Deploy) -> Step:
        presser = await self._presser(deploy)
        if presser is None:
            return Reached("failed", {"words": NO_LONGER_AN_OPERATOR})
        match deploy.state:
            case "approved" | "approval_off":
                return await self._move(deploy, presser)
            case "moved":
                return await self._test(deploy, presser)
            case _:
                return await self._turn_on(deploy, presser)

    async def _move(self, deploy: Deploy, presser: Principal) -> Step:
        match await self._target(deploy).move(deploy, presser):
            case Moved() as moved:
                return Reached(
                    "moved",
                    {
                        "version": moved.version,
                        "n8n_workflow_id": moved.n8n_workflow_id,
                        "n8n_version_id": moved.n8n_version_id,
                        "settings": json(dict(moved.settings)),
                        "run_digest": run_digest(moved.document),
                        **({} if moved.test_run_id is None else {"test_run_id": moved.test_run_id}),
                    },
                )
            case Stop(words):
                return Reached("failed", {"words": words})
            case TryAgain() as again:
                return again

    async def _test(self, deploy: Deploy, presser: Principal) -> Step:
        if deploy.test_run_id is None:
            key = f"deploy-test:{deploy.deploy_id}"
            match await self._trials.start(deploy.use_case_id, presser, key):
                case Stop(words):
                    return Reached("test_failed", {"words": words})
                case run_id:
                    await self._set(deploy, {"test_run_id": run_id})
                    deploy = replace(deploy, test_run_id=run_id)
        assert deploy.test_run_id is not None
        match await self._trials.outcome(deploy.test_run_id):
            case None:
                return Wait()
            case Passed():
                return Reached("tested", {})
            case Stop(words):
                return Reached("test_failed", {"words": words})

    async def _turn_on(self, deploy: Deploy, presser: Principal) -> Step:
        match await self._turns_on(deploy).turn_on(deploy, presser):
            case Live(version, n8n_version_id):
                fields = {"version": version, "n8n_version_id": n8n_version_id}
                return Reached("on", fields, deploy.pressed_by)
            case Stop(words):
                return Reached("failed", {"words": words})
            case TryAgain() as again:
                return again

    async def _after(self, deploy: Deploy, step: Step, now: datetime) -> None:
        match step:
            case Reached() as reached:
                await self._reach(deploy, reached)
            case Wait():
                await self._set(deploy, {"next_at": now + POLL, "attempt": 0})
            case TryAgain(detail):
                tried = await self._attempt(deploy.deploy_id)
                log.warning(
                    "deploy %s: %s failed on try %d: %s",
                    deploy.deploy_id,
                    deploy.state,
                    tried,
                    detail,
                )
                if tried <= len(self._retry.delays):
                    await self._set(
                        deploy, {"next_at": now + self._retry.delays[tried - 1], "error": detail}
                    )
                else:
                    await self._set(deploy, {"gave_up_at": now, "error": detail})

    async def _reach(self, deploy: Deploy, reached: Reached) -> None:
        """One step, once: from the state the deploy is in now, to one NEXT allows."""
        assert reached.state in NEXT.get(deploy.state, frozenset()), (deploy.state, reached)
        due = reached.state in WORKED
        by = reached.by
        if by is None and reached.state in BY_THE_PRESSER:
            by = deploy.pressed_by
        async with self._db.transaction("builder") as uow:
            fields = {
                **reached.fields,
                "state": reached.state,
                "next_at": uow.now if due else None,
                "attempt": 0,
                "error": None,
                "gave_up_at": None,
            }
            done = await uow.conn.execute(
                _update(fields, "deploy_id = %(deploy_id)s AND state = %(was)s"),
                {**fields, "deploy_id": deploy.deploy_id, "was": deploy.state},
            )
            if done.rowcount == 1:
                await _log(uow.conn, deploy.deploy_id, reached.state, by, uow.now)
        if done.rowcount == 1:
            log.info("deploy %s: %s, then %s", deploy.deploy_id, deploy.state, reached.state)
            if due:
                self.nudge()

    async def _send(self, deploy: Deploy, ask: DeployAsk) -> Deploy:
        request = await self._approvals.send(ask)
        await self._reach(deploy, Reached("waiting", {"approval_id": request.id}))
        sent = await self.get(deploy.deploy_id)
        assert sent is not None
        return sent

    async def _resend(self, deploy: Deploy) -> None:
        """A press whose request a restart cut off, or one the migration made again for a request
        it ended, which always asks an Approver, as its sender asked for one."""
        if await self._presser(deploy) is None:
            await self._reach(deploy, Reached("failed", {"words": NO_LONGER_AN_OPERATOR}))
            return
        match await self._target(deploy).ask(deploy):
            case Stop(words):
                await self._reach(deploy, Reached("failed", {"words": words}))
            case ask:
                await self._send(deploy, ask)

    async def _follow(self, deploy: Deploy) -> None:
        assert deploy.approval_id is not None
        state = await self._approvals.get(deploy.approval_id)
        if state is None:
            return
        match state.status:
            case Approved(approvers):
                approver = approvers[-1]
                await self._reach(deploy, Reached("approved", {"approved_by": approver}, approver))
            case Declined(decider, _):
                reason = next((d.reason for d in state.decisions if d.by == decider), None)
                await self._reach(deploy, Reached("declined", {"words": reason}, decider))
            case Closed(Ended.EXPIRED):
                await self._reach(deploy, Reached("expired", {}))
            case Closed():
                await self._reach(deploy, Reached("withdrawn", {}))
            case _:
                pass

    async def _fill(self, deploy: Deploy) -> None:
        """What a record from before Deploy to live, or a press the migration made, is missing,
        worked out from the version it names."""
        document = await self._document(deploy)
        if document is None:
            return
        fields: dict[str, object] = {}
        if deploy.described is None:
            described = await self._describe(document)
            fields |= {
                "systems": _systems_json(described.systems),
                "writes": _writes_json(described.writes),
            }
        if deploy.run_digest is None and deploy.state == "on":
            fields["run_digest"] = run_digest(document)
        await self._set(deploy, fields)

    async def _document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        if deploy.subject_id is not None and deploy.state != "on":
            return await self._target(deploy).document(deploy)
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT document FROM builder.use_case_versions"
                    " WHERE use_case_id = %s AND version = %s",
                    (deploy.use_case_id, deploy.version),
                )
            ).fetchone()
        return None if row is None else row["document"]

    async def _describe(self, document: Mapping[str, Any]) -> Described:
        cards = {c.card_id: c for c in await self._cards.list()}
        report = workflow_report(SetUp("n8n", document, cards), await self._rules.todays_rules())
        systems = dict.fromkeys(t.system for t in report.touches if t.system is not None)
        return Described(
            tuple(self._held.get(name, SystemPlace(name, None, None)) for name in systems),
            tuple(AskedWrite(b, a) for b, a in asked_before_writes(document).items()),
        )

    async def approval_off(self) -> ApprovalOffFlip | None:
        """Who turned the approval switch off and when, while it is off."""
        return await self._off()

    async def _off(self) -> ApprovalOffFlip | None:
        state = await self._switch.state()
        return (
            ApprovalOffFlip(state.last.by, state.last.at)
            if isinstance(state, ApprovalOff)
            else None
        )

    async def _presser(self, deploy: Deploy) -> Principal | None:
        """The person who pressed, with the roles they hold now, read as each step runs: a step
        never runs for someone who is no longer an Operator or no longer on the People list."""
        async with self._db.transaction("orchestration") as uow:
            roles = await self._people.roles_now(uow, deploy.pressed_by)
        if roles is None or Role.OPERATOR not in roles:
            log.warning(
                "deploy %s: %s is no longer an Operator", deploy.deploy_id, deploy.pressed_by
            )
            return None
        names = await self._approvals.names([deploy.pressed_by])
        return Principal(deploy.pressed_by, roles, names[deploy.pressed_by])

    def _target(self, deploy: Deploy) -> Target:
        return next(target for target, _ in self._targets if target.owns(deploy))

    def _turns_on(self, deploy: Deploy) -> TurnsOn:
        return next(turns_on for target, turns_on in self._targets if target.owns(deploy))

    async def _attempt(self, deploy_id: str) -> int:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT attempt FROM builder.deploys WHERE deploy_id = %s", (deploy_id,)
                )
            ).fetchone()
        assert row is not None
        return int(row["attempt"])

    async def _set(self, deploy: Deploy, fields: Mapping[str, object]) -> None:
        if not fields:
            return
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                _update(fields, "deploy_id = %(deploy_id)s"),
                {**fields, "deploy_id": deploy.deploy_id},
            )

    async def _one(self, where: LiteralString, *values: object) -> Deploy | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(f"SELECT * FROM builder.deploys WHERE {where}", values)
            ).fetchone()
        return None if row is None else _deploy(row)

    async def _all(self, where: LiteralString) -> list[Deploy]:
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    f"SELECT * FROM builder.deploys WHERE {where} ORDER BY pressed_at"
                )
            ).fetchall()
        return [_deploy(row) for row in rows]


@dataclass(frozen=True)
class ApprovalOffFlip:
    by: UserId
    at: datetime


def _update(fields: Mapping[str, object], where: LiteralString) -> sql.Composed:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder(name)) for name in fields
    )
    return sql.SQL("UPDATE builder.deploys SET {} WHERE ").format(assignments) + sql.SQL(where)


def still_in_place(described: Described | None, held: Mapping[str, SystemPlace]) -> bool:
    """Every system a record names still has the address and account it names, as "Hold one
    meaning of deployed version" asks. A system recorded with no address is never in place,
    since nothing says where it pointed, and nor is a record not yet described. DG7 asks this at
    a run's first call."""
    return described is not None and all(
        place.address is not None and held.get(place.system) == place for place in described.systems
    )


def ends_at_a_press(going: Deploy, off: ApprovalOffFlip | None) -> bool:
    """A press ends the deploy on its way, and starts a new one, when the switch has changed
    what that deploy waits for (ADR 0061, section 2). With the switch off, one still waiting for
    an Approver goes at once. With it on, one pressed with approval off that gave up asks an
    Approver: pressing again must never take it live with no yes. One still trying is left to
    finish as it was pressed, since a step may be running."""
    if off is not None:
        return going.state == "waiting"
    return going.approval == "off" and going.gave_up


def write_words(write: AskedWrite) -> str:
    """How the deploy approval page says whether the write waits for an Approver on each run."""
    return ASKED_WORDS if write.asked else SKIPPED_WORDS


async def _going(conn: Connection, use_case_id: str) -> Deploy | None:
    row = await (
        await conn.execute(
            "SELECT * FROM builder.deploys WHERE use_case_id = %s AND state = ANY(%s)",
            (use_case_id, sorted(GOING)),
        )
    ).fetchone()
    return None if row is None else _deploy(row)


async def _insert(
    uow: UnitOfWork,
    deploy_id: str,
    pressing: Pressing,
    person: Principal,
    off: ApprovalOffFlip | None,
    described: Described,
) -> None:
    await uow.conn.execute(
        "INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision,"
        " digest, state, pressed_by, pressed_at, approval, approval_off_by,"
        " approval_off_at, systems, writes, next_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            deploy_id,
            pressing.use_case_id,
            pressing.subject_id,
            pressing.revision,
            pressing.digest,
            "pressed" if off is None else "approval_off",
            person.user_id,
            uow.now,
            "asked" if off is None else "off",
            None if off is None else off.by,
            None if off is None else off.at,
            _systems_json(described.systems),
            _writes_json(described.writes),
            None if off is None else uow.now,
        ),
    )
    await _log(uow.conn, deploy_id, "pressed", person.user_id, uow.now)
    if off is not None:
        await _log(uow.conn, deploy_id, "approval_off", person.user_id, uow.now)


async def _again(conn: Connection, deploy: Deploy, by: UserId, now: datetime) -> None:
    """A press on a deploy that gave up tries its step again, and the log names who pressed. A
    press on one held for a press makes it theirs: its steps run in their name."""
    fields: dict[str, object] = {"gave_up_at": None, "attempt": 0, "error": None, "next_at": now}
    if deploy.held_for_a_press:
        fields |= {"pressed_by": by, "pressed_at": now}
    await conn.execute(
        _update(fields, "deploy_id = %(deploy_id)s"), {**fields, "deploy_id": deploy.deploy_id}
    )
    await _log(conn, deploy.deploy_id, "pressed", by, now)


async def _log(
    conn: Connection, deploy_id: str, state: DeployState, by: UserId | None, at: datetime
) -> None:
    """One row for each state a deploy reaches, and one for each press, which may come again."""
    await conn.execute(
        "INSERT INTO builder.deploy_steps (deploy_id, state, by, at) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT DO NOTHING",
        (deploy_id, state, by, at),
    )


def _systems_json(systems: Sequence[SystemPlace]) -> object:
    return json([{"system": s.system, "address": s.address, "account": s.account} for s in systems])


def _writes_json(writes: Sequence[AskedWrite]) -> object:
    return json([{"block": w.block, "asked": w.asked} for w in writes])


def _deploy(row: Mapping[str, Any]) -> Deploy:
    described = None
    if row["systems"] is not None and row["writes"] is not None:
        described = Described(
            tuple(SystemPlace(s["system"], s["address"], s["account"]) for s in row["systems"]),
            tuple(AskedWrite(w["block"], bool(w["asked"])) for w in row["writes"]),
        )
    return Deploy(
        deploy_id=row["deploy_id"],
        use_case_id=row["use_case_id"],
        subject_id=row["subject_id"],
        revision=row["revision"],
        digest=row["digest"],
        state=row["state"],
        pressed_by=UserId(row["pressed_by"]),
        pressed_at=row["pressed_at"],
        approval=row["approval"],
        approval_id=None if row["approval_id"] is None else ApprovalId(row["approval_id"]),
        approved_by=None if row["approved_by"] is None else UserId(row["approved_by"]),
        approval_off_by=None if row["approval_off_by"] is None else UserId(row["approval_off_by"]),
        approval_off_at=row["approval_off_at"],
        version=row["version"],
        n8n_workflow_id=row["n8n_workflow_id"],
        n8n_version_id=row["n8n_version_id"],
        settings=row["settings"],
        run_digest=row["run_digest"],
        described=described,
        test_run_id=row["test_run_id"],
        words=row["words"],
        gave_up=row["gave_up_at"] is not None,
        held_for_a_press=row["state"] in WORKED
        and row["next_at"] is None
        and row["gave_up_at"] is None,
    )
