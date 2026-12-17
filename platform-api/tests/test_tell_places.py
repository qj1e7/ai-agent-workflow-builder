"""ADR 0063, section 5: only a different Tell flow pauses the workflows that tell. A deploy record
names the flow its Tell goes by, as a one-way mark, or no flow. One that named none goes by the
first flow connected after it, kept beside it with who connected it and when. Every other system
keeps today's exact comparison."""

from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from platform_api.builder.deploys import (
    TELL_NONE,
    Described,
    FirstFlow,
    SystemPlace,
    moved_places,
    still_in_place,
    tell_connectors,
    tell_said,
    tell_words,
)
from platform_api.builder.layout import lay_out
from platform_api.builder.live_uses import DeployUses
from platform_api.builder.sweep import what_moved
from platform_api.builder.tell_records import DeployTellRecords
from platform_api.db import Database, json
from platform_api.orchestration import ADDS_AND_EDITS_PAGES, FlowMark, TellFlowConnected
from platform_api.shared import TEAM_TIME_ZONE, UserId
from tests.conftest import PostgresUrls
from tests.test_deploys import _deployed
from tests.test_drafted_workflows import HELD
from tests.test_layout import RELEASE_CHECK

pytestmark = pytest.mark.anyio

A = FlowMark("flow:aaaaaaaaaaaaaaaa", "a1b2")
B = FlowMark("flow:bbbbbbbbbbbbbbbb", "c3d4")
AT = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)


def tell(address: str | None, first: FlowMark | None = None, system: str = "Teams") -> SystemPlace:
    return SystemPlace(
        system,
        address,
        None,
        first=None
        if first is None
        else FirstFlow(first.mark, first.end, UserId("carol"), "Carol", AT),
    )


def now(flow: FlowMark | None, system: str = "Teams") -> dict[str, SystemPlace]:
    return {system: SystemPlace(system, TELL_NONE if flow is None else flow.mark, None)}


def record(*places: SystemPlace) -> Described:
    return Described(places, (), {})


@pytest.mark.parametrize(
    ("named", "connected", "moved"),
    [
        (tell(TELL_NONE), A, False),
        (tell(TELL_NONE, first=A), A, False),
        (tell(TELL_NONE, first=A), B, True),
        (tell(TELL_NONE, first=A), None, False),
        (tell(A.mark), A, False),
        (tell(A.mark), None, False),
        (tell(A.mark), B, True),
        (tell("prod-01.example.logic.azure.example", first=A), A, False),
        (tell("prod-01.example.logic.azure.example", first=A), B, True),
        (tell("prod-01.example.logic.azure.example"), A, True),
        (tell(TELL_NONE), None, False),
    ],
    ids=[
        "the first flow pauses nothing",
        "a record that named none goes by the first flow after it",
        "a different flow pauses it",
        "Disconnect pauses nothing",
        "the same flow",
        "the flow it named, disconnected",
        "a flow other than the one it named",
        "a host named before, with the flow in use beside it",
        "a host named before, and another flow now",
        "a host named before, with no flow beside it, is never taken as any flow",
        "nothing named and nothing connected",
    ],
)
def test_a_tell_place_moves_only_when_it_goes_by_a_flow_and_another_is_connected(
    named: SystemPlace, connected: FlowMark | None, moved: bool
):
    held = now(connected)
    assert bool(moved_places(record(named), held)) is moved
    assert still_in_place(record(named), held) is not moved


def test_every_tell_place_is_judged_the_same_way():
    for system in ("Teams", "email", "Teams and email"):
        assert moved_places(record(tell(A.mark, system=system)), now(B, system))
        assert not moved_places(record(tell(TELL_NONE, system=system)), now(A, system))


def test_every_other_system_keeps_the_exact_comparison():
    jira = HELD["Jira"]
    assert not moved_places(record(jira), HELD)
    moved = {**HELD, "Jira": SystemPlace("Jira", jira.address, "someone@example.test")}
    assert moved_places(record(jira), moved)
    assert not still_in_place(record(jira), moved)


def test_the_flow_s_end_and_the_first_flow_are_words_beside_the_place_and_never_compared():
    named = SystemPlace("Teams", A.mark, None, end="a1b2")
    held = {"Teams": SystemPlace("Teams", A.mark, None, end="zzzz")}
    assert not moved_places(record(named), held)


# The records, in the database.


def _tell_deployed(
    conn: psycopg.Connection[Any], use_case_id: str, places: list[dict[str, Any]], pressed: datetime
) -> None:
    _deployed(conn, use_case_id, lay_out(RELEASE_CHECK))
    conn.execute(
        "UPDATE builder.use_case_versions SET name = %s WHERE use_case_id = %s",
        (use_case_id, use_case_id),
    )
    conn.execute(
        "UPDATE builder.deploys SET systems = %s, pressed_at = %s WHERE use_case_id = %s",
        (json(places), pressed, use_case_id),
    )


async def _places(db: Database, use_case_id: str) -> list[dict[str, Any]]:
    async with db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT systems FROM builder.deploys WHERE use_case_id = %s", (use_case_id,)
            )
        ).fetchone()
    assert row is not None
    return list(row["systems"])


def connected(flow: FlowMark, at: datetime, upgrade: bool = False) -> TellFlowConnected:
    return TellFlowConnected(flow, UserId("carol"), "Carol", at, upgrade)


async def test_the_first_flow_is_kept_beside_each_record_that_named_none_and_nothing_else(
    db: Database, postgres: PostgresUrls
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _tell_deployed(
            conn, "uc_none", [{"system": "Teams", "address": TELL_NONE, "account": None}], AT
        )
        _tell_deployed(
            conn,
            "uc_named",
            [{"system": "Teams", "address": A.mark, "account": None, "end": "a1b2"}],
            AT,
        )
        _tell_deployed(
            conn,
            "uc_after",
            [{"system": "email", "address": TELL_NONE, "account": None}],
            AT + timedelta(hours=2),
        )
        _tell_deployed(
            conn,
            "uc_host",
            [
                {
                    "system": "Teams",
                    "address": "prod-01.example.logic.azure.example",
                    "account": None,
                }
            ],
            AT,
        )
    records = DeployTellRecords(db)

    await records.note_first(
        [connected(A, AT + timedelta(hours=1)), connected(B, AT + timedelta(hours=3))]
    )

    [none] = await _places(db, "uc_none")
    assert none["address"] == TELL_NONE
    assert none["first"] == {
        "mark": A.mark,
        "end": "a1b2",
        "by": "carol",
        "by_name": "Carol",
        "at": (AT + timedelta(hours=1)).isoformat(),
    }
    [after] = await _places(db, "uc_after")
    assert after["first"]["mark"] == B.mark, "the first flow connected after it"
    [named] = await _places(db, "uc_named")
    assert "first" not in named
    [host] = await _places(db, "uc_host")
    assert "first" not in host, "a host named before goes by the flow in use at the upgrade only"


async def test_a_host_named_before_goes_by_the_flow_in_use_at_the_upgrade(
    db: Database, postgres: PostgresUrls
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _tell_deployed(
            conn,
            "uc_host",
            [
                {
                    "system": "Teams",
                    "address": "prod-01.example.logic.azure.example",
                    "account": None,
                }
            ],
            AT,
        )
    await DeployTellRecords(db).note_first([connected(A, AT + timedelta(days=3), upgrade=True)])
    [host] = await _places(db, "uc_host")
    assert (host["address"], host["first"]["mark"]) == (
        "prod-01.example.logic.azure.example",
        A.mark,
    )


async def test_noting_the_first_flow_twice_changes_nothing(db: Database, postgres: PostgresUrls):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _tell_deployed(
            conn, "uc_none", [{"system": "Teams", "address": TELL_NONE, "account": None}], AT
        )
    records = DeployTellRecords(db)
    await records.note_first([connected(A, AT + timedelta(hours=1))])
    await records.note_first(
        [connected(A, AT + timedelta(hours=1)), connected(B, AT + timedelta(hours=2))]
    )
    [none] = await _places(db, "uc_none")
    assert none["first"]["mark"] == A.mark


async def test_a_different_flow_would_pause_each_live_workflow_that_goes_by_another_and_no_other(
    db: Database, postgres: PostgresUrls
):
    """The count the row shows before a save is what the sweep pauses: each live workflow whose
    record goes by a flow other than the new one."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _tell_deployed(conn, "uc_a", [{"system": "Teams", "address": A.mark, "account": None}], AT)
        _tell_deployed(
            conn, "uc_none", [{"system": "email", "address": TELL_NONE, "account": None}], AT
        )
        _tell_deployed(
            conn,
            "uc_later",
            [{"system": "Teams", "address": TELL_NONE, "account": None}],
            AT + timedelta(days=1),
        )
        _tell_deployed(
            conn,
            "uc_quiet",
            [{"system": "Jira", "address": "https://jira.example.test", "account": None}],
            AT,
        )
    records = DeployTellRecords(db)
    await records.note_first([connected(A, AT + timedelta(hours=1))])

    assert await records.would_pause(A) == [], "the same flow again pauses nothing"
    assert await records.would_pause(B) == ["uc_a", "uc_none"], (
        "uc_a and uc_none go by flow A, uc_later by the next"
    )


async def test_a_system_moved_to_another_account_would_pause_each_live_workflow_that_names_it(
    db: Database, postgres: PostgresUrls
):
    site = "https://codesparks.atlassian.net"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        for id_, system, account in (
            ("uc_one", "Confluence", "bot-1"),
            ("uc_two", "Confluence", "bot-2"),
            ("uc_jira", "Jira", "bot-1"),
        ):
            place = {"system": system, "address": site, "account": account}
            _tell_deployed(conn, id_, [place], AT)

    uses = DeployUses(db)
    assert await uses.using("Confluence") == ["uc_one", "uc_two"]
    assert await uses.using("Slack") == []
    assert await uses.would_pause("Confluence", site, "bot-1", None) == ["uc_two"]
    assert await uses.would_pause("Confluence", site, "bot-3", None) == ["uc_one", "uc_two"]


async def test_a_sign_in_that_can_do_less_would_pause_only_the_workflows_that_need_more(
    db: Database, postgres: PostgresUrls
):
    place = {"system": "Confluence", "address": "https://x.atlassian.net", "account": "bot"}
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        _tell_deployed(conn, "uc_reads", [{**place, "needs": []}], AT)
        _tell_deployed(conn, "uc_changes", [{**place, "needs": [ADDS_AND_EDITS_PAGES]}], AT)
    uses = DeployUses(db)
    same = ("Confluence", place["address"], place["account"])
    assert await uses.would_pause(*same, frozenset({ADDS_AND_EDITS_PAGES})) == []
    assert await uses.would_pause(*same, frozenset({"read:page:confluence"})) == ["uc_changes"]


def test_whoever_connected_the_flow_a_record_that_named_none_goes_by_is_a_party():
    """Fable m2: the first flow's connector, and whoever connected the flow in use now."""
    dana = {"Teams": UserId("dana"), "Jira": UserId("dana")}
    assert tell_connectors(record(tell(TELL_NONE, first=A)), {}) == {"carol"}
    assert tell_connectors(record(tell(TELL_NONE, first=A)), dana) == {"carol", "dana"}
    assert tell_connectors(record(tell(TELL_NONE)), dana) == {"dana"}
    assert tell_connectors(record(tell(A.mark)), dana) == frozenset(), "it named its flow"
    jira = SystemPlace("Jira", "https://jira.example.test", None)
    assert tell_connectors(record(jira), dana) == frozenset()
    assert tell_connectors(None, dana) == frozenset()


def test_a_moved_tell_place_is_said_by_its_flow_and_never_by_its_mark():
    assert tell_words(SystemPlace("Teams", A.mark, None, end="a1b2")) == "flow …a1b2"
    assert tell_words(tell(TELL_NONE, first=A)) == "flow …a1b2"
    assert tell_words(tell(TELL_NONE)) == "not connected"
    assert tell_words(SystemPlace("Teams", "address:0123456789abcdef", None)) == (
        "the flow set when the platform was deployed"
    )
    assert what_moved(["Teams"]) == "Teams posts go through another flow now."
    assert what_moved(["Jira", "email"]) == (
        "Jira’s address or account changed. Teams posts go through another flow now."
    )


def test_the_deploy_page_names_a_tell_s_place_in_the_words_of_section_4():
    zone = TEAM_TIME_ZONE
    assert tell_said(SystemPlace("Teams", A.mark, None, end="a1b2"), zone) == (
        "Teams, through flow …a1b2"
    )
    assert tell_said(tell(TELL_NONE), zone) == (
        "Teams isn’t connected. Once it is, posts go out with no new approval."
    )
    first = SystemPlace(
        "email",
        TELL_NONE,
        None,
        first=FirstFlow(
            A.mark, "a1b2", UserId("carol"), "Carol", datetime(2026, 12, 12, 2, tzinfo=UTC)
        ),
    )
    assert tell_said(first, zone) == (
        "Teams, through flow …a1b2, connected by Carol on 12 Dec, after this deploy."
    )
    assert tell_said(HELD["Jira"], zone) is None
