"""The file of who approved what (ADR 0070, building order 5): one row for each decision that was
asked for, and for each deploy and step that asked nobody. Every test downloads it through the
route an Admin's browser uses."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.orchestration import Verdict, WorkflowPlan
from platform_api.orchestration.n8n_calls import Waiting
from platform_api.orchestration.people_store import People
from platform_api.shared import ApprovalId, Digest, Principal, UserId
from tests.conftest import PostgresUrls
from tests.decision_file import PATH, ask, download
from tests.declared import declared_status
from tests.support import ALICE, BOB, LOCAL_ENV, SPEC
from tests.test_approval_control import ALWAYS, OFF
from tests.test_approval_control import Lab as ControlLab
from tests.test_approval_control import lab as control_lab
from tests.test_ask_above_a_number import asks_above, reach, tickets
from tests.test_ask_by_risk import by_risk, connect, made, press, reads_and_tells
from tests.test_changes import ChangeLab, c, lab, v
from tests.test_deploys import turned_off
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import Lab
from tests.test_drafted_workflows import lab as drafts
from tests.test_n8n_wait import ERIN, TWO_STEPS
from tests.test_n8n_write import Writes, w
from tests.test_roll_back_two_approvers import approve, go_back, three_versions
from tests.test_two_approvers import approval_of, deletes, sent

pytestmark = pytest.mark.anyio

__all__ = ["c", "control_lab", "drafts", "lab", "v", "w"]

ALICE_IS = "Alice (alice@example.test)"
BOB_IS = "Bob (bob@example.test)"
CAROL_IS = "Carol (carol@example.test)"
WHO = ("Decided by", "Decision")
KEPT_NOWHERE = "not recorded"
IN_THE_APP = "In the app"


def named(name: str) -> WorkflowPlan:
    return release_check().model_copy(update={"name": name})


async def people_in(db: Database) -> None:
    assert await People(db).seed_dev(DEV_PEOPLE)


# Deploy to live


async def test_a_deploy_one_approver_approved_has_every_column(drafts: Lab):
    view = await sent(drafts, release_check())
    approval = await approval_of(drafts, view)
    assert (await drafts.approve(approval, "bob")).status_code == 201
    await drafts.work()

    file = await download(drafts.db)

    [row] = file.rows
    decided = await decided_at(drafts.db, approval)
    asked = row.pop("Asked at (Asia/Singapore)")
    assert row == {
        "When (Asia/Singapore)": decided,
        "What kind": "Deploy to live",
        "Workflow or setting": "Release check",
        "Version": "1",
        "Risk level": "Normal",
        "Asked by": CAROL_IS,
        "Really asked by (Act as)": KEPT_NOWHERE,
        "Approver": "1 of 1",
        "Decided by": BOB_IS,
        "Really decided by (Act as)": KEPT_NOWHERE,
        "Decision": "Approved",
        "Reason or comment": "",
        "Records": "",
        "How it was answered": IN_THE_APP,
        "Request id": approval,
    }
    assert asked <= decided and asked.endswith(" +08:00")


async def decided_at(db: Database, approval: ApprovalId) -> str:
    async with db.connection("orchestration") as conn:
        row = await (
            await conn.execute(
                "SELECT to_char(at AT TIME ZONE 'Asia/Singapore', 'YYYY-MM-DD HH24:MI:SS') AS at"
                " FROM orchestration.setup_decisions WHERE approval_id = %s",
                (approval,),
            )
        ).fetchone()
    assert row is not None
    return f"{row['at']} +08:00"


async def test_safety_a_high_risk_version_has_a_row_for_each_of_its_two_approvers(drafts: Lab):
    approval = await approval_of(drafts, await sent(drafts, deletes()))
    columns = ("Approver", *WHO, "Risk level")
    assert (await drafts.approve(approval, "bob")).status_code == 201

    halfway = (await download(drafts.db)).cells(*columns)
    assert sorted(halfway) == [
        ("1 of 2", BOB_IS, "Approved", "High risk"),
        ("2 of 2", "Nobody", "Waiting", "High risk"),
    ]

    assert (await drafts.approve(approval, "alice")).status_code == 201
    await drafts.work()
    assert (await download(drafts.db)).cells(*columns) == [
        ("1 of 2", BOB_IS, "Approved", "High risk"),
        ("2 of 2", ALICE_IS, "Approved", "High risk"),
    ]


async def test_a_declined_deploy_gives_the_approver_s_reason_and_no_version(drafts: Lab):
    approval = await approval_of(drafts, await sent(drafts, deletes()))
    state = await drafts.approvals.get(approval)
    assert state is not None
    await drafts.approvals.decide(
        approval, BOB, Verdict.DECLINE, Digest(state.request.digest), "Too risky as it is"
    )
    await drafts.work()

    assert (await download(drafts.db)).cells(*WHO, "Reason or comment", "Version") == [
        (BOB_IS, "Declined", "Too risky as it is", "")
    ]


async def test_safety_with_approval_off_the_row_says_nobody_was_asked_and_who_turned_it_off(
    drafts: Lab,
):
    await turned_off(drafts)
    await drafts.deployed(await drafts.start(user="carol"))

    file = await download(drafts.db)

    [setting, deploy] = file.rows
    assert (setting["What kind"], setting["Decision"]) == ("Settings change", "Confirmed")
    assert (deploy["What kind"], deploy["Decided by"], deploy["Decision"]) == (
        "Deploy to live",
        "Nobody",
        "Nobody had to approve",
    )
    assert deploy["Reason or comment"].startswith(
        "Approval was off. It was turned off by Bob (bob@example.test) on "
    )
    assert (deploy["Version"], deploy["Approver"], deploy["How it was answered"]) == ("1", "", "")
    assert deploy["Request id"].startswith("dep_")


async def test_under_ask_by_risk_the_row_says_the_version_only_reads_and_reports(drafts: Lab):
    connect(drafts)
    await by_risk(drafts)
    await press(drafts, await made(drafts, reads_and_tells()))
    await drafts.work()

    [_, deploy] = (await download(drafts.db)).rows
    assert (deploy["Decision"], deploy["Risk level"], deploy["Reason or comment"]) == (
        "Nobody had to approve",
        "Only reads and reports",
        "The choice was Ask by risk, and this version only reads and reports.",
    )


async def test_safety_a_deploy_request_nobody_answered_in_time_is_a_row(drafts: Lab):
    approval = await approval_of(drafts, await sent(drafts, release_check()))
    request = await drafts.approvals.get(approval)
    assert request is not None and request.request.expires_at is not None
    late = request.request.expires_at + timedelta(seconds=1)
    await drafts.approvals.work_once(late)
    await drafts.work()

    file = await download(drafts.db, last=late.date() + timedelta(days=1))
    assert file.cells(*WHO, "Reason or comment", "Request id") == [
        ("Nobody", "Expired", "Nobody decided in time.", approval)
    ]


async def test_safety_a_request_taken_back_is_a_row_beside_the_deploy_that_followed(drafts: Lab):
    view = await drafts.start(user="alice")
    await drafts.deploy(view["drafted_id"], view["revision"], user="carol")
    await turned_off(drafts)
    await drafts.deploy(view["drafted_id"], view["revision"], user="carol")
    await drafts.work()

    file = await download(drafts.db)
    deploys = [r for r in file.rows if r["What kind"] == "Deploy to live"]
    assert sorted(r["Decision"] for r in deploys) == ["Nobody had to approve", "Withdrawn"]


async def test_a_request_from_before_deploy_records_says_what_was_not_recorded(
    drafts: Lab, postgres: PostgresUrls
):
    approval = await approval_of(drafts, await sent(drafts, release_check()))
    with psycopg.connect(postgres.owner) as conn:
        conn.execute("DELETE FROM builder.deploy_steps")
        conn.execute("DELETE FROM builder.deploys")

    [row] = (await download(drafts.db)).rows
    assert (row["Request id"], row["Version"], row["Risk level"]) == (
        approval,
        KEPT_NOWHERE,
        KEPT_NOWHERE,
    )


# Going back, and the paths that make a version from a deployed one


async def test_going_back_at_once_and_through_deploy_to_live_are_each_one_row(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await three_versions(c, postgres)
    change = (await go_back(c, use_case_id, 2)).json()
    await c.deploy(change)
    for who in (BOB, Principal(UserId("dan"), BOB.roles, "Dan")):
        await approve(c, change["change_id"], who)
    at_once = await c.v.rollback("alice", use_case_id, 3, in_use=4)
    assert at_once.status_code == 200, at_once.text

    file = await download(c.v.own.lab.h.db)

    back = [r for r in file.rows if r["What kind"] == "Go back to an older version"]
    assert [(r["Version"], r["Decided by"], r["Decision"], r["Risk level"]) for r in back] == [
        ("4", BOB_IS, "Approved", "High risk"),
        ("4", "Dan (dan@example.com)", "Approved", "High risk"),
        ("5", "Nobody", "Nobody had to approve", "Normal"),
    ]
    assert back[2]["Reason or comment"] == (
        "Version 3 went live before, so going back to it asked nobody again."
    )
    assert back[2]["Asked by"] == ALICE_IS
    assert {r["Workflow or setting"] for r in back} == {"LangGraph release check"}


async def test_a_new_schedule_is_a_row_that_asked_nobody(c: ChangeLab):
    use_case_id, _ = await c.live()
    read = (await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    body = {"expected_version": read["version"], "day": "friday", "at": "17:30"}
    saved = await c.call("carol", "PUT", f"/api/v1/use-cases/{use_case_id}/schedule", body)
    assert saved.status_code == 200, saved.text

    [row] = [r for r in (await download(c.v.own.lab.h.db)).rows if r["What kind"] == "New schedule"]
    assert (row["Asked by"], row["Decision"], row["Reason or comment"]) == (
        CAROL_IS,
        "Nobody had to approve",
        "Only its schedule changed, so its last deploy still counts.",
    )


# An Ask an Approver step in a run


async def test_a_run_s_step_says_who_decided_and_how_many_records_it_held(w: Writes):
    await people_in(w.h.db)
    asks_above(w, 20)
    assert isinstance(await reach(w, tickets(21)), Waiting)
    await w.decide(BOB)

    [row] = (await download(w.h.db)).rows
    assert (row["What kind"], row["Workflow or setting"], row["Version"]) == (
        "Approval step in a run",
        SPEC.use_case_name,
        str(SPEC.use_case_version),
    )
    assert (row["Decided by"], row["Really decided by (Act as)"], row["Decision"]) == (
        BOB_IS,
        BOB_IS,
        "Approved",
    )
    assert (row["Records"], row["How it was answered"]) == ("21", IN_THE_APP)
    assert row["Request id"] == await w.approval_id()


async def test_safety_at_or_under_its_number_the_row_says_nobody_was_asked(w: Writes):
    await people_in(w.h.db)
    asks_above(w, 20)
    await reach(w, tickets(20))

    [row] = (await download(w.h.db)).rows
    assert (row["Decided by"], row["Decision"], row["Records"], row["Reason or comment"]) == (
        "Nobody",
        "Nobody had to approve",
        "20",
        "It held 20 records, and the step asks above 20.",
    )
    assert row["Request id"].startswith("cnt_")


async def test_each_of_a_step_s_two_approvers_is_a_row_with_their_own_comment(w: Writes):
    await people_in(w.h.db)
    w.workflows.spec = replace(SPEC, approval_policy=TWO_STEPS)
    await w.ask()
    await w.decide(BOB)
    approval = await w.approval_id()
    [request] = await w.rows("SELECT digest FROM orchestration.approval_requests")
    await w.orchestrator.decide(
        approval, ERIN, 1, Verdict.DECLINE, Digest(request["digest"]), "Wrong project"
    )

    assert (await download(w.h.db)).cells("Approver", *WHO, "Reason or comment") == [
        ("1 of 2", BOB_IS, "Approved", ""),
        ("2 of 2", "erin", "Declined", "Wrong project"),
    ]


async def test_an_answer_on_the_page_and_one_in_the_practice_copy_of_teams_read_apart(w: Writes):
    await people_in(w.h.db)
    w.workflows.spec = replace(SPEC, approval_policy=TWO_STEPS)
    await w.ask()
    await w.decide(BOB)
    approval = await w.approval_id()
    [request] = await w.rows("SELECT digest FROM orchestration.approval_requests")
    digest = Digest(request["digest"])
    await w.orchestrator.decide(
        approval, ERIN, 1, Verdict.APPROVE, digest, answered_in="practice_drawer"
    )

    assert (await download(w.h.db)).cells("Approver", "How it was answered") == [
        ("1 of 2", IN_THE_APP),
        ("2 of 2", "In the Teams practice copy"),
    ]


async def test_safety_a_run_s_request_nobody_answered_in_time_is_a_row(w: Writes):
    await people_in(w.h.db)
    await w.ask()
    assert (await download(w.h.db)).cells(*WHO) == [("Nobody", "Waiting")]
    await w.tick(timedelta(days=8))

    file = await download(w.h.db)
    assert file.cells(*WHO, "Reason or comment") == [
        ("Nobody", "Expired", "Nobody decided in time.")
    ]


async def test_safety_acting_as_someone_names_both_people(w: Writes):
    await people_in(w.h.db)
    await w.ask()
    await w.decide(replace(BOB, real=ALICE))

    [row] = (await download(w.h.db)).rows
    assert (row["Decided by"], row["Really decided by (Act as)"]) == (BOB_IS, ALICE_IS)


async def test_a_run_its_schedule_started_says_so_and_shows_the_deploy_s_risk_level(
    w: Writes, postgres: PostgresUrls
):
    await people_in(w.h.db)
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approval_id, approved_by, version, n8n_version_id, level)"
            " VALUES ('dep_v1', %s, 'on', 'alice', '2026-01-01', 'asked', 'apr_v1', 'bob', 1,"
            " 'v1', 'high')",
            (SPEC.use_case_id,),
        )
    asks_above(w, None)
    await reach(w, tickets(3))

    [row] = (await download(w.h.db)).rows
    assert (row["Risk level"], row["Records"]) == ("High risk", "3")
    assert row["Asked by"].endswith(", by its schedule")


# A setting a second Admin confirms


async def test_a_setting_s_confirmation_names_the_setting_and_both_admins(control_lab: ControlLab):
    waiting = await control_lab.ask("bob", OFF)
    assert (await control_lab.decide("alice", waiting, "confirm")).status_code == 201

    [row] = (await download(control_lab.db)).rows
    assert (row["What kind"], row["Workflow or setting"], row["Version"], row["Risk level"]) == (
        "Settings change",
        "Turn approval off",
        "",
        "",
    )
    assert (row["Asked by"], row["Decided by"], row["Decision"], row["Request id"]) == (
        BOB_IS,
        ALICE_IS,
        "Confirmed",
        waiting["confirmation_id"],
    )
    assert (row["Really asked by (Act as)"], row["Really decided by (Act as)"]) == (
        BOB_IS,
        ALICE_IS,
    )


async def test_safety_settings_requests_refused_ended_or_left_are_rows_too(
    control_lab: ControlLab,
):
    refused = await control_lab.ask("bob", OFF)
    assert (await control_lab.decide("alice", refused, "not_now")).status_code == 201
    await control_lab.ask("bob", OFF)
    assert (await control_lab.call("alice", "PUT", "/api/v1/settings/approval", ALWAYS)).is_success
    left = await control_lab.ask("bob", OFF)
    control_lab.clock["now"] += timedelta(hours=30)

    file = await download(control_lab.db)

    by_decision = {r["Decision"]: r for r in file.rows}
    assert set(by_decision) == {"Not now", "Closed", "Expired"} and len(file.rows) == 3
    assert by_decision["Not now"]["Decided by"] == ALICE_IS
    assert by_decision["Closed"]["Reason or comment"].endswith("because Alice chose Always ask.")
    expired = by_decision["Expired"]
    assert (expired["Request id"], expired["Decided by"]) == (left["confirmation_id"], "Nobody")
    ends = datetime.fromisoformat(left["ends_at"])
    assert datetime.fromisoformat(expired["When (Asia/Singapore)"]) == ends


async def test_safety_a_settings_request_a_newer_one_replaced_is_a_row(
    control_lab: ControlLab, postgres: PostgresUrls
):
    """A new AI model address asked for again keeps the same request, so only its lines in the
    settings history still say what was asked first."""
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "INSERT INTO orchestration.confirmations (id, kind, change, digest, asked_by, asked_at)"
            " VALUES ('cfm_1', 'model_address', %s, 'd', 'bob', '2026-12-15 03:00+00')",
            ('{"model": "m2", "host": "two.example"}',),
        )
        for at, by, words in (
            ("2026-12-15 02:00+00", "alice", "Alice asked to use m1 at one.example."),
            ("2026-12-15 03:00+00", "bob", "Bob asked to use m2 at two.example."),
        ):
            conn.execute(
                "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by,"
                " confirmation_id, summary) VALUES (%s, 'model', %s, 'cfm_1', %s)",
                (at, by, words),
            )

    file = await download(control_lab.db)
    assert file.cells("Workflow or setting", "Asked by", "Decision", "Reason or comment") == [
        (
            "AI model address",
            ALICE_IS,
            "Replaced",
            "A newer request replaced it. Alice asked to use m1 at one.example.",
        ),
        ("Use m2 at two.example", BOB_IS, "Waiting", "Nobody has decided yet."),
    ]


# The file


@pytest.mark.parametrize("name", ["=1+1", "+65 check", "-2 check", "@SUM(A1)"])
async def test_safety_a_name_that_looks_like_a_formula_never_runs_in_a_spreadsheet(
    drafts: Lab, name: str
):
    await sent(drafts, named(name))

    [row] = (await download(drafts.db)).rows
    assert row["Workflow or setting"] == f"'{name}"


async def test_a_name_with_a_comma_a_quote_a_new_line_and_other_letters_reads_back_whole(
    drafts: Lab,
):
    name = 'Rapport, "été"\n软件版本检查 सूची'
    await sent(drafts, named(name))

    file = await download(drafts.db)
    [row] = file.rows
    assert row["Workflow or setting"] == name
    assert file.response.content.startswith(b"\xef\xbb\xbf"), "Excel reads it as UTF-8"


async def test_an_empty_range_still_gives_a_file_that_says_so(db: Database):
    await people_in(db)

    file = await download(db, first="2026-11-01", last="2026-11-30")

    assert len(file.lines) == 2, "the column names, then the last line"
    assert file.end.startswith("End of file. 0 rows, for 1 Nov 2026 to 30 Nov 2026")
    assert "Downloaded by Alice (alice@example.test) on " in file.end
    headers = file.response.headers
    assert headers["content-type"] == "text/csv; charset=utf-8"
    assert headers["content-disposition"] == (
        'attachment; filename="who-approved-what-2026-11-01-to-2026-11-30.csv"'
    )
    assert headers["cache-control"] == "no-store"


async def test_safety_a_file_that_stops_at_its_limit_says_so_and_where_to_go_on(w: Writes):
    """A file covers whole days, so asking again from the day it stopped on gives new rows only
    when that day isn't the one it began on."""
    await people_in(w.h.db)
    asks_above(w, 20)
    w.h.clock["now"] = datetime(2026, 11, 2, 4, tzinfo=UTC)
    for execution, later in (
        ("101", timedelta(days=1)),
        ("102", timedelta(hours=1)),
        ("103", timedelta(hours=1)),
        ("104", timedelta(days=1)),
        ("105", timedelta()),
    ):
        await reach(w, tickets(2), execution=execution)
        w.h.advance(later)
    first, busy, last = date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)
    stops = "This file stops here, at its limit of 2 rows, and there are more. "
    busy_day = (
        "3 Nov 2026 alone has more rows than one file holds, so no file has the rest of that day. "
        "The platform still keeps them in its database. "
    )

    whole = await download(w.h.db, first=first, last=last, most=5)
    assert (len(whole.rows), whole.end.startswith("End of file. 5 rows")) == (5, True)
    cut = await download(w.h.db, first=first, last=last, most=2)
    assert len(cut.rows) == 2
    assert cut.end.startswith(f"{stops}Download again from 3 Nov 2026 to go on. It was asked ")
    again = await download(w.h.db, first=busy, last=last, most=2)
    assert again.end.startswith(
        f"{stops}{busy_day}Download again from 4 Nov 2026 for the days after it. It was asked "
    )
    one_day = await download(w.h.db, first=busy, last=busy, most=2)
    assert one_day.end.startswith(f"{stops}{busy_day}It was asked ")


async def test_days_are_the_team_s_own_and_neighbouring_ranges_share_no_row(w: Writes):
    """A step counted at 23:59 in Singapore is that day's, though it is another day in UTC."""
    await people_in(w.h.db)
    asks_above(w, 20)
    w.h.clock["now"] = datetime(2026, 11, 3, 15, 59, 59, tzinfo=UTC)
    await reach(w, tickets(1))
    w.h.advance(timedelta(seconds=1))
    await reach(w, tickets(2), execution="102")

    third = await download(w.h.db, first=date(2026, 11, 3), last=date(2026, 11, 3))
    fourth = await download(w.h.db, first=date(2026, 11, 4), last=date(2026, 11, 4))

    assert third.cells("When (Asia/Singapore)", "Records") == [("2026-11-03 23:59:59 +08:00", "1")]
    assert fourth.cells("When (Asia/Singapore)") == [("2026-11-04 00:00:00 +08:00",)]


# Who may download, and the log of it


async def test_safety_only_an_admin_downloads_it(db: Database):
    await people_in(db)
    app = create_app(LOCAL_ENV)

    refused = await ask(db, "carol")
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        "Only an Admin can download who approved what.",
    )
    declared_status(app, "GET", PATH, refused)
    unknown = await ask(db, None)
    assert unknown.status_code == 401
    declared_status(app, "GET", PATH, unknown)
    async with db.connection("orchestration") as conn:
        logged = await conn.execute(
            "SELECT 1 FROM orchestration.settings_changes WHERE area = 'downloads'"
        )
        assert await logged.fetchone() is None


@pytest.mark.parametrize(
    ("first", "last"),
    [("2026-12-02", "2026-12-01"), ("2026-12-01", "9999-12-31"), ("soon", "2026-12-01")],
)
async def test_a_range_that_is_no_range_is_refused(db: Database, first: str, last: str):
    await people_in(db)
    refused = await ask(db, "alice", first, last)
    assert refused.status_code == 422


async def test_safety_each_download_is_in_the_settings_history_with_who_really_did_it(
    db: Database,
):
    await people_in(db)

    await download(db, first="2026-11-01", last="2026-11-30", act_as="bob")

    [newest, *_] = await People(db).history(5)
    assert newest.change.area == "downloads"
    assert newest.change.summary == (
        "Alice, acting as Bob, downloaded who approved what, 1 Nov 2026 to 30 Nov 2026."
    )
    assert (newest.change.changed_by, newest.change.changed_by_real) == ("bob", "alice")


async def test_safety_sixty_downloads_leave_an_older_approval_change_in_the_history(
    control_lab: ControlLab,
):
    waiting = await control_lab.ask("bob", OFF)
    assert (await control_lab.decide("alice", waiting, "confirm")).status_code == 201
    before = [c["summary"] for c in await control_lab.history()]
    assert len(before) == 2

    for _ in range(60):
        await download(control_lab.db)

    assert [c["summary"] for c in await control_lab.history()] == before
    shown = (await control_lab.call("carol", "GET", "/api/v1/settings/history")).json()["changes"]
    downloads = [c["summary"] for c in shown if c["area"] == "downloads"]
    assert len(downloads) == 50
    assert downloads[0].startswith("Alice downloaded who approved what, ")


async def test_a_download_is_not_itself_a_decision_in_the_file(db: Database):
    await people_in(db)
    await download(db)
    assert (await download(db)).rows == []
