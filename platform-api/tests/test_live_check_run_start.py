"""The live check at a run's start (ADR 0067, section 5): before any block of the workflow runs,
a scheduled run, Run now, n8n's retry and Start again ask the real systems whether the writes of
the deploy record the run runs under still fit. A result that isn't Fits records the run and
stops it with the result's words, and the run can be retried, checked again.

Jira lines are asked of the practice Jira through the live check as the platform builds it. A
test fails when a system is asked while a database connection is held (`tests.held_connections`).
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, cast

import httpx
import psycopg
import pytest

from platform_api.builder.deploys import Deploy, HeldNow
from platform_api.builder.live_check_rows import LiveCheckRows
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.db import json as db_json
from platform_api.monitoring import CanRetry, RunFailedData, explain_failure
from platform_api.orchestration.live_check_daily import LiveCheckFound
from platform_api.orchestration.live_check_lines import (
    WriteLine,
    line_json,
    lines_json,
    write_lines,
)
from platform_api.orchestration.live_check_run_start import RunStartChecks, StartChecked, Stopping
from platform_api.orchestration.live_checks import LIMITS, DoesntFit, Fits, LiveCheck
from platform_api.orchestration.n8n_calls import (
    STILL_CHECKING,
    Answer,
    ExecutionFacts,
    Publisher,
    RanVersion,
    Recorded,
    Refused,
    SettingsCheck,
    WriteAnswer,
    run_stopped,
)
from platform_api.orchestration.n8n_starts import issue_start
from platform_api.orchestration.people_store import People
from platform_api.orchestration.runs import (
    Acting,
    Failed,
    Failure,
    FailureReason,
    Pending,
    Stage,
    Working,
    fail,
)
from platform_api.orchestration.schedule import Schedule
from platform_api.orchestration.schedule_store import ScheduleBook
from platform_api.orchestration.service import Retried
from platform_api.orchestration.store import Store
from platform_api.orchestration.teams_setup import FlowPoster
from platform_api.shared import Principal, Role, RunId, UseCaseId, UserId
from platform_api.wiring import WithTell
from tests.conftest import PostgresUrls
from tests.held_connections import HELD, tracked
from tests.practice import PracticeKit
from tests.support import ALICE as ALICE_PRESSES
from tests.support import BOB, NOW, SPEC
from tests.test_home import Lab, lab, workflow
from tests.test_live_check_daily import Asked, live_record
from tests.test_live_check_lines import JIRA, block, document, jira_create, locator
from tests.test_live_checks import OURS, checks, createmeta_calls
from tests.test_n8n_calls import ALICE, DEPLOYED, RECORD, RELEASE, WORKFLOW, Calls, t
from tests.test_n8n_engine import READ_BLOCK, Engine, e
from tests.test_n8n_wait import READ
from tests.test_n8n_write import HERE, Writes, w
from tests.test_teams_setup import Flow, teams_setup

pytestmark = pytest.mark.anyio

__all__ = ["e", "lab", "t", "w"]

NEEDS = "Jira project MOCK now needs Component/s on new tickets."
REUSED_FOR = LIMITS.reuse
"""A Fits reading this recent answers a run's start (ADR 0067, section 5)."""
NO_ANSWER = "Jira didn’t answer, so nothing ran."
KEY_REFUSED = "Jira refused the key. An Admin checks it on Settings, Systems."
STOPPED_KINDS = [
    "run_created",
    "execution_linked",
    "live_check_asked",
    "live_check_stopped",
    "run_failed",
]


@dataclass
class Records:
    """The use case builder's deploy records, as a run's start reads and names them."""

    kept: dict[str, list[dict[str, Any]]]
    cleared: list[tuple[str, LiveCheckFound]] = field(
        default_factory=list[tuple[str, LiveCheckFound]]
    )
    named: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def lines(self, record: str) -> Sequence[Mapping[str, Any]] | None:
        return self.kept.get(record)

    async def systems(self, record: str) -> tuple[str, ...]:
        return ("Jira", "Confluence")

    async def found(self, record: str, found: LiveCheckFound, now: datetime) -> None:
        self.cleared.append((record, found))

    async def stopped(self, record: str, run_id: str) -> None:
        self.named.append((record, run_id))


@dataclass
class Live:
    kit: PracticeKit
    records: Records
    asked: Asked
    checks: RunStartChecks


def live_check(db: Any, kit: PracticeKit, lines: Sequence[WriteLine] = (OURS,)) -> Live:
    records = Records({"dep_v1": lines_json(lines)})
    asked = Asked(checks(db, kit))
    return Live(kit, records, asked, RunStartChecks(asked, records, db.clock, sign_ins=None))


@pytest.fixture
def live(t: Calls) -> Live:
    checked = live_check(t.h.db, PracticeKit(t.h.db))
    t.calls.check_writes_with(checked.checks)
    return checked


async def failure_of(t: Calls) -> Failure:
    run = await t.only_run()
    assert isinstance(run.state, Failed)
    return run.state.failure


def asked_nothing_else(kit: PracticeKit) -> None:
    """The practice Jira was asked only what a new ticket needs: no read, no create."""
    assert [call for call in kit.store.calls if call not in createmeta_calls(kit)] == []


# A scheduled run, and our first block as the first call.


async def test_adr_test_1_the_next_scheduled_run_stops_at_its_first_call_and_reads_nothing(
    t: Calls, live: Live
):
    """ADR 0067, test 1, the run half."""
    live.kit.store.require_field("MOCK", "Task", "components")
    t.started("101")

    with tracked():
        refused = await t.call("101", RECORD, "Record the run")

    assert refused == Refused(409, f"Stopped by the live check. {NEEDS}")
    run = await t.only_run()
    failure = await failure_of(t)
    assert (failure.reason, failure.message, failure.retryable, failure.block) == (
        FailureReason.LIVE_CHECK,
        NEEDS,
        True,
        "Record the run",
    )
    assert await t.kinds(run.run_id) == STOPPED_KINDS
    said = {e.kind: e.summary for e in await t.h.log.read_after(run.run_id, 0)}
    assert said["live_check_asked"] == "Asked Jira whether the ticket still fits."
    assert said["live_check_stopped"] == f"Stopped by the live check. {NEEDS}"
    assert live.records.named == [("dep_v1", run.run_id)], "Home shows the row and run as one"
    assert live.records.cleared == []
    asked = len(createmeta_calls(live.kit))
    assert await t.call("101", RECORD, "Record the run") == refused, "n8n's retryOnFail"
    assert await t.call("101") == run_stopped(NEEDS), "no block after it runs"
    assert len(createmeta_calls(live.kit)) == asked, "asked once"
    assert t.sources.reads == [], "nothing was read"
    asked_nothing_else(live.kit)
    assert await live.kit.tickets() == [], "nothing was written"


async def test_our_first_block_as_the_first_call_is_checked_before_it_reads(t: Calls, live: Live):
    live.kit.store.require_field("MOCK", "Task", "components")
    t.started("101")

    with tracked():
        assert await t.call("101") == Refused(409, f"Stopped by the live check. {NEEDS}")

    assert (await failure_of(t)).block == "Read release"
    assert t.sources.reads == []


async def test_a_run_whose_writes_fit_goes_on_and_clears_the_workflow_s_row(t: Calls, live: Live):
    t.started("101")

    with tracked():
        assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=True)

    run = await t.only_run()
    assert isinstance(run.state, Working)
    assert await t.kinds(run.run_id) == ["run_created", "execution_linked", "live_check_asked"]
    assert live.records.cleared == [("dep_v1", "fits")]
    assert live.records.named == []
    assert await t.call("101") is not None and t.sources.reads, "the blocks after it go on"


@pytest.mark.parametrize("status", [503, 429])
async def test_adr_test_3_jira_busy_or_down_stops_the_run_saying_nothing_ran(
    t: Calls, live: Live, status: int
):
    """ADR 0067, test 3, the run half: a 503, or a 429, at the start and again at the one more
    try. The daily half raises no row (test_live_check_daily)."""
    live.kit.store.fail_next(status, times=2)
    t.started("101")

    with tracked():
        assert await t.call("101", RECORD, "Record the run") == Refused(
            409, f"Stopped by the live check. {NO_ANSWER}"
        )

    failure = await failure_of(t)
    assert (failure.reason, failure.message, failure.retryable) == (
        FailureReason.LIVE_CHECK,
        NO_ANSWER,
        True,
    )
    asked_nothing_else(live.kit)


async def test_adr_test_4_a_refused_key_stops_the_run_naming_where_to_check_it(
    t: Calls, live: Live
):
    """ADR 0067, test 4."""
    live.kit.store.fail_next(401)
    t.started("101")

    with tracked():
        await t.call("101", RECORD, "Record the run")

    failure = await failure_of(t)
    assert (failure.reason, failure.message, failure.retryable) == (
        FailureReason.LIVE_CHECK,
        KEY_REFUSED,
        True,
    )
    [event] = [
        e
        for e in await t.h.log.read_after((await t.only_run()).run_id, 0)
        if e.kind == "run_failed"
    ]
    assert isinstance(event.data, RunFailedData) and event.data.reason == "LiveCheck"


async def test_adr_test_5_lines_that_say_not_checked_let_the_run_go_on(t: Calls):
    """ADR 0067, test 5, the run half: n8n's Jira block whose project is set while the run runs,
    and one that adds a comment. Jira is asked nothing, though a new ticket wouldn't fit."""
    picked = jira_create("Pick", project=locator("={{ $json.project }}"))
    comment = block("Comment", JIRA, resource="issueComment", operation="add", issueKey="SUP-1")
    lines = write_lines(document(picked, comment), "Task")
    checked = live_check(t.h.db, PracticeKit(t.h.db), lines)
    checked.kit.store.require_field("MOCK", "Task", "components")
    t.calls.check_writes_with(checked.checks)
    t.started("101")

    with tracked():
        assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=True)

    run = await t.only_run()
    assert isinstance(run.state, Working)
    assert await t.kinds(run.run_id) == ["run_created", "execution_linked"], "nothing was asked"
    assert createmeta_calls(checked.kit) == []
    assert checked.records.cleared == [], "nothing was read, so the row and the daily check stay"


async def test_a_workflow_that_writes_nothing_asks_nothing_and_goes_on(t: Calls):
    checked = live_check(t.h.db, PracticeKit(t.h.db), ())
    t.calls.check_writes_with(checked.checks)
    t.started("101")

    assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=True)

    assert checked.asked.fresh == [False]
    assert checked.records.cleared == [], "no row can be raised for a record with no writes"


async def test_a_held_schedule_s_slot_ends_quietly_first_and_asks_nothing(t: Calls, live: Live):
    """ADR 0067, section 5: the held-schedule rule runs first."""
    live.kit.store.require_field("MOCK", "Task", "components")
    gone = Principal(UserId("gone"), frozenset({Role.OPERATOR}), "Gone")
    await ScheduleBook(t.h.db).save(
        UseCaseId(SPEC.use_case_id), Schedule("monday", "09:00", "Asia/Singapore"), gone
    )
    t.started("101")

    assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=False)

    assert await t.runs() == []
    assert live.asked.fresh == [], "the check isn't asked for a slot that ends quietly"


# n8n's retry, which a retry of a stopped run asks for.


async def test_n8n_s_retry_is_checked_again_and_carries_the_run_on_once_jira_fits(
    t: Calls, live: Live
):
    live.kit.store.require_field("MOCK", "Task", "components")
    t.started("101")
    await t.call("101", RECORD, "Record the run")
    t.h.advance(timedelta(minutes=1))
    t.started("102", "retry", retry_of="101")

    with tracked():
        assert await t.call("102", RECORD, "Record the run") == Refused(
            409, f"Stopped by the live check. {NEEDS}"
        )
    run = await t.only_run()
    assert (await t.kinds(run.run_id)).count("run_failed") == 2, "still doesn't fit"

    live.kit.store.reset_fields()
    t.h.advance(timedelta(minutes=1))
    t.started("103", "retry", retry_of="102")
    with tracked():
        assert await t.call("103", RECORD, "Record the run") == Recorded(goes_on=True)

    joined = await t.only_run()
    assert joined.run_id == run.run_id
    assert isinstance(joined.state, Working) and joined.state.execution == "103"
    assert live.records.cleared == [("dep_v1", "fits")]
    assert live.records.named == [("dep_v1", run.run_id)] * 2


# Run now, at its first call. Run now also checks before its start goes (below).


async def test_a_run_now_start_is_checked_again_at_its_first_call(t: Calls, live: Live):
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "run_now", WORKFLOW, "hook-1")
    t.started("101", "webhook", nonce=str(start.body["nonce"]))
    live.kit.store.fail_next(503, times=2)

    with tracked():
        assert await t.call("101") == Refused(409, f"Stopped by the live check. {NO_ANSWER}")

    failure = await failure_of(t)
    assert (failure.reason, failure.message) == (FailureReason.LIVE_CHECK, NO_ANSWER)
    assert t.sources.reads == []
    assert live.records.named == [("dep_v1", run_id)]


async def test_a_test_run_writes_nothing_so_the_live_check_never_stops_it(t: Calls, live: Live):
    live.kit.store.require_field("MOCK", "Task", "components")
    run_id = await t.pending_run()
    start = await issue_start(t.h.db, "test-start-secret", run_id, "test", WORKFLOW, "hook-1")
    t.started("101", "manual", nonce=str(start.body["nonce"]))

    assert await t.call("101", RECORD, "Record the run") == Recorded(goes_on=True)

    assert isinstance((await t.only_run()).state, Working)
    assert "live_check_stopped" not in await t.kinds(run_id)


# Fail closed: a check that breaks or runs out of time never passes.


class Broken:
    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        raise RuntimeError("the check broke")


class Hangs:
    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        await asyncio.sleep(60)
        raise AssertionError("never reached")


@pytest.mark.parametrize("checks_with", [Broken(), Hangs()], ids=["broke", "out_of_time"])
async def test_a_check_that_doesn_t_finish_stops_the_run(t: Calls, checks_with: Any):
    records = Records({"dep_v1": [line_json(OURS)]})
    t.calls.check_writes_with(
        RunStartChecks(checks_with, records, t.h.db.clock, sign_ins=None, limit_seconds=0.2)
    )
    t.started("101")

    assert await t.call("101", RECORD, "Record the run") == Refused(
        409, "Stopped by the live check. The live check couldn’t finish, so nothing ran."
    )

    failure = await failure_of(t)
    assert (failure.reason, failure.retryable) == (FailureReason.LIVE_CHECK, True)
    assert t.sources.reads == []


async def test_lines_that_can_t_be_read_stop_the_run(t: Calls):
    records = Records({"dep_v1": [{"kind": "from_a_later_release"}]})
    kit = PracticeKit(t.h.db)
    t.calls.check_writes_with(
        RunStartChecks(Asked(checks(t.h.db, kit)), records, t.h.db.clock, sign_ins=None)
    )
    t.started("101")

    assert isinstance(await t.call("101", RECORD, "Record the run"), Refused)
    assert (await failure_of(t)).reason is FailureReason.LIVE_CHECK


@dataclass
class Redeployed:
    """The version's record changes once, after the first look: Deploy to live again between a
    first call's check and its link."""

    looks: int = 0

    async def version(
        self, n8n_workflow_id: str, version_id: str, settings: SettingsCheck
    ) -> RanVersion | None:
        self.looks += 1
        record = "dep_v1" if self.looks == 1 else "dep_v2"
        return RanVersion("can_run", Publisher(ALICE), deployed=replace(DEPLOYED, record=record))


async def test_a_record_that_changed_after_the_check_is_never_linked_unchecked(
    t: Calls, live: Live, monkeypatch: pytest.MonkeyPatch
):
    live.records.kept["dep_v2"] = [line_json(OURS)]
    live.kit.store.require_field("MOCK", "Task", "components")
    monkeypatch.setattr(t.workflows, "version", Redeployed().version)
    t.started("101")

    assert await t.call("101", RECORD, "Record the run") == STILL_CHECKING
    assert await t.runs() == [], "no run was linked unchecked"

    assert await t.call("101", RECORD, "Record the run") == Refused(
        409, f"Stopped by the live check. {NEEDS}"
    )
    assert live.records.named == [("dep_v2", (await t.only_run()).run_id)]


# n8n's retry from the write: its first call is Make the approved changes.


async def stopped_while_acting(w: Writes) -> RunId:
    run = await w.acting()
    state = run.state
    assert isinstance(state, Acting)
    gone = Failure(FailureReason.TIMED_OUT, "The workflow engine did not come back", True)
    moved = fail(state, gone)
    async with w.h.db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, run.run_id, lock=True)
        assert record is not None
        await Store().save_run(uow, record, moved.state)
        await w.h.log.append(uow, run.run_id, moved.events)
    return run.run_id


async def test_n8n_s_retry_from_the_write_is_checked_first_and_writes_nothing(w: Writes):
    checked = live_check(w.h.db, w.h.jira)
    w.calls.check_writes_with(checked.checks)
    run_id = await stopped_while_acting(w)
    checked.kit.store.require_field("MOCK", "Task", "components")
    w.h.advance(REUSED_FOR + timedelta(seconds=1))
    w.retried("201", of="101")

    with tracked():
        assert await w.write("201") == Refused(409, f"Stopped by the live check. {NEEDS}")

    run = await w.run()
    assert isinstance(run.state, Failed)
    assert (run.state.stage, run.state.failure.reason, run.state.failure.retryable) == (
        Stage.ACTING,
        FailureReason.LIVE_CHECK,
        True,
    )
    assert await w.tickets() == [], "nothing was written"

    checked.kit.store.reset_fields()
    w.h.advance(timedelta(minutes=1))
    w.retried("301", of="201")
    answer = await w.write("301")
    assert isinstance(answer, WriteAnswer) and answer.made == 1, "the same yes, no new one"
    assert await w.tickets() == ["MOCK-1"]
    assert checked.records.named == [("dep_v1", run_id)]


# Run now and Start again, through the orchestrator's outbox.


@pytest.fixture
def at_start(e: Engine) -> Live:
    checked = live_check(e.h.db, e.h.jira)
    e.calls.check_writes_with(checked.checks)
    e.starts.check_writes_with(checked.checks)
    return checked


async def test_run_now_whose_write_doesn_t_fit_is_never_sent_to_n8n(e: Engine, at_start: Live):
    at_start.kit.store.require_field("MOCK", "Task", "components")
    run_id = await e.start()

    with tracked():
        await e.tick()

    assert e.trigger.posts == [], "n8n is never asked to run it"
    failed = await e.state(run_id)
    assert isinstance(failed, Failed)
    assert (failed.stage, failed.failure.reason, failed.failure.message) == (
        Stage.PENDING,
        FailureReason.LIVE_CHECK,
        NEEDS,
    )
    assert failed.failure.retryable
    assert await e.h.kinds(run_id) == [
        "run_created",
        "live_check_asked",
        "live_check_stopped",
        "run_failed",
    ]
    assert at_start.records.named == [("dep_v1", run_id)]
    asked_nothing_else(at_start.kit)


async def test_start_again_after_run_now_s_stop_starts_fresh_and_is_checked_again(
    e: Engine, at_start: Live
):
    """A Run now stop has no n8n execution, so Start again sends a new start, which is checked
    again before it goes, and needs no new approval (decided 14 Dec 2026)."""
    at_start.kit.store.fail_next(503, times=2)
    run_id = await e.start()
    await e.tick()
    failed = await e.state(run_id)
    assert isinstance(failed, Failed) and failed.failure.message == NO_ANSWER

    assert isinstance(await e.orchestrator.check_retry(run_id), CanRetry)
    assert await e.orchestrator.retry(run_id, ALICE_PRESSES) == Retried("pending")
    with tracked():
        await e.tick(timedelta(seconds=3))

    assert [post["kind"] for post in e.trigger.posts] == ["retry"]
    [execution] = e.trigger.executions
    with tracked():
        await e.call(execution, READ, "Read release")
    state = await e.state(run_id)
    assert isinstance(state, Working) and state.execution == execution
    kinds = await e.h.kinds(run_id)
    assert kinds.count("live_check_asked") == 2, "once for each attempt"
    assert "approval_requested" not in kinds


async def test_run_now_that_fits_says_once_what_it_asked(e: Engine, at_start: Live):
    run_id = await e.start()
    await e.tick()
    asked = len(createmeta_calls(at_start.kit))
    [execution] = e.trigger.executions

    await e.call(execution, READ, "Read release")

    assert isinstance(await e.state(run_id), Working)
    assert len(createmeta_calls(at_start.kit)) == asked, "its reading from the start answers"
    assert (await e.h.kinds(run_id)).count("live_check_asked") == 1


@dataclass
class JiraSlow:
    """Jira that answers only once the test lets it, as a slow or down Jira keeps the check
    waiting for up to 10 seconds."""

    checks: Asked
    asked: asyncio.Event = field(default_factory=asyncio.Event)
    answer: asyncio.Event = field(default_factory=asyncio.Event)

    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        self.asked.set()
        await self.answer.wait()
        return await self.checks.check(lines, fresh=fresh)


async def test_a_slow_jira_on_run_now_never_holds_a_wake_after_an_approver_s_yes(e: Engine):
    """Run now's live check waits on Jira, so its start is sent aside and the outbox goes on: a
    wake made while Jira hasn't answered goes at once, and the start is still checked before
    n8n is asked to run it, and stops when Jira is down."""
    live = live_check(e.h.db, e.h.jira)
    slow = JiraSlow(live.asked)
    e.starts.check_writes_with(RunStartChecks(slow, live.records, e.h.db.clock, sign_ins=None))
    live.kit.store.fail_next(503, times=2)
    run_now = await e.start()
    stop = asyncio.Event()
    outbox = asyncio.create_task(e.orchestrator.run_forever(stop))
    try:
        await asyncio.wait_for(slow.asked.wait(), 5)
        await e.ask("201")
        await e.decide(BOB)
        async with asyncio.timeout(5):
            while not e.waits.decisions:
                await asyncio.sleep(0.01)

        assert e.waits.decisions == ["yes"], "the wake went while Jira hadn't answered"
        assert not slow.answer.is_set()
        assert isinstance(await e.state(run_now), Pending)
        assert e.trigger.posts == []
    finally:
        slow.answer.set()
        stop.set()
        e.orchestrator.nudge()
        await asyncio.wait_for(outbox, 10)

    failed = await e.state(run_now)
    assert isinstance(failed, Failed) and failed.failure.message == NO_ANSWER
    assert e.trigger.posts == [], "n8n is never asked to run it"


async def test_start_again_of_a_scheduled_stop_is_n8n_s_retry_checked_again(
    e: Engine, at_start: Live
):
    """A stop at the first call of an execution n8n holds is carried on by n8n's own retry from
    that block, whose first call checks again (decided 14 Dec 2026)."""
    at_start.kit.store.require_field("MOCK", "Task", "components")
    e.n8n.executions["101"] = ExecutionFacts(WORKFLOW, "trigger", None, None, "v1")
    await e.call("101", READ, "Read release")
    [run] = await e.runs()
    e.stopped_at("101", READ_BLOCK)

    assert await e.orchestrator.retry(run.run_id, ALICE_PRESSES) == Retried("pending")
    await e.tick(timedelta(seconds=3))
    assert e.records.retries == ["101"]
    retry = next(x for x, facts in e.n8n.executions.items() if facts.mode == "retry")
    at_start.kit.store.reset_fields()

    with tracked():
        await e.call(retry, READ, "Read release")

    joined = await e.state(run.run_id)
    assert isinstance(joined, Working) and joined.execution == retry
    assert e.trigger.posts == []


# What the troubleshooter and Fix it for me say of the stop.


def test_the_troubleshooter_says_nothing_ran_and_to_retry_once_fixed():
    stop = RunFailedData(
        stage="working", reason="LiveCheck", retryable=True, message=NEEDS, block="Record the run"
    )
    advice = explain_failure(stop)
    assert advice.suggested_action == "retry"
    assert advice.explanation == (
        "The live check stopped this try before any step ran, so it read and changed nothing."
    )


def test_the_stop_s_lines_say_what_was_asked_once_for_each_attempt():
    checked = StartChecked("dep_v1", Stopping("key_refused", KEY_REFUSED), ("Jira",), 2)
    asked, stopped = checked.events(3)
    assert (asked.summary, asked.dedupe_key) == (
        "Asked Jira whether the tickets still fit.",
        "live_check_asked:3",
    )
    assert (stopped.summary, stopped.dedupe_key) == (
        f"Stopped by the live check. {KEY_REFUSED}",
        "live_check_stopped:3",
    )
    both = StartChecked("dep_v1", None, ("Jira", "Confluence"), 1)
    [said] = both.events(1)
    assert said.summary == "Asked Jira and Confluence whether the workflow’s writes still fit."
    assert StartChecked("dep_v1", None).events(1) == []


async def test_the_check_is_never_asked_while_a_connection_is_held(t: Calls, live: Live):
    """#495: every test above asks inside tracked(), and Asked fails it when a connection is
    held. This one proves the tracker sees a held connection."""
    with tracked():
        async with t.h.db.transaction("orchestration"):
            assert HELD.get() == 1


# The record's lines, as the use case builder keeps them.


async def test_a_run_s_start_reads_the_lines_its_record_keeps(lab: Lab):
    record = await live_record(lab, await workflow(lab))
    rows = LiveCheckRows(lab.h.db)

    with tracked():
        assert await rows.lines(record) == (line_json(OURS),)
        assert await rows.lines("dep_gone") is None, "no record: the check stops the run"

    async with lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET live_lines = NULL WHERE deploy_id = %s", (record,)
        )
    assert await rows.lines(record) is None, "none can be made here: the check stops the run"


class Vanished:
    """The record is deleted between the first read of its row and the second."""

    async def get(self, deploy_id: str) -> Deploy | None:
        return None

    async def live_lines(self, deploy: Deploy) -> tuple[Any, ...]:
        raise AssertionError("never made for a record that is gone")


async def test_a_record_gone_between_its_two_reads_stops_the_run(lab: Lab):
    record = await live_record(lab, await workflow(lab))
    async with lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET live_lines = NULL WHERE deploy_id = %s", (record,)
        )
    rows = LiveCheckRows(lab.h.db, Vanished())
    assert await rows.lines(record) is None, "never an empty list, which passes"

    kit = PracticeKit(lab.h.db)
    checked = await RunStartChecks(
        Asked(checks(lab.h.db, kit)), rows, lab.h.db.clock, sign_ins=None
    ).check(record)
    assert checked.stop == Stopping("no_answer", "The live check couldn’t finish, so nothing ran.")
    assert list(kit.store.calls) == [], "nothing was asked"


# A held record row never stalls a run's start, nor turns its stop into a pass.


@dataclass
class Read:
    """The live check, as it reads this record's one line."""

    result: Fits | DoesntFit

    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        return LiveCheck(tuple((line, self.result) for line in lines))


@pytest.mark.parametrize(
    ("read", "stop"),
    [
        (Fits(), None),
        (
            DoesntFit(NEEDS, ("components",)),
            Stopping("doesnt_fit", NEEDS, ("components",), "Jira"),
        ),
    ],
    ids=["fits", "doesnt_fit"],
)
async def test_a_held_record_row_never_stalls_the_start_or_changes_its_result(
    lab: Lab, read: Fits | DoesntFit, stop: Stopping | None
):
    record = await live_record(lab, await workflow(lab))
    rows = LiveCheckRows(lab.h.db, row_wait=timedelta(milliseconds=200))
    start = RunStartChecks(Read(read), rows, lab.h.db.clock, sign_ins=None)
    held, release = asyncio.Event(), asyncio.Event()

    async def deploy_holds_the_row() -> None:
        async with lab.h.db.transaction("builder") as uow:
            await uow.conn.execute(
                "SELECT 1 FROM builder.deploys WHERE deploy_id = %s FOR UPDATE", (record,)
            )
            held.set()
            await release.wait()

    holder = asyncio.create_task(deploy_holds_the_row())
    try:
        await held.wait()
        async with asyncio.timeout(3):
            checked = await start.check(record)
            await start.stopped(record, "run_1")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                await rows.found(record, "fits", lab.h.db.clock())
    finally:
        release.set()
        await holder

    assert checked.stop == stop, "the check's own result, whatever the row's wait"


# Many runs of one workflow start at once, as the load test starts them (#506's full CI).

BURST = 16
"""Twice the connections each context's pool holds, in the e2e stack as here (`Database`)."""


def one_record(postgres: PostgresUrls) -> str:
    """The deploy record that makes n8n's v1 of the workflow deployed, with its one Jira line,
    as Deploy to live keeps it."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
            " left_out, draft, engine, n8n_workflow_id) VALUES ('uc_burst', 'alice', %s, 1,"
            " '{}', false, 'own', %s)",
            (NOW, WORKFLOW),
        )
        conn.execute(
            "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
            " instruction, params, created_at, n8n_version_id, grade, document, digest,"
            " published_by, published_in) VALUES ('uc_burst', 1, 'agent_cards', 'n', 'i', '{}',"
            " %s, 'v1', 'can_run', %s, 'digest1', 'alice', 'portal')",
            (NOW, db_json({"settings": HERE})),
        )
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, version, n8n_workflow_id, n8n_version_id, settings, run_digest, systems,"
            " writes, asks, live_lines) VALUES ('dep_burst', 'uc_burst', 'on', 'alice', %s,"
            " 'before_adr_0061', 1, %s, 'v1', %s, 'digest1', '[]', '[]', '{}', %s)",
            (NOW, WORKFLOW, db_json(HERE), db_json(lines_json((OURS,)))),
        )
    return "dep_burst"


async def test_many_first_calls_at_once_all_finish_without_running_out_of_connections(
    t: Calls, postgres: PostgresUrls
):
    """#506's full CI: k6 starts 30 runs of one workflow at once, and their first calls came
    together. Each call checks, as it links its run, the version it runs, which reads the
    systems held now on a connection of its own (`WithTell`, as wiring builds it) while the call
    holds one of the same pool. With as many calls at once as the pool holds, every connection
    was held by a call waiting for one more: PoolTimeout after 30 seconds."""
    one_record(postgres)
    db = t.h.db
    kit = PracticeKit(db)
    setup = teams_setup(db, People(db), FlowPoster(httpx.MockTransport(Flow().handle)))
    t.workflows.recorded = BuilderWorkflowFacts(
        db, cast(Any, None), None, (), systems=WithTell(HeldNow({}), setup)
    )
    rows = LiveCheckRows(db)
    t.calls.check_writes_with(RunStartChecks(Asked(checks(db, kit)), rows, db.clock, sign_ins=None))
    executions = [str(500 + n) for n in range(BURST)]
    for execution in executions:
        t.started(execution)
        t.n8n.executions[execution] = replace(t.n8n.executions[execution], settings=HERE)

    with tracked():
        async with asyncio.timeout(10):
            answers = await asyncio.gather(*(t.call(execution) for execution in executions))

    assert answers == [Answer((RELEASE,))] * BURST
    assert len(await t.runs()) == BURST
    assert createmeta_calls(kit) == [
        "GET /rest/api/2/issue/createmeta/MOCK/issuetypes",
        "GET /rest/api/2/issue/createmeta/MOCK/issuetypes/3",
    ], "the checks shared one ask of Jira, by its lease"
