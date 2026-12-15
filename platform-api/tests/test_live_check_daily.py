"""The daily live check (ADR 0067, section 4): once a day each live workflow's writes are asked
again of the real systems. A Doesn't fit confirmed by a fresh second reading a few minutes later
raises one Needs you row for the workflow, which says who can fix it (section 8, as ADR 0066's
13 Dec amendment changed it). Key refused and No answer raise nothing, and any Fits clears it.

Jira lines are asked of the practice Jira, Confluence lines of answers shaped as Atlassian's REST
docs show them, through the live check as the platform wires it. A test fails when a system is
asked while a database connection is held."""

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import psycopg
import pytest

from platform_api.app import create_app
from platform_api.builder.live_check_rows import LiveCheckRows
from platform_api.db import Database, json
from platform_api.migrations import downgrade, upgrade
from platform_api.orchestration import live_check_daily
from platform_api.orchestration.confluence_rest import ConfluenceRest
from platform_api.orchestration.dispatch import PRACTICE, Identity
from platform_api.orchestration.jira import CreateMeta, MetaField, MetaIssueType
from platform_api.orchestration.live_check_daily import (
    CONFIRM_AFTER,
    EACH_DAY,
    DailyLiveChecks,
    LiveCheckState,
    Problem,
    after_reading,
    found_by,
    live_check_json,
    live_check_state,
)
from platform_api.orchestration.live_check_lines import (
    ConfluencePage,
    JiraNewTicket,
    NotCheckedLine,
    WriteLine,
    line_json,
)
from platform_api.orchestration.live_check_words import FIELD_NAME_LIMIT
from platform_api.orchestration.live_checks import (
    DoesntFit,
    Fits,
    JiraAccount,
    KeyRefused,
    LiveCheck,
    LiveChecks,
    NoAnswer,
    NotChecked,
)
from platform_api.shared import RunId
from tests.conftest import PostgresUrls
from tests.declared import ALICE
from tests.held_connections import HELD, tracked
from tests.oidc_support import OIDC_ENV
from tests.practice import PracticeKit, no_wait
from tests.support import LOCAL_ENV, TestClient
from tests.test_home import Lab, lab, stopped_run, workflow
from tests.test_live_check_store import SCALED, BusyJira
from tests.test_live_checks import (
    FAST,
    NOT_FOUND,
    OURS,
    checks,
    confluence,
    createmeta_calls,
)

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

FIELD = "Component/s"
NEEDS = f"Jira project MOCK now needs {FIELD} on new tickets."
AT = datetime.fromisoformat("2026-12-14T01:00:00+00:00")
N8N_JIRA = JiraNewTicket(
    ("Create ticket",), "system_key", "10000", "10001", "id", frozenset({"summary"})
)
PAGE = ConfluencePage(("Update page",), "123")


def problem(words: str = NEEDS, fix_by: Any = "jira_admin") -> Problem:
    return Problem(words, ("Component/s",), fix_by)


# The row's state, read by read.


def test_a_first_doesnt_fit_raises_no_row_and_asks_again_a_few_minutes_later():
    state = after_reading(None, problem(), AT)

    assert state.row is None, "one reading never raises the row"
    assert state.confirming
    assert state.due_at == AT + CONFIRM_AFTER


def test_a_second_reading_a_few_minutes_later_that_agrees_raises_the_row():
    first = after_reading(None, problem("Jira project MOCK now needs Due Date on new tickets."), AT)
    later = AT + CONFIRM_AFTER

    second = after_reading(first, problem(), later)

    row = second.row
    assert row is not None
    assert (row.problem.words, row.first_seen_at, row.confirmed_at) == (NEEDS, AT, later)
    assert second.due_at == later + EACH_DAY, "then once a day again"
    assert not second.confirming


def test_a_second_reading_sooner_than_a_few_minutes_doesnt_confirm():
    first = after_reading(None, problem(), AT)

    soon = after_reading(first, problem(), AT + timedelta(minutes=1))

    assert soon.row is None
    assert soon.due_at == AT + CONFIRM_AFTER


def test_a_reading_that_fits_clears_the_row_and_the_run_it_stopped():
    raised = after_reading(after_reading(None, problem(), AT), problem(), AT + CONFIRM_AFTER)
    stopped = replace(raised, stopped_run="run_1")
    assert stopped.row is not None

    cleared = after_reading(stopped, "fits", AT + EACH_DAY)

    assert cleared == LiveCheckState(due_at=AT + 2 * EACH_DAY, checked_at=AT + EACH_DAY)
    assert cleared.row is None


def test_no_answer_or_a_refused_key_sets_nothing():
    """ADR 0067, section 4: connection checks already show a broken key or an outage."""
    assert after_reading(None, "no_answer", AT) == LiveCheckState(due_at=AT + EACH_DAY)
    first = after_reading(None, problem(), AT)
    waiting = after_reading(first, "no_answer", AT + CONFIRM_AFTER)
    assert (waiting.row, waiting.problem, waiting.first_seen_at) == (None, problem(), AT)
    assert waiting.due_at == AT + 2 * CONFIRM_AFTER, "the second reading is tried again"
    raised = after_reading(first, problem(), AT + CONFIRM_AFTER)
    kept = after_reading(raised, "no_answer", AT + EACH_DAY)
    assert kept.row == raised.row, "nor clears a row"


def test_a_raised_row_takes_the_newest_reading_s_words():
    raised = after_reading(after_reading(None, problem(), AT), problem(), AT + CONFIRM_AFTER)
    other = problem("Jira project MOCK has no issue type Task now.", "platform_team")

    again = after_reading(raised, other, AT + EACH_DAY)

    assert again.row is not None
    assert (again.row.problem, again.row.confirmed_at) == (other, AT + CONFIRM_AFTER)


def test_the_state_a_record_keeps_reads_back_as_it_was():
    raised = after_reading(after_reading(None, problem(), AT), problem(), AT + CONFIRM_AFTER)
    stopped = replace(raised, stopped_run="run_1")

    assert live_check_state(live_check_json(stopped)) == stopped
    assert live_check_state(None) is None
    unreadable = {"due_at": "soon"}
    assert live_check_state(unreadable) is None, "a state this release can't read is due at once"
    assert live_check_state({"problem": {"words": "x", "fields": [], "fix_by": "anyone"}}) is None


# What a reading found, and who can fix it.


def check(*readings: tuple[WriteLine, Any]) -> LiveCheck:
    return LiveCheck(tuple(readings))


def test_our_block_is_fixed_by_a_jira_admin_and_its_missing_issue_type_by_the_platform_team():
    needs = DoesntFit(NEEDS, ("Component/s",))
    assert found_by(check((OURS, needs))) == Problem(NEEDS, ("Component/s",), "jira_admin")
    gone = DoesntFit("Jira project MOCK has no issue type Task now.", issue_type_missing=True)
    assert found_by(check((OURS, gone))) == Problem(gone.words, (), "platform_team")


def test_n8n_s_own_blocks_are_fixed_in_the_workflow_s_copy_in_n8n():
    needs = DoesntFit(NEEDS, ("Component/s",))
    assert found_by(check((N8N_JIRA, needs))) == Problem(NEEDS, ("Component/s",), "n8n_copy")
    gone = DoesntFit("Confluence page 123 can’t be found now.")
    assert found_by(check((PAGE, gone))) == Problem(gone.words, (), "n8n_copy")


def test_the_row_says_what_a_run_the_check_stops_would_say():
    """The stop's order: what someone must change before a key or an outage."""
    late = NoAnswer("Jira didn’t answer, so nothing ran.")
    needs = DoesntFit(NEEDS, ("Component/s",))
    assert found_by(check((N8N_JIRA, late), (OURS, needs))) == problem()
    refused = KeyRefused("Jira refused the key. An Admin checks it on Settings, Systems.")
    assert found_by(check((OURS, refused))) == "no_answer"
    assert found_by(check((OURS, late))) == "no_answer"
    unchecked = NotCheckedLine(("Comment",), "Jira", "Not checked.")
    assert found_by(check((OURS, Fits()), (unchecked, NotChecked("Not checked.")))) == "fits"
    assert found_by(check()) == "fits", "a workflow that writes nothing fits"


# The loop, on the platform's database, asking the practice Jira.


class Asked:
    """The live check, failing the test when a system is asked while a connection is held."""

    def __init__(self, live: LiveChecks) -> None:
        self.live = live
        self.fresh: list[bool] = []

    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        assert HELD.get() == 0, "the live check was asked while a database connection was held"
        self.fresh.append(fresh)
        return await self.live.check(lines, fresh=fresh)


def daily(
    db: Database, kit: PracticeKit, rest: ConfluenceRest | None = None
) -> tuple[DailyLiveChecks, Asked]:
    asked = Asked(checks(db, kit, confluence=rest))
    return DailyLiveChecks(asked, LiveCheckRows(db), db.clock), asked


async def live_record(lab: Lab, use_case_id: str, lines: Sequence[WriteLine] = (OURS,)) -> str:
    """The record in use of a live workflow, keeping its write lines as a press keeps them."""
    deploy_id = f"dep_{uuid.uuid4().hex}"
    async with lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approval_off_by, approval_off_at, version, n8n_version_id, live_lines)"
            " SELECT %s, use_case_id, 'on', 'alice', %s, 'off', 'bob', %s, current_version,"
            " 'v-live', %s FROM builder.use_cases WHERE use_case_id = %s",
            (
                deploy_id,
                uow.now,
                uow.now,
                json([line_json(line) for line in lines]),
                use_case_id,
            ),
        )
    return deploy_id


async def live_check_of(lab: Lab, use_case_id: str, user: str = "alice") -> Any:
    view = await lab.call(user, "GET", f"/api/v1/use-cases/{use_case_id}")
    assert view.status_code == 200, view.text
    return view.json().get("live_check")


async def later(lab: Lab, loop: DailyLiveChecks, wait: timedelta = timedelta()) -> int:
    """The platform's clock moves on by `wait`, and the loop's next round reads what is due."""
    lab.h.advance(wait)
    return await loop.check_due()


async def test_adr_test_1_two_daily_readings_minutes_apart_raise_one_row_naming_the_field(
    lab: Lab,
):
    """ADR 0067, test 1, the daily half."""
    db = lab.h.db
    kit = PracticeKit(db)
    kit.store.require_field("MOCK", "Task", "components")
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)
    loop, asked = daily(db, kit)

    with tracked():
        assert await later(lab, loop) == 1
    assert await live_check_of(lab, use_case_id) is None, "one reading raises nothing"
    assert (await lab.home("alice"))["live_checks"] == []
    assert await later(lab, loop, timedelta(minutes=4)) == 0, "not due yet"
    first = len(createmeta_calls(kit))

    with tracked():
        assert await later(lab, loop, timedelta(minutes=1)) == 1

    assert asked.fresh == [False, True]
    assert len(createmeta_calls(kit)) > first, "the second reading asks Jira again"
    row = await live_check_of(lab, use_case_id)
    assert (row["words"], row["fields"], row["fix_by"]) == (NEEDS, ["Component/s"], "jira_admin")
    (item,) = (await lab.home("alice"))["live_checks"]
    assert (item["use_case_id"], item["run_stopped"]) == (use_case_id, False)
    assert item["live_check"] == row
    assert await later(lab, loop, timedelta(hours=23)) == 0, "once a day"
    assert await later(lab, loop, timedelta(hours=1)) == 1


async def test_adr_test_3_jira_busy_or_down_raises_no_row(lab: Lab):
    """ADR 0067, test 3, the daily half: 503, and then 429, raise nothing."""
    db = lab.h.db
    kit = PracticeKit(db)
    kit.store.require_field("MOCK", "Task", "components")
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)
    loop, _ = daily(db, kit)

    kit.store.fail_next(503, times=2)
    assert await later(lab, loop) == 1
    kit.store.fail_next(429, times=2)
    assert await later(lab, loop, EACH_DAY) == 1

    assert await live_check_of(lab, use_case_id) is None
    assert (await lab.home("alice"))["live_checks"] == []
    assert await later(lab, loop, CONFIRM_AFTER) == 0, "nothing waits for a second reading"


async def test_no_answer_while_a_second_reading_waits_neither_raises_nor_forgets(lab: Lab):
    db = lab.h.db
    kit = PracticeKit(db)
    kit.store.require_field("MOCK", "Task", "components")
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)
    loop, _ = daily(db, kit)
    assert await later(lab, loop) == 1

    kit.store.fail_next(503, times=2)
    assert await later(lab, loop, CONFIRM_AFTER) == 1
    assert await live_check_of(lab, use_case_id) is None

    assert await later(lab, loop, CONFIRM_AFTER) == 1
    assert (await live_check_of(lab, use_case_id))["words"] == NEEDS


async def test_adr_test_9_a_deleted_confluence_page_raises_a_row_naming_the_page(lab: Lab):
    """ADR 0067, test 9: the next daily reading of a page n8n's block updates doesn't fit, and
    the row names the page."""
    db = lab.h.db
    kit = PracticeKit(db)
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id, (PAGE,))
    rest, asked = confluence(True, {"/api/v2/pages/123": (404, NOT_FOUND[True])})
    loop, _ = daily(db, kit, rest)

    assert await later(lab, loop) == 1
    assert await later(lab, loop, CONFIRM_AFTER) == 1

    row = await live_check_of(lab, use_case_id)
    assert (row["words"], row["fields"], row["fix_by"]) == (
        "Confluence page 123 can’t be found now.",
        [],
        "n8n_copy",
    )
    assert len(asked) == 2, "one ask each reading"
    assert all(call.startswith("GET ") for call in asked)


async def test_any_reading_that_fits_clears_the_row(lab: Lab):
    db = lab.h.db
    kit = PracticeKit(db)
    kit.store.require_field("MOCK", "Task", "components")
    use_case_id = await workflow(lab)
    record = await live_record(lab, use_case_id)
    loop, _ = daily(db, kit)
    await later(lab, loop)
    await later(lab, loop, CONFIRM_AFTER)
    assert await live_check_of(lab, use_case_id) is not None

    kit.store.require_field("MOCK", "Task", "components", default=True)
    assert await later(lab, loop, EACH_DAY) == 1
    assert await live_check_of(lab, use_case_id) is None, "the daily reading"

    kit.store.require_field("MOCK", "Task", "components")
    await later(lab, loop, EACH_DAY)
    await later(lab, loop, CONFIRM_AFTER)
    assert await live_check_of(lab, use_case_id) is not None
    await LiveCheckRows(db).found(record, "fits", db.clock())
    assert await live_check_of(lab, use_case_id) is None, "a run's start, through the same port"


async def test_the_field_names_come_from_jira_s_answer(lab: Lab):
    db = lab.h.db
    kit = PracticeKit(db)
    kit.store.require_field("MOCK", "Task", "duedate")
    kit.store.off_screen("MOCK", "Task", "labels")
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)
    loop, _ = daily(db, kit)
    await later(lab, loop)
    await later(lab, loop, CONFIRM_AFTER)

    row = await live_check_of(lab, use_case_id)
    assert row["fields"] == ["Due Date"], "Labels is the write's own word, not Jira's"
    assert "no longer takes Labels" in row["words"]


class LongNames:
    """A Jira whose create screen names a required field at length, over two lines."""

    async def create_metadata(
        self, project: str, issue_type: str, *, by: Any = "name", timeout: float = 3.0
    ) -> CreateMeta:
        task = MetaIssueType("3", "Task")
        name = "Team\n" + "x" * 100
        return CreateMeta((task,), task, (MetaField("customfield_1", name, True, False),))


async def test_a_field_name_from_jira_is_one_line_of_at_most_60_characters(db: Database):
    async def no_key() -> JiraAccount | None:
        return None

    writer = JiraAccount(Identity("jira:long"), LongNames())
    live = LiveChecks(db, writer, no_key, None, limits=FAST, sleep=no_wait)

    found = found_by(await live.check([OURS]))

    assert isinstance(found, Problem)
    (name,) = found.fields
    assert len(name) == FIELD_NAME_LIMIT
    assert name.startswith("Team x") and "\n" not in name
    assert name in found.words


async def test_two_replicas_check_each_live_workflow_once_a_day(lab: Lab):
    db = lab.h.db
    kit = PracticeKit(db, projects=["SUP"])
    first, second = await workflow(lab), await workflow(lab, name="Watch FastAPI")
    other = JiraNewTicket(OURS.blocks, "writer", "SUP", "Task", "name", OURS.sends)
    await live_record(lab, first)
    await live_record(lab, second, (other,))
    (one, asked_one), (two, asked_two) = daily(db, kit), daily(db, kit)

    checked = await asyncio.gather(one.check_due(), two.check_due())

    assert sorted(checked) in ([0, 2], [1, 1])
    assert len(asked_one.fresh) + len(asked_two.fresh) == 2, "each record once"
    assert await later(lab, one, timedelta(hours=23)) == 0
    assert await two.check_due() == 0


async def test_a_round_reads_every_record_due_a_few_at_a_time(lab: Lab):
    db = lab.h.db
    kit = PracticeKit(db)
    many = live_check_daily.AT_ONCE + 2
    for n in range(many):
        await live_record(lab, await workflow(lab, name=f"Watch {n}"))
    loop, asked = daily(db, kit)

    assert await later(lab, loop) == many
    assert len(asked.fresh) == many
    assert await later(lab, loop) == 0


async def test_only_a_live_workflow_s_record_in_use_is_checked(lab: Lab):
    db = lab.h.db
    kit = PracticeKit(db)
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)
    paused = await lab.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/pause")
    assert paused.status_code == 200, paused.text
    loop, _ = daily(db, kit)

    assert await later(lab, loop) == 0


async def test_a_deploy_s_check_waits_for_the_daily_reading_that_holds_the_lease(lab: Lab):
    """The daily check holds the reading's lease while a slow Jira answers it on its second try.
    A deploy's check of the same write meanwhile waits for that Fits: the deploy isn't refused
    with No answer, and Jira is asked by one check."""
    db = lab.h.db
    kit = PracticeKit(db)
    busy = BusyJira(kit, first=SCALED.ask_seconds * 1.5)
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)

    async def no_key() -> JiraAccount | None:
        return None

    def replica() -> LiveChecks:
        return LiveChecks(db, JiraAccount(PRACTICE, busy), no_key, None, limits=SCALED)

    loop = DailyLiveChecks(Asked(replica()), LiveCheckRows(db), db.clock)
    round_ = asyncio.create_task(loop.check_due())
    await asyncio.wait_for(busy.asking.wait(), SCALED.total_seconds)

    deploy = await replica().check([OURS])

    assert deploy.readings == ((OURS, Fits()),)
    assert await round_ == 1
    assert (busy.asked, busy.busy) == (2, 0), "the daily check asked, twice"
    assert await live_check_of(lab, use_case_id) is None


async def test_a_claimed_record_is_due_again_if_its_replica_stops(lab: Lab):
    db = lab.h.db
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)
    rows = LiveCheckRows(db)
    now = db.clock()

    (claimed,) = await rows.claim_due(now, now + live_check_daily.CLAIMED_FOR, 10)

    assert claimed.lines == (line_json(OURS),)
    assert await rows.claim_due(now, now + live_check_daily.CLAIMED_FOR, 10) == []
    later = now + live_check_daily.CLAIMED_FOR
    assert [r.record for r in await rows.claim_due(later, later + timedelta(minutes=2), 10)] == [
        claimed.record
    ]


# Home: one item for each workflow (ADR 0066, each item shows once).


async def raised(lab: Lab, record: str, run_id: RunId | None = None) -> None:
    rows = LiveCheckRows(lab.h.db)
    now = lab.h.db.clock()
    await rows.found(record, problem(), now - CONFIRM_AFTER)
    await rows.found(record, problem(), now)
    if run_id is not None:
        await rows.stopped(record, run_id)


async def test_a_run_the_check_stopped_shows_as_part_of_the_workflow_s_one_row(lab: Lab):
    use_case_id = await workflow(lab)
    run_id = await stopped_run(lab, use_case_id)
    record = await live_record(lab, use_case_id)
    await raised(lab, record, run_id)

    home = await lab.home("alice")

    assert (home["stopped"], home["stopped_total"]) == ([], 0), "the run isn't a second item"
    (item,) = home["live_checks"]
    assert (item["run_stopped"], item["live_check"]["stopped_run_id"]) == (True, run_id)
    needs = await lab.page("alice", "/api/v1/home/needs", None)
    assert (needs["stopped"], needs["stopped_total"]) == ([], 0), "nor on any page"


async def test_a_run_stopped_for_another_reason_stays_its_own_item(lab: Lab):
    use_case_id = await workflow(lab)
    run_id = await stopped_run(lab, use_case_id)
    record = await live_record(lab, use_case_id)
    await raised(lab, record)

    home = await lab.home("alice")

    assert [s["run_id"] for s in home["stopped"]] == [run_id]
    (item,) = home["live_checks"]
    assert item["run_stopped"] is False


async def test_the_row_is_for_operators_and_only_while_the_workflow_is_live(lab: Lab):
    use_case_id = await workflow(lab)
    record = await live_record(lab, use_case_id)
    await raised(lab, record)

    assert len((await lab.home("dave"))["live_checks"]) == 1, "any Operator"
    assert (await lab.home("bob"))["live_checks"] == [], "an Approver can't fix it"
    paused = await lab.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/pause")
    assert paused.status_code == 200, paused.text
    assert await live_check_of(lab, use_case_id) is None
    assert (await lab.home("alice"))["live_checks"] == []


async def test_migration_0065_adds_the_live_check_of_a_deploy_and_takes_it_away(
    postgres: PostgresUrls,
):
    column = (
        "SELECT data_type FROM information_schema.columns WHERE table_schema = 'builder'"
        " AND table_name = 'deploys' AND column_name = 'live_check'"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            assert conn.execute(column).fetchone() == ("jsonb",)
            downgrade("builder", postgres.owner, "0064")
            assert conn.execute(column).fetchone() is None
        finally:
            upgrade("builder", postgres.owner)
        assert conn.execute(column).fetchone() == ("jsonb",)


NOW_ROUTE = "/api/v1/dev/live-check/{}/now"


async def test_the_dev_route_confirms_a_doesnt_fit_at_once_for_an_operator_only(lab: Lab):
    db = lab.h.db
    kit = PracticeKit(db)
    use_case_id = await workflow(lab)
    await live_record(lab, use_case_id)
    loop, asked = daily(db, kit)
    lab.app.state.live_check_daily = loop
    route = NOW_ROUTE.format(use_case_id)

    assert (await lab.client.post(route)).status_code == 401
    assert (await lab.call("bob", "POST", route)).status_code == 403
    assert (await lab.call("alice", "POST", NOW_ROUTE.format("uc_none"))).status_code == 404

    assert (await lab.call("alice", "POST", route)).status_code == 204
    assert await live_check_of(lab, use_case_id) is None, "a write that fits is no row"

    kit.store.require_field("MOCK", "Task", "components")
    lab.h.advance(timedelta(seconds=1))  # the test clock stands still, a reading is fresh after it
    assert (await lab.call("alice", "POST", route)).status_code == 204
    row = await live_check_of(lab, use_case_id)
    assert (row["words"], row["fix_by"]) == (NEEDS, "jira_admin")
    assert asked.fresh[-2:] == [True, True], "both readings ask Jira afresh"
    [item] = (await lab.home("alice"))["live_checks"]
    assert item["use_case_id"] == use_case_id
    said = item["live_check"]
    # Home's row carries what no longer fits and who can fix it, as the workflow's page.
    assert (said["words"], said["fix_by"], said["fields"]) == (NEEDS, "jira_admin", [FIELD])

    kit.store.reset_fields()
    lab.h.advance(timedelta(seconds=1))
    assert (await lab.call("alice", "POST", route)).status_code == 204
    assert await live_check_of(lab, use_case_id) is None, "a reading that fits clears the row"


def test_the_live_check_dev_route_is_there_only_with_dev_sign_in_and_the_practice_jira():
    route = NOW_ROUTE.format("uc_1")
    real_jira = {**LOCAL_ENV, "JIRA_BASE_URL": "https://jira.example.com"}
    real_jira["JIRA_API_TOKEN"] = "pat-1"
    assert TestClient(create_app(real_jira)).post(route, headers=ALICE).status_code == 404
    assert TestClient(create_app(OIDC_ENV)).post(route).status_code == 404
    assert route not in create_app(LOCAL_ENV).openapi()["paths"]


def test_home_s_stopped_item_carries_the_check_s_words_for_a_run_the_check_stopped():
    from platform_api.builder.home import _stopped
    from platform_api.monitoring.events import RunFailedData
    from platform_api.orchestration.person_runs import RunFacts, Stopped
    from platform_api.shared import RunId, UseCaseId, UserId

    said = "Jira refused the key. An Admin checks it on Settings, Systems."
    facts = RunFacts(RunId("run_1"), UseCaseId("uc_1"), "React", UserId("alice"), "manual", AT)  # pyright: ignore[reportArgumentType]

    def item(reason: str, message: str):
        failure = RunFailedData(
            stage="pending",
            reason=reason,  # pyright: ignore[reportArgumentType]
            retryable=True,
            message=message,
            live_check="key_refused",
        )
        return _stopped(Stopped(facts, AT, failure, None))

    assert item("LiveCheck", said).live_check_words == said
    assert item("LiveCheck", said).live_check_result == "key_refused"
    assert item("AgentError", "GitHub had a problem").live_check_words is None
    assert item("AgentError", "GitHub had a problem").live_check_result is None
