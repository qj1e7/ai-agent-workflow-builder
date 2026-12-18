"""The live check at an Approver's yes (ADR 0067, section 6): a run waiting at Ask an Approver
has already run its earlier steps, so when an Approver presses Approve the platform asks the real
systems whether the writes of the run's deploy record still fit, before the yes is taken. If the
result isn't Fits, the yes isn't taken, the page says why, and the request stays open.

Jira lines are asked of the practice Jira through the live check as the platform builds it. A
test fails when a system is asked while a database connection is held (`tests.held_connections`).
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from platform_api.app import create_app
from platform_api.orchestration import live_check_words as words
from platform_api.orchestration.approvals import Refusal, Verdict
from platform_api.orchestration.live_check_lines import WriteLine, line_json, write_lines
from platform_api.orchestration.live_check_run_start import RunStartChecks
from platform_api.orchestration.live_checks import LiveCheck
from platform_api.orchestration.runs import AwaitingApproval
from platform_api.orchestration.service import (
    Decided,
    DecisionRace,
    DecisionRefused,
    LiveCheckRefused,
)
from platform_api.orchestration.store import HeldUnder, Store
from tests.held_connections import HELD, tracked
from tests.practice import PracticeKit
from tests.support import ALICE, BOB, LOCAL_ENV, TestClient
from tests.test_live_check_daily import Asked
from tests.test_live_check_lines import JIRA, block, document, jira_create, locator
from tests.test_live_check_run_start import NEEDS, Live, Records, live_check
from tests.test_live_checks import OURS, checks, createmeta_calls
from tests.test_n8n_wait import ERIN, TWO_STEPS, Wait, w

pytestmark = pytest.mark.anyio

__all__ = ["w"]

NOT_TAKEN = f"{NEEDS.removesuffix('.')}, so your yes wasn’t taken."
NO_ANSWER = "Jira didn’t answer, so your yes wasn’t taken. Try again in a minute."
KEY_REFUSED = (
    "Jira refused the key, so your yes wasn’t taken. An Admin checks it on Settings, Systems."
)
COULDNT_FINISH = "The live check couldn’t finish, so your yes wasn’t taken. Try again in a minute."
A_MINUTE = timedelta(minutes=1)
"""Between two presses of Approve. A reading made as a check begins answers that check, so the
practice clock moves on, as a real one does."""


@pytest.fixture
def live(w: Wait) -> Live:
    """The live check a yes asks, bound as the platform binds it. The run's start isn't checked
    here, unless a test binds it too, so each test sees only what the yes asks."""
    checked = live_check(w.h.db, PracticeKit(w.h.db))
    w.orchestrator.check_writes_with(checked.checks)
    return checked


async def decisions(w: Wait) -> list[dict[str, Any]]:
    return await w.rows(
        "SELECT step_index, decided_by, verdict FROM orchestration.approval_decisions"
    )


async def still_open(w: Wait) -> None:
    """The request stays open, the run still waits, and nothing woke n8n."""
    [request] = await w.rows("SELECT ended FROM orchestration.approval_requests")
    assert request["ended"] is None, "the request stays open"
    assert isinstance((await w.run()).state, AwaitingApproval), "the run still waits"
    assert await w.wake_rows() == [], "nothing woke n8n"
    await w.tick()
    assert w.waits.posts == [], "nothing woke n8n"


async def test_adr_test_7_a_yes_on_a_run_whose_project_changed_while_it_waited_isnt_taken(
    w: Wait, live: Live
):
    """ADR 0067, test 7: an Approver presses Approve on a run whose project changed while it
    waited. The yes isn't taken, the page names the field, and the request stays open."""
    await w.ask()
    live.kit.store.require_field("MOCK", "Task", "components")

    with tracked():
        refused = await w.decide(BOB)

    assert isinstance(refused, LiveCheckRefused) and refused == LiveCheckRefused(NOT_TAKEN)
    assert "Component/s" in refused.words, "the page names the field"
    assert await decisions(w) == [], "no decision was taken"
    run = await w.run()
    kinds = await w.h.kinds(run.run_id)
    assert "approval_decided" not in kinds
    await still_open(w)
    assert live.asked.fresh == [True], "asked afresh: a Fits from the run's start doesn't answer"
    assert live.records.cleared == [], "a stop never clears the workflow's row"

    live.kit.store.reset_fields()
    w.h.advance(A_MINUTE)
    with tracked():
        assert isinstance(await w.decide(BOB), Decided), "once it fits, the yes is taken"

    assert [row["verdict"] for row in await decisions(w)] == ["approve"]
    [wake] = await w.wake_rows()
    assert wake["payload"]["decision"] == "yes", "WakePolicy holds the yes until n8n takes it"
    assert live.records.cleared == [("dep_v1", "fits")], "a Fits a system answered clears the row"


def test_the_refusal_answers_409_with_the_live_check_reason_and_its_words():
    """The page reads the refusal's own words (ADR 0067, section 6)."""

    class Refusing:
        async def decide(self, *args: object) -> LiveCheckRefused:
            return LiveCheckRefused(NOT_TAKEN)

    app = create_app(LOCAL_ENV)
    app.state.orchestrator = Refusing()
    answer = TestClient(app).post(
        "/api/v1/approvals/apr_1/decisions",
        headers={"X-Dev-User": "bob"},
        json={"step": 0, "verdict": "approve", "digest": "sha256:" + "0" * 64},
    )

    assert answer.status_code == 409
    assert answer.json() == {"refusal": "live_check", "message": NOT_TAKEN}


@pytest.mark.parametrize("status", [503, 429])
async def test_jira_busy_or_down_refuses_the_yes_and_says_to_try_again(
    w: Wait, live: Live, status: int
):
    await w.ask()
    live.kit.store.fail_next(status, times=2)

    with tracked():
        assert await w.decide(BOB) == LiveCheckRefused(NO_ANSWER)

    assert await decisions(w) == []
    await still_open(w)

    w.h.advance(A_MINUTE)
    with tracked():
        assert isinstance(await w.decide(BOB), Decided), "a minute later Jira answers"


async def test_a_refused_key_refuses_the_yes_naming_where_to_check_it(w: Wait, live: Live):
    await w.ask()
    live.kit.store.fail_next(401)

    with tracked():
        assert await w.decide(BOB) == LiveCheckRefused(KEY_REFUSED)

    assert await decisions(w) == []
    await still_open(w)


class Broken:
    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        raise RuntimeError("the check broke")


class Hangs:
    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        await asyncio.sleep(60)
        raise AssertionError("never reached")


@pytest.mark.parametrize("checks_with", [Broken(), Hangs()], ids=["broke", "out_of_time"])
async def test_a_check_that_doesn_t_finish_refuses_the_yes(w: Wait, checks_with: Any):
    records = Records({"dep_v1": [line_json(OURS)]})
    w.orchestrator.check_writes_with(
        RunStartChecks(checks_with, records, w.h.db.clock, sign_ins=None, limit_seconds=0.2)
    )
    await w.ask()

    assert await w.decide(BOB) == LiveCheckRefused(COULDNT_FINISH)

    assert await decisions(w) == []
    await still_open(w)


async def test_a_record_with_no_lines_refuses_the_yes_and_asks_nothing(w: Wait):
    kit = PracticeKit(w.h.db)
    records = Records({})
    w.orchestrator.check_writes_with(
        RunStartChecks(Asked(checks(w.h.db, kit)), records, w.h.db.clock, sign_ins=None)
    )
    await w.ask()

    assert await w.decide(BOB) == LiveCheckRefused(COULDNT_FINISH)

    assert createmeta_calls(kit) == [], "nothing was asked"
    await still_open(w)


async def test_a_wait_whose_execution_names_no_record_refuses_the_yes_and_asks_nothing(
    w: Wait, live: Live
):
    await w.ask()
    await w.rows("UPDATE orchestration.executions SET deploy_record = NULL RETURNING execution_id")

    assert await w.decide(BOB) == LiveCheckRefused(COULDNT_FINISH)

    assert live.asked.fresh == [], "nothing was asked"
    assert await decisions(w) == []
    await still_open(w)


async def test_a_decline_is_never_checked_or_blocked(w: Wait, live: Live):
    await w.ask()
    live.kit.store.require_field("MOCK", "Task", "components")

    assert isinstance(await w.decide(BOB, Verdict.DECLINE), Decided)

    assert live.asked.fresh == [], "a no asks nothing"
    assert [row["verdict"] for row in await decisions(w)] == ["decline"]


async def test_the_gate_s_own_refusal_comes_first_and_asks_nothing(w: Wait, live: Live):
    """Alice's schedule started the run, so she is its party. Her press asks no system."""
    await w.ask()
    live.kit.store.require_field("MOCK", "Task", "components")

    assert await w.decide(ALICE) == DecisionRefused(Refusal.OWN_WORK)

    assert live.asked.fresh == []
    assert createmeta_calls(live.kit) == []


async def test_a_repeated_yes_is_not_asked_again(w: Wait, live: Live):
    await w.ask()
    assert isinstance(await w.decide(BOB), Decided)
    live.kit.store.require_field("MOCK", "Task", "components")

    repeated = await w.decide(BOB)

    assert isinstance(repeated, Decided) and repeated.repeated, "the yes it already took"
    assert live.asked.fresh == [True], "asked once, for the yes it took"


async def test_each_of_the_access_review_s_two_yeses_is_checked(w: Wait, live: Live):
    w.workflows.spec = replace(w.workflows.spec, approval_policy=TWO_STEPS)
    await w.ask()

    with tracked():
        assert isinstance(await w.decide(BOB, step=0), Decided)
    live.kit.store.require_field("MOCK", "Task", "components")
    w.h.advance(A_MINUTE)
    with tracked():
        assert await w.decide(ERIN, step=1) == LiveCheckRefused(NOT_TAKEN)

    assert [row["decided_by"] for row in await decisions(w)] == ["bob"], "Bob's yes stands"
    await still_open(w)

    live.kit.store.reset_fields()
    w.h.advance(A_MINUTE)
    with tracked():
        assert isinstance(await w.decide(ERIN, step=1), Decided)
    await w.tick()
    assert w.waits.decisions == ["yes"]
    assert live.asked.fresh == [True, True, True], "each press of Approve is checked"


async def test_a_fits_reading_from_the_run_s_start_never_answers_the_yes(w: Wait, live: Live):
    """The run's start reads Fits and keeps it for 10 minutes. The yes asks afresh, so a change
    in those minutes is still seen."""
    w.calls.check_writes_with(live.checks)
    await w.ask()
    assert live.asked.fresh == [False], "the run's start was checked"
    live.kit.store.require_field("MOCK", "Task", "components")
    w.h.advance(A_MINUTE)

    with tracked():
        assert await w.decide(BOB) == LiveCheckRefused(NOT_TAKEN)

    assert live.asked.fresh == [False, True]


async def test_lines_that_say_not_checked_let_the_yes_through_and_ask_nothing(w: Wait):
    """ADR 0067, test 5, the yes half: a project set while the run runs, and a comment."""
    picked = jira_create("Pick", project=locator("={{ $json.project }}"))
    comment = block("Comment", JIRA, resource="issueComment", operation="add", issueKey="SUP-1")
    checked = live_check(
        w.h.db, PracticeKit(w.h.db), write_lines(document(picked, comment), "Task")
    )
    checked.kit.store.require_field("MOCK", "Task", "components")
    w.orchestrator.check_writes_with(checked.checks)
    await w.ask()

    assert isinstance(await w.decide(BOB), Decided)

    assert createmeta_calls(checked.kit) == []
    assert checked.records.cleared == [], "nothing was read, so the row stays as it is"


class DecidesMeanwhile:
    """The live check, while which another Approver decides the step: the yes is judged again
    under the run's lock once the check is done, never on what was read before it."""

    def __init__(self, live: Asked, meanwhile: Callable[[], Any]) -> None:
        self.live = live
        self.meanwhile = meanwhile
        self.done = False

    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        checked = await self.live.check(lines, fresh=fresh)
        if not self.done:
            self.done = True
            await self.meanwhile()
        return checked


async def test_a_step_decided_while_the_yes_was_checked_is_judged_again(w: Wait):
    kit = PracticeKit(w.h.db)
    records = Records({"dep_v1": [line_json(OURS)]})
    await w.ask()

    async def erin_declines() -> None:
        assert isinstance(await w.decide(ERIN, Verdict.DECLINE), Decided)

    racing = DecidesMeanwhile(Asked(checks(w.h.db, kit)), erin_declines)
    w.orchestrator.check_writes_with(RunStartChecks(racing, records, w.h.db.clock, sign_ins=None))

    late = await w.decide(BOB)

    assert late in (DecisionRefused(Refusal.NOT_OPEN), DecisionRace())
    assert [row["decided_by"] for row in await decisions(w)] == ["erin"]


async def test_a_record_that_changes_between_the_check_and_the_yes_refuses_it(
    w: Wait, live: Live, monkeypatch: pytest.MonkeyPatch
):
    """The record a waiting run runs under never changes. If it reads differently once the
    check is done, the yes is refused, never taken on a check of another record."""
    live.records.kept["dep_v2"] = live.records.kept["dep_v1"]
    await w.ask()
    reads = iter(["dep_v1", "dep_v2"])
    under = Store.held_under

    async def changing(self: Store, uow: Any, approval_id: Any) -> HeldUnder | None:
        held = await under(self, uow, approval_id)
        return None if held is None else replace(held, record=next(reads))

    monkeypatch.setattr(Store, "held_under", changing)

    assert await w.decide(BOB) == LiveCheckRefused(COULDNT_FINISH)

    assert live.asked.fresh == [True], "one press asks once"
    assert await decisions(w) == []
    await still_open(w)


def test_the_yes_words_are_the_adr_s():
    assert words.yes_not_taken("doesnt_fit", NEEDS, "Jira") == NOT_TAKEN
    assert words.yes_not_taken("no_answer", "Jira didn’t answer, so nothing ran.", "Jira") == (
        NO_ANSWER
    )
    assert words.yes_not_taken("key_refused", "", "Jira") == KEY_REFUSED
    assert words.yes_not_taken("key_refused", words.address_refused("Jira"), "Jira") == (
        "The platform can’t use Jira’s address, so your yes wasn’t taken. An Admin presses Check "
        "now on Settings, Systems to see how to fix it."
    )
    assert words.yes_not_taken("key_refused", words.CONFLUENCE_KEY_REFUSED, "Confluence") == (
        "Confluence refused the key, so your yes wasn’t taken. Ask whoever set up the platform "
        "to check it."
    )
    assert words.yes_not_taken("no_answer", "", None) == COULDNT_FINISH
    assert words.yes_not_taken(
        "doesnt_fit", "Confluence page 42 can’t be found now.", "Confluence"
    ) == ("Confluence page 42 can’t be found now, so your yes wasn’t taken.")


async def test_the_check_is_never_asked_while_a_connection_is_held(w: Wait, live: Live):
    """Every test above asks inside tracked(), and Asked fails it when a connection is held.
    This one proves the tracker sees one."""
    with tracked():
        async with w.h.db.transaction("orchestration"):
            assert HELD.get() == 1


def test_the_platform_always_wires_the_check_into_the_yes():
    """An unwired check lets a yes through unchecked, so the platform's one composition root must
    bind it to the orchestrator unconditionally (#507 safety review, finding 2)."""
    import ast
    from pathlib import Path

    import platform_api.wiring as wiring

    tree = ast.parse(Path(wiring.__file__).read_text(encoding="utf-8"))
    build = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "build"
    )
    bound = [
        statement
        for statement in build.body
        if isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Call)
        and ast.unparse(statement.value.func) == "orchestrator.check_writes_with"
    ]
    assert bound, "build() must call orchestrator.check_writes_with at its top level"
