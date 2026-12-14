"""The live check's readings (ADR 0067, section 5): a Fits reading from the last 10 minutes
answers the next check, across every replica, and nothing else is ever reused.

Readings are keyed by the account asked, the project and the issue type. One replica claims the
reading with a lease, and the others wait up to the 3 second budget for its Fits."""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import psycopg
import pytest

from platform_api.db import Database
from platform_api.migrations import downgrade, upgrade
from platform_api.orchestration.dispatch import PRACTICE
from platform_api.orchestration.jira import CreateMeta
from platform_api.orchestration.live_check_lines import JiraNewTicket
from platform_api.orchestration.live_check_store import LiveCheckStore, ReadingKey, screen_of
from platform_api.orchestration.live_checks import (
    DoesntFit,
    Fits,
    JiraAccount,
    Limits,
    LiveChecks,
    NoAnswer,
)
from tests.conftest import PostgresUrls, truncate_all
from tests.practice import PracticeKit, no_wait

pytestmark = pytest.mark.anyio

FAST = Limits(ask_seconds=1.0, total_seconds=4.0, retry_wait_seconds=0.01, poll_seconds=0.01)
OURS = JiraNewTicket(
    ("Propose",),
    "writer",
    "MOCK",
    "Task",
    "name",
    frozenset({"project", "issuetype", "summary", "labels"}),
)
WITH_DETAILS = JiraNewTicket(
    ("Propose with details",),
    "writer",
    "MOCK",
    "Task",
    "name",
    frozenset({"project", "issuetype", "summary", "labels", "description"}),
)
KEY = ReadingKey("writer", PRACTICE, "MOCK", "Task")


@pytest.fixture
async def clocked(postgres: PostgresUrls) -> AsyncIterator[tuple[Database, list[datetime]]]:
    truncate_all(postgres.owner)
    now = [datetime.fromisoformat("2026-12-14T08:00:00+00:00")]
    database = Database(postgres.contexts, clock=lambda: now[0])
    await database.open()
    try:
        yield database, now
    finally:
        await database.close()


def checks(db: Database, kit: PracticeKit) -> LiveChecks:
    async def system_key() -> JiraAccount | None:
        return None

    writer = JiraAccount(PRACTICE, kit.jira)
    return LiveChecks(db, writer, system_key, None, limits=FAST, sleep=no_wait)


def asked(kit: PracticeKit) -> list[str]:
    return [call for call in kit.store.calls if "createmeta" in call]


async def test_adr_test_6_ten_checks_on_two_replicas_ask_jira_once(db: Database):
    """ADR 0067, test 6: ten workflows that start in the same minute on two replicas and write to
    one project. Jira is asked once, one set of create metadata calls."""
    kit = PracticeKit(db)
    replicas = (checks(db, kit), checks(db, kit))
    lines = (OURS, WITH_DETAILS)
    results = await asyncio.gather(*(replicas[n % 2].check([lines[n % 2]]) for n in range(10)))
    assert all(result.passes for result in results)
    assert asked(kit) == [
        "GET /rest/api/2/issue/createmeta/MOCK/issuetypes",
        "GET /rest/api/2/issue/createmeta/MOCK/issuetypes/3",
    ]


async def test_adr_test_6_a_no_answer_reading_is_never_reused(db: Database):
    """ADR 0067, test 6, its second half."""
    kit = PracticeKit(db)
    live = checks(db, kit)
    kit.store.fail_next(503, times=2)
    assert (await live.check([OURS])).stop == NoAnswer("Jira didn’t answer, so nothing ran.")
    assert len(asked(kit)) == 0
    assert (await live.check([OURS])).passes
    assert len(asked(kit)) == 2
    async with db.transaction("orchestration") as uow:
        kept = await LiveCheckStore().fits(uow, KEY, uow.now - timedelta(minutes=10))
    assert kept is not None


async def test_a_fits_reading_answers_for_ten_minutes_and_each_line_is_judged_on_it(
    clocked: tuple[Database, list[datetime]],
):
    db, now = clocked
    kit = PracticeKit(db)
    live = checks(db, kit)
    assert (await live.check([OURS])).passes
    kit.store.require_field("MOCK", "Task", "description")
    now[0] += timedelta(minutes=9, seconds=59)
    assert (await live.check([OURS])).passes
    assert (await live.check([WITH_DETAILS])).passes
    assert len(asked(kit)) == 2

    now[0] += timedelta(seconds=2)
    assert (await live.check([OURS])).stop == DoesntFit(
        "Jira project MOCK now needs Description on new tickets.", ("Description",)
    )
    assert len(asked(kit)) == 4


WITH_DUE = JiraNewTicket(
    ("Propose with a due date",),
    "writer",
    "MOCK",
    "Task",
    "name",
    frozenset({"project", "issuetype", "summary", "labels", "duedate"}),
)
WITH_COMPONENTS = JiraNewTicket(
    ("Propose with components",),
    "writer",
    "MOCK",
    "Task",
    "name",
    frozenset({"project", "issuetype", "summary", "labels", "components"}),
)


async def test_a_kept_reading_answers_only_fits_so_a_field_put_back_on_the_screen_is_read_again(
    db: Database,
):
    """ADR 0067, sections 3 and 5: only a Fits reading answers a later check. A kept screen that
    a new line doesn't fit says nothing about Jira now, so Jira is asked again."""
    kit = PracticeKit(db)
    live = checks(db, kit)
    kit.store.off_screen("MOCK", "Task", "duedate")
    assert (await live.check([OURS])).passes
    kit.store.reset_fields()

    checked = await live.check([WITH_DUE])

    assert checked.readings == ((WITH_DUE, Fits()),)
    assert len(asked(kit)) == 4, "asked again"


async def test_a_kept_reading_answers_only_fits_so_a_field_made_optional_is_read_again(
    db: Database,
):
    kit = PracticeKit(db)
    live = checks(db, kit)
    kit.store.require_field("MOCK", "Task", "components")
    assert (await live.check([WITH_COMPONENTS])).passes
    kit.store.reset_fields()

    checked = await live.check([OURS])

    assert checked.readings == ((OURS, Fits()),)
    assert len(asked(kit)) == 4, "asked again"


async def test_lines_asked_again_are_all_judged_on_what_jira_says_now(db: Database):
    kit = PracticeKit(db)
    live = checks(db, kit)
    kit.store.off_screen("MOCK", "Task", "duedate")
    assert (await live.check([OURS])).passes
    kit.store.require_field("MOCK", "Task", "components")

    both = await live.check([WITH_DUE, OURS])

    needs = "Jira project MOCK now needs Component/s on new tickets."
    assert [result for _, result in both.readings] == [
        DoesntFit(
            f"{needs} Jira project MOCK no longer takes duedate on new tickets.",
            ("Component/s",),
        ),
        DoesntFit(needs, ("Component/s",)),
    ]
    assert len(asked(kit)) == 4, "one ask again for both lines"


async def test_a_reading_that_doesnt_fit_is_kept_but_never_reused(db: Database):
    kit = PracticeKit(db)
    live = checks(db, kit)
    kit.store.drop_issue_type("MOCK", "Task")
    first = await live.check([OURS])
    assert first.stop == DoesntFit(
        "Jira project MOCK has no issue type Task now.", issue_type_missing=True
    )
    async with db.transaction("orchestration") as uow:
        row = await (
            await uow.conn.execute(
                "SELECT state, words, fields FROM orchestration.live_check_readings"
            )
        ).fetchone()
    assert row == {
        "state": "doesnt_fit",
        "words": "Jira project MOCK has no issue type Task now.",
        "fields": None,
    }
    kit.store.reset_fields()
    assert (await live.check([OURS])).passes
    assert len(asked(kit)) == 3


async def test_a_fresh_check_reads_again(db: Database):
    kit = PracticeKit(db)
    live = checks(db, kit)
    assert (await live.check([OURS])).passes
    assert (await live.check([OURS], fresh=True)).passes
    assert len(asked(kit)) == 4


async def test_a_check_waits_for_the_replica_holding_the_lease_and_takes_its_fits(db: Database):
    kit = PracticeKit(db)
    store = LiveCheckStore()
    async with db.transaction("orchestration") as uow:
        lease = await store.claim(uow, KEY, uow.now, uow.now + timedelta(seconds=30))
    assert lease is not None

    waiting = asyncio.create_task(checks(db, kit).check([OURS]))
    await asyncio.sleep(0.1)
    assert not waiting.done()
    meta = await kit.jira.create_metadata("MOCK", "Task")
    assert isinstance(meta, CreateMeta)
    async with db.transaction("orchestration") as uow:
        await store.save(uow, KEY, screen_of(meta), lease)
    assert (await waiting).passes
    assert len(asked(kit)) == 2


async def test_a_check_asks_jira_itself_when_the_lease_ends_or_its_wait_does(db: Database):
    kit = PracticeKit(db)
    store = LiveCheckStore()
    async with db.transaction("orchestration") as uow:
        assert await store.claim(uow, KEY, uow.now, uow.now + timedelta(milliseconds=200))
    assert (await checks(db, kit).check([OURS])).passes
    assert len(asked(kit)) == 2

    other = ReadingKey("writer", PRACTICE, "SUP", "Task")
    async with db.transaction("orchestration") as uow:
        assert await store.claim(uow, other, uow.now, uow.now + timedelta(minutes=5))
    line = JiraNewTicket(OURS.blocks, "writer", "SUP", "Task", "name", OURS.sends)
    short = Limits(ask_seconds=0.2, total_seconds=2.0, retry_wait_seconds=0.01, poll_seconds=0.01)

    async def system_key() -> JiraAccount | None:
        return None

    live = LiveChecks(db, JiraAccount(PRACTICE, kit.jira), system_key, None, limits=short)
    assert (await live.check([line])).readings == ((line, Fits()),)
    assert len(asked(kit)) == 4


async def test_the_readings_table_comes_and_goes_with_migration_0046_and_is_orchestrations(
    postgres: PostgresUrls,
):
    def present() -> bool:
        with psycopg.connect(postgres.owner, autocommit=True) as conn:
            row = conn.execute(
                "SELECT to_regclass('orchestration.live_check_readings') IS NOT NULL"
            ).fetchone()
            return bool(row and row[0])

    assert present()
    downgrade("orchestration", postgres.owner, "0045")
    assert not present()
    upgrade("orchestration", postgres.owner)
    assert present()
    with psycopg.connect(postgres.contexts.orchestration) as orchestration:
        orchestration.execute("SELECT count(*) FROM orchestration.live_check_readings")
        orchestration.rollback()
    with (
        psycopg.connect(postgres.contexts.builder) as builder,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        builder.execute("SELECT count(*) FROM orchestration.live_check_readings")
