"""An Ask an Approver step that asks only when a run holds more than a set number of records (ADR
0070, section 5). Our API counts them and adds up every such step in the run. At or under the
number nobody is asked, the run goes on, and the write gateway takes our own count in place of an
approved request."""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any, cast

import psycopg
import pytest

from platform_api.monitoring import NotAskedData
from platform_api.monitoring.events import RunFailedData
from platform_api.monitoring.troubleshooter import explain_failure
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import (
    ANOTHER_EXECUTION,
    DENIED,
    EVERY_TIME,
    NO_YES,
    TEST_RUN_STOPS,
    Above,
    AskCall,
    AskStep,
    Deployed,
    GuardedStep,
    IdField,
    NotAsked,
    NothingToChange,
    RecordCall,
    Refused,
    Waiting,
    WriteAnswer,
    denied_words,
)
from platform_api.orchestration.runs import (
    DEADLINES,
    Acting,
    AwaitingApproval,
    ByApproval,
    ByCount,
    Counted,
    Failed,
    Outcome,
    Pending,
    Skipped,
    Succeeded,
    Working,
)
from platform_api.orchestration.service import Retried
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.write_actions import DenyReason
from platform_api.shared import (
    JIRA_SITE_CHANGED,
    JIRA_SITE_CHANGED_UNASKED,
    ApprovalId,
    CountId,
    RunId,
)
from tests.support import ALICE, BOB, NOW, SPEC
from tests.test_ask_an_approver import ASK, REMOVE, TELL
from tests.test_n8n_calls import SAFE_BY_ALICE, WORKFLOW
from tests.test_n8n_wait import PROPOSE, resume_url
from tests.test_n8n_write import Writes, w

pytestmark = pytest.mark.anyio

__all__ = ["w"]

SECOND = "Ask again"
KEY: tuple[IdField, ...] = (("key",),)


def tickets(count: int) -> tuple[dict[str, Any], ...]:
    return tuple({"key": f"MOCK-{n}"} for n in range(1, count + 1))


def asks_above(
    w: Writes,
    number: int | None,
    *,
    guards: tuple[GuardedStep, ...] = (REMOVE,),
    ids: tuple[IdField, ...] = (),
    second: int | None = None,
) -> None:
    """Alice deployed the version, and its record says each step's number, or that it asks every
    time."""

    def step(above: int | None) -> AskStep:
        return AskStep(1, guards, when=EVERY_TIME if above is None else Above(above, ids))

    asks = {ASK: step(number), SECOND: step(second)}
    deployed = Deployed("dep_v1", ALICE.user_id, {}, asks=asks)
    w.workflows.versions["v1"] = replace(SAFE_BY_ALICE, deployed=deployed)


async def reach(
    w: Writes,
    items: tuple[dict[str, Any], ...],
    *,
    execution: str = "101",
    step: str = ASK,
    changes: int = 0,
) -> object:
    if execution not in w.n8n.executions:
        w.started(execution)
    await w.call(execution, RecordCall(), "Record the run")
    for n in range(1, changes + 1):
        await w.call(execution, replace(PROPOSE, title=f"T{n}", subject=f"s{n}"), f"Propose {n}")
    return await w.call(execution, AskCall(resume_url(execution), items), step)


async def said(w: Writes, run_id: RunId) -> list[tuple[str, NotAskedData]]:
    events = await w.h.log.read_after(run_id, 0)
    return [(e.summary, e.data) for e in events if isinstance(e.data, NotAskedData)]


async def requests(w: Writes) -> int:
    return len(await w.rows("SELECT 1 FROM orchestration.approval_requests"))


async def test_at_its_number_nobody_is_asked_and_the_run_s_log_says_so(w: Writes):
    asks_above(w, 20)
    assert await reach(w, tickets(20)) == NotAsked()
    run = await w.run()
    assert isinstance(run.state, Working) and isinstance(run.state.passed, ByCount)
    assert await said(w, run.run_id) == [
        (
            "Nobody was asked. 20 records, and it asks above 20.",
            NotAskedData(step=ASK, records=20, number=20),
        )
    ]
    assert await requests(w) == 0
    assert await w.rows("SELECT 1 FROM orchestration.outbox WHERE kind = 'announce_approval'") == []


async def test_one_above_its_number_it_asks_and_the_request_keeps_the_count(w: Writes):
    asks_above(w, 20)
    assert isinstance(await reach(w, tickets(21)), Waiting)
    run = await w.run()
    assert isinstance(run.state, AwaitingApproval) and await said(w, run.run_id) == []
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None and detail.asked.counted is not None
    assert (detail.asked.counted.records, detail.asked.counted.above) == (21, 20)
    assert detail.asked.counted.why == "21 records. This step asks above 20."


async def test_a_step_with_no_number_asks_every_time_and_says_no_count(w: Writes):
    """As for an expression in the setting and for a record that doesn't say: each reads as asking
    every time (test_ask_number)."""
    asks_above(w, None)
    assert isinstance(await reach(w, tickets(1)), Waiting)
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None and detail.asked.counted is None


@pytest.mark.parametrize(
    ("guards", "changes", "records"),
    [
        pytest.param((TELL,), 2, 2, id="changes only, with none of n8n's own after the step"),
        pytest.param((REMOVE,), 2, 5, id="changes and items, with one of n8n's own after it"),
        pytest.param((TELL,), 0, 3, id="items only, with nothing proposed"),
    ],
)
async def test_the_count_is_the_changes_to_make_and_the_items_a_change_could_use(
    w: Writes, guards: tuple[GuardedStep, ...], changes: int, records: int
):
    asks_above(w, 20, guards=guards)
    assert await reach(w, tickets(3), changes=changes) == NotAsked()
    [(_, data)] = await said(w, (await w.run()).run_id)
    assert data.records == records


async def test_an_item_with_a_list_in_it_counts_as_one(w: Writes):
    asks_above(w, 1)
    assert await reach(w, ({"key": "MOCK-1", "content": [{"text": "a"}, {"text": "b"}]},)) == (
        NotAsked()
    )
    [(words, _)] = await said(w, (await w.run()).run_id)
    assert words == "Nobody was asked. 1 record, and it asks above 1."


async def test_safety_two_steps_in_one_run_add_up(w: Writes):
    asks_above(w, 20, second=20)
    assert await reach(w, tickets(12)) == NotAsked()
    assert isinstance(await reach(w, tickets(9), step=SECOND), Waiting)
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None and detail.asked.counted is not None
    assert detail.asked.counted.why == (
        "21 records, counting the Ask an Approver steps before this one. This step asks above 20."
    )


async def test_safety_a_step_that_asked_counts_for_the_next_one_too(w: Writes):
    asks_above(w, None, second=20)
    assert isinstance(await reach(w, tickets(12)), Waiting)
    await w.decide(BOB)
    await w.tick()
    assert isinstance(await reach(w, tickets(9), step=SECOND), Waiting)


async def test_the_same_call_again_gets_the_same_answer_and_counts_once(w: Writes):
    asks_above(w, 20, second=20)
    assert [await reach(w, tickets(12)) for _ in range(3)] == [NotAsked()] * 3
    assert await reach(w, tickets(8), step=SECOND) == NotAsked()
    assert [data.records for _, data in await said(w, (await w.run()).run_id)] == [12, 20]


async def stops_after_the_step(w: Writes) -> RunId:
    """A run stopped after the step, as at one of n8n's own blocks that failed."""
    run_id = (await w.run()).run_id
    await w.tick(DEADLINES[Working])
    await w.tick(DEADLINES[Working])
    assert isinstance((await w.run()).state, Failed)
    return run_id


async def starts_again(w: Writes, execution: str) -> None:
    """Try again starts the run from its trigger, as a new n8n execution."""
    run_id = await stops_after_the_step(w)
    assert await w.orchestrator.retry(run_id, ALICE) == Retried("pending")
    async with w.h.db.transaction("orchestration") as uow:
        start = await CallBook().issue_start(uow, run_id, "retry", WORKFLOW)
    w.started(execution, "webhook", start.nonce)


async def retried_by_n8n(w: Writes, execution: str) -> None:
    await stops_after_the_step(w)
    w.retried(execution, of="101")


AGAIN = [
    pytest.param(starts_again, id="from its trigger"),
    pytest.param(retried_by_n8n, id="n8n's retry"),
]


@pytest.mark.parametrize("again", AGAIN)
async def test_safety_a_run_tried_again_counts_its_records_again(
    w: Writes, again: Callable[[Writes, str], Awaitable[None]]
):
    """A step that makes a record would make it again: with 20 Slack posts after the step, the
    same 20 items make 40."""
    asks_above(w, 20)
    assert await reach(w, tickets(20)) == NotAsked()
    await again(w, "102")
    assert isinstance(await reach(w, tickets(20), execution="102"), Waiting)
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None and detail.asked.counted is not None
    assert detail.asked.counted.why == (
        "40 records, counting the tries before this one. This step asks above 20."
    )


@pytest.mark.parametrize("again", AGAIN)
async def test_the_tries_of_a_run_that_stay_at_its_number_ask_nobody(
    w: Writes, again: Callable[[Writes, str], Awaitable[None]]
):
    asks_above(w, 20)
    assert await reach(w, tickets(8)) == NotAsked()
    await again(w, "102")
    assert [await reach(w, tickets(8), execution="102") for _ in range(2)] == [NotAsked()] * 2
    assert [words for words, _ in await said(w, (await w.run()).run_id)] == [
        "Nobody was asked. 8 records, and it asks above 20.",
        "Nobody was asked. 16 records, counting the tries before this one, and it asks above 20.",
    ]


async def test_safety_the_changes_a_run_proposed_count_again_too(w: Writes):
    asks_above(w, 20, second=20)
    assert await reach(w, tickets(8)) == NotAsked()
    await w.call("101", PROPOSE, "Propose")
    await starts_again(w, "102")
    assert await reach(w, tickets(8), execution="102") == NotAsked()
    [_, (_, data)] = await said(w, (await w.run()).run_id)
    assert data.records == 8 + (8 + 1)


async def test_the_count_says_the_steps_and_the_tries_it_holds(w: Writes):
    asks_above(w, 20, second=20)
    assert await reach(w, tickets(6)) == NotAsked()
    await starts_again(w, "102")
    assert await reach(w, tickets(6), execution="102") == NotAsked()
    assert isinstance(await reach(w, tickets(9), execution="102", step=SECOND), Waiting)
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None and detail.asked.counted is not None
    assert detail.asked.counted == Counted(21, 20, tries_before=6, steps_before=6)
    assert detail.asked.counted.why == (
        "21 records, counting the tries and the Ask an Approver steps before this one. "
        "This step asks above 20."
    )


async def test_with_a_proposal_the_run_makes_exactly_it_under_the_deploy(w: Writes):
    asks_above(w, 20)
    assert await reach(w, tickets(2), changes=1) == NotAsked()
    run = await w.run()
    assert isinstance(run.state, Acting) and isinstance(run.state.proof, ByCount)
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    run = await w.run()
    assert isinstance(run.state, Succeeded) and run.state.outcome is Outcome.WRITTEN
    [written] = run.state.written
    assert (written.approved_by, written.deployed_by) == ((), ALICE.user_id)
    assert await w.h.kinds(run.run_id) == [
        "run_created",
        "execution_linked",
        "write_action_proposed",
        "not_asked",
        "write_action_done",
        "run_succeeded",
    ]


async def stop(w: Writes) -> tuple[str, RunFailedData]:
    [(summary, data)] = [
        (e.summary, e.data)
        for e in await w.h.log.read_after((await w.run()).run_id, 0)
        if isinstance(e.data, RunFailedData)
    ]
    return summary, data


async def test_a_write_that_fails_after_the_count_never_hears_of_an_approval(w: Writes):
    """The troubleshooter's words follow the proof the run stopped with."""
    asks_above(w, 20)
    await reach(w, tickets(2), changes=1)
    w.flaky.down = {"T1"}
    await w.write()

    _, data = await stop(w)

    assert (data.reason, data.retryable, data.nobody_asked) == ("WriteFailed", True, True)
    assert explain_failure(data).suggestion == (
        "Retry the run. It carries on after the Ask an Approver step, so nobody is asked."
    )


async def test_a_write_that_fails_after_an_approver_s_yes_reads_as_before(w: Writes):
    await w.acting()
    w.flaky.down = {PROPOSE.title}
    await w.write()

    _, data = await stop(w)

    assert (data.reason, data.nobody_asked) == ("WriteFailed", False)
    assert "after the approval, so nobody has to approve again" in explain_failure(data).suggestion


def test_a_jira_that_moved_names_an_approver_only_for_a_run_one_approved():
    moved, approved = DenyReason.TARGET_CHANGED, ByApproval(ApprovalId("apr_1"))
    assert denied_words(moved, approved) == DENIED[moved] == JIRA_SITE_CHANGED
    assert denied_words(moved, ByCount(CountId("cnt_1"))) == JIRA_SITE_CHANGED_UNASKED
    assert "pprove" not in JIRA_SITE_CHANGED_UNASKED


async def test_a_write_after_the_step_with_nothing_to_make_makes_nothing(w: Writes):
    asks_above(w, 20)
    await reach(w, tickets(2))
    assert await w.write() == WriteAnswer(0, 0, ())
    assert isinstance((await w.run()).state, Working)
    assert await w.tickets() == []


async def test_safety_a_change_proposed_after_the_step_is_never_made(w: Writes):
    asks_above(w, 20)
    await reach(w, tickets(2))
    await w.call("101", PROPOSE, "Propose later")
    assert await w.write() == NO_YES
    assert isinstance((await w.run()).state, Failed)
    assert await w.tickets() == []


async def test_safety_once_the_step_let_changes_go_on_no_other_change_joins_them(w: Writes):
    asks_above(w, 20)
    await reach(w, tickets(2), changes=1)
    later = await w.call("101", replace(PROPOSE, title="Later", subject="later"), "Propose later")
    assert isinstance(later, Refused)
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)
    assert len(await w.tickets()) == 1


async def test_safety_a_count_that_no_longer_matches_the_changes_never_writes(w: Writes):
    """Our record is checked at the write, not only at the step."""
    asks_above(w, 20)
    await reach(w, tickets(2), changes=1)
    await change_rows(w, "UPDATE orchestration.step_counts SET digest = 'sha256:other'")
    words = DENIED[DenyReason.NOT_WHAT_WAS_COUNTED]
    assert await w.write() == Refused(403, words)
    assert isinstance((await w.run()).state, Failed) and await w.tickets() == []


async def test_safety_our_records_hold_no_run_let_go_on_above_its_number(w: Writes):
    asks_above(w, 20)
    await reach(w, tickets(2), changes=1)
    with pytest.raises(psycopg.errors.CheckViolation):
        await change_rows(w, "UPDATE orchestration.step_counts SET records = 21")
    with pytest.raises(psycopg.errors.CheckViolation):
        await change_rows(w, "UPDATE orchestration.step_counts SET above = NULL")


async def change_rows(w: Writes, statement: Any) -> None:
    async with w.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(statement)


async def test_safety_only_the_execution_the_step_let_go_on_writes(w: Writes):
    asks_above(w, 20)
    await reach(w, tickets(2), changes=1)
    run = await w.run()
    assert isinstance(run.state, Acting)
    async with w.h.db.transaction("orchestration") as uow:
        elsewhere = replace(run.state, claimant=None)
        await Store().save_run(uow, run, elsewhere)
    assert await w.write() == ANOTHER_EXECUTION
    assert await w.tickets() == []


async def test_a_test_run_stops_at_the_step_at_or_under_its_number_too(w: Writes):
    asks_above(w, 20)
    run_id = RunId("run_test")
    spec = replace(SPEC, stops_at_gate=True)
    record = RunRecord(
        run_id, spec, BOB.user_id, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
    )
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    assert await reach(w, tickets(1)) == TEST_RUN_STOPS
    assert await said(w, run_id) == []


async def test_another_run_that_waits_still_wins_over_the_number(w: Writes):
    asks_above(w, 20)
    assert isinstance(await reach(w, tickets(21)), Waiting)
    assert await reach(w, tickets(1), execution="102") == NothingToChange()
    assert isinstance((await w.run_of("102")).state, Skipped)


BAD_IDS = {
    "a step up": "../boards/abc123",
    "a slash": "MOCK/12",
    "two dots": "MOCK..12",
    "dots as escapes": "%2e%2e",
    "a query": "MOCK-12?expand=all",
    "a fragment": "MOCK-12#top",
    "a space": "MOCK 12",
    "a newline after it": "MOCK-12\n",
    "a list": ["MOCK-12"],
    "a fraction": 1.5,
    "true": True,
    "nothing": None,
    "empty": "",
}


@pytest.mark.parametrize("value", BAD_IDS.values(), ids=BAD_IDS.keys())
async def test_safety_an_id_our_api_can_t_check_asks_at_or_under_the_number_too(
    w: Writes, value: Any
):
    asks_above(w, 20, ids=KEY)
    assert isinstance(await reach(w, ({"key": "MOCK-1"}, {"key": value})), Waiting)
    assert isinstance((await w.run()).state, AwaitingApproval), "it asks, and never stops the run"
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None and detail.asked.counted is not None
    assert detail.asked.counted.why == (
        "2 records. This step asks above 20. It asked because “key” in item 2 isn’t a plain id, "
        "so the next steps could change something else."
    )


async def test_safety_a_missing_id_and_one_deep_in_the_item_are_checked_too(w: Writes):
    nested: tuple[IdField, ...] = (("fields", "parent", "key"),)
    asks_above(w, 20, ids=nested, second=20)
    plain = {"fields": {"parent": {"key": "MOCK-12"}}}
    assert await reach(w, (plain,)) == NotAsked()
    without = cast(dict[str, Any], {"fields": {"parent": "MOCK-12"}})
    assert isinstance(await reach(w, (without,), step=SECOND), Waiting)


@pytest.mark.parametrize("value", ["MOCK-12", 10042, 10042.0, "a_b.c-9"])
async def test_a_plain_id_at_the_number_asks_nobody(w: Writes, value: object):
    asks_above(w, 1, ids=KEY)
    assert await reach(w, ({"key": value},)) == NotAsked()
