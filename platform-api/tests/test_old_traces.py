import asyncio
import logging
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import psycopg
import pytest

from platform_api.db import Database
from platform_api.monitoring import AiUsage, MonthUsage, OldTraces, SavedDays, SavedMonth, Tally
from platform_api.readiness import ReadinessCheck, readiness_of
from platform_api.settings import LangfuseSettings, settings_from_env
from platform_api.wiring import old_traces_for
from tests.conftest import PostgresUrls
from tests.fake_langfuse import BASE_URL, JUDGE, PUBLIC_KEY, SECRET_KEY, Call, FakeLangfuse
from tests.support import LOCAL_ENV, MovingClock
from tests.test_ai_usage import LEAVERS, RELEASES, RUNS, SINGAPORE, chat, judged, step

pytestmark = pytest.mark.anyio

NOW = datetime(2027, 1, 20, 4, tzinfo=UTC)
BORDER = datetime(2026, 11, 21, tzinfo=SINGAPORE)
"""60 days before NOW, where the day starts for the team."""
OCT, NOV = date(2026, 10, 1), date(2026, 11, 1)


def november(day: int, hour: int = 4) -> datetime:
    return datetime(2026, 11, day, hour, tzinfo=UTC)


def a_team_s_calls() -> list[Call]:
    return [
        step(november(2), "run_1", cost="0.02"),
        step(november(9), "run_2", cost="0.0300001"),
        step(november(9), "run_9", cost="0.40"),
        step(november(10), "run_gone", cost="0.01"),
        chat(november(10), cost="0.015"),
        judged(november(11), cost="0.2"),
        step(november(12), "run_1", model="no-price", cost="0"),
        step(november(12), "run_1", cost="0", level="ERROR"),
        step(november(25), "run_1", cost="0.05"),
        chat(november(26), cost="0.015"),
    ]


class Platform:
    def __init__(self, db: Database, calls: list[Call]) -> None:
        self.clock = MovingClock(NOW)
        db._clock = self.clock  # pyright: ignore[reportPrivateUsage]
        self.db = db
        self.langfuse = FakeLangfuse(calls)
        self.stop = asyncio.Event()

    def cleaner(self) -> OldTraces:
        """One copy of platform-api."""
        langfuse, saved = self.langfuse, SavedDays(self.db)
        return OldTraces(
            self.db,
            langfuse.reader("default"),
            langfuse.traces(),
            RUNS,
            saved,
            SINGAPORE,
            self.clock,
        )

    async def clean(self) -> bool:
        return await self.cleaner().clean_if_due(self.stop)

    async def usage(self, month: date = NOV) -> MonthUsage:
        usage = AiUsage(
            self.langfuse.reader("default"), SavedDays(self.db), RUNS, SINGAPORE, MovingClock(NOW)
        )
        read = await usage.month(month)
        assert isinstance(read, MonthUsage), read
        return read

    async def check(self, environment: str | None = "default") -> ReadinessCheck:
        langfuse = LangfuseSettings(BASE_URL, PUBLIC_KEY, SECRET_KEY, environment)
        ready = await readiness_of(self.db, True, langfuse=langfuse)
        (check,) = [check for check in ready.checks if check.name == "old_traces"]
        assert not check.counts_for_ready
        return check

    async def healthy(self) -> bool:
        return (await self.check()).ok

    @property
    def left(self) -> set[str]:
        return {call.trace_id for call in self.langfuse.calls}


async def test_old_traces_go_and_the_page_says_the_same_as_before(
    db: Database, caplog: pytest.LogCaptureFixture
):
    calls = a_team_s_calls()
    platform = Platform(db, calls)
    before = await platform.usage()
    assert before.models_without_price == ("no-price",)
    assert before.failed_without_cost == 1

    with caplog.at_level(logging.INFO):
        assert await platform.clean()

    judges = {call.trace_id for call in calls if call.environment == JUDGE}
    assert platform.left == {call.trace_id for call in calls if call.at >= BORDER} | judges
    assert len(platform.left) == 3
    assert await platform.usage() == before
    assert "asked Langfuse to delete 7 traces" in caplog.text
    # app.py keeps httpx's own lines, which hold each address, out of the platform's log.
    said = " ".join(r.getMessage() for r in caplog.records if r.name.startswith("platform_api"))
    assert not any(call.trace_id in said for call in calls)
    assert await platform.healthy()


async def test_a_month_that_is_gone_is_read_without_langfuse(db: Database):
    platform = Platform(db, [step(datetime(2026, 10, 5, 4, tzinfo=UTC), "run_9")])
    before = await platform.usage(OCT)
    await platform.clean()
    assert platform.left == set()
    platform.langfuse.status = 503
    after = await platform.usage(OCT)
    assert after == before
    assert [line.workflow for line in after.workflows] == [LEAVERS]


async def test_a_price_added_later_does_not_change_a_saved_day(db: Database):
    platform = Platform(db, [step(november(3), "run_1", model="no-price", cost="0")])
    platform.langfuse.deletes_late = True
    await platform.clean()
    platform.langfuse.calls = [replace(call, cost="9") for call in platform.langfuse.calls]
    usage = await platform.usage()
    assert usage.total == Tally(1, 1000, 100, Decimal(0), 1)
    assert usage.models_without_price == ("no-price",)


async def test_a_trace_that_goes_on_past_the_border_waits_a_day_and_counts_once(db: Database):
    across = [
        step(BORDER - timedelta(minutes=1), "run_1", cost="0.1", trace_id="across"),
        step(BORDER + timedelta(minutes=1), "run_1", cost="0.2", trace_id="across"),
    ]
    platform = Platform(db, across)
    before = await platform.usage()
    await platform.clean()
    assert platform.langfuse.deletes == []
    assert await platform.usage() == before
    platform.clock.now += timedelta(days=1)
    assert await platform.clean()
    assert platform.left == set()
    assert await platform.usage() == before


async def test_a_part_that_only_wraps_calls_goes_too(db: Database):
    platform = Platform(db, [Call(november(3), "agent-run", "run_1", type="SPAN")])
    assert await platform.clean()
    assert platform.left == set()


@pytest.mark.parametrize("ignores_filters", [False, True])
async def test_traces_of_another_environment_stay_and_are_counted(
    db: Database, caplog: pytest.LogCaptureFixture, ignores_filters: bool
):
    ours = step(november(3), "run_1")
    theirs = [
        step(november(3), "run_1", environment="azure-dev", trace_id="theirs"),
        step(november(4), "run_1", environment="azure-dev", trace_id="theirs"),
        judged(november(5), trace_id="judges"),
        # A part of ours does not make the trace ours.
        step(november(6), "run_1", trace_id="both"),
        step(november(6), "run_1", environment="azure-dev", trace_id="both"),
    ]
    platform = Platform(db, [ours, *theirs])
    platform.langfuse.ignores_filters = ignores_filters
    with caplog.at_level(logging.INFO):
        assert await platform.clean()
    assert platform.langfuse.deletes == [[ours.trace_id]]
    assert platform.left == {"theirs", "judges", "both"}
    stays = "3 older traces of other environments in this Langfuse project stay"
    assert stays in caplog.text
    check = await platform.check()
    assert check.ok and stays in check.detail
    platform.clock.now += timedelta(days=1)
    assert await platform.clean(), "what stays on purpose is no trace Langfuse failed to delete"


@pytest.mark.parametrize("environment", [None, "", "  "])
async def test_without_an_environment_nothing_goes_and_the_check_says_why(
    db: Database, environment: str | None
):
    env = {"LANGFUSE_BASE_URL": BASE_URL, "LANGFUSE_PUBLIC_KEY": PUBLIC_KEY}
    env |= {"LANGFUSE_SECRET_KEY": SECRET_KEY}
    if environment is not None:
        env["LANGFUSE_TRACING_ENVIRONMENT"] = environment
    settings = settings_from_env({**LOCAL_ENV, **env})
    assert old_traces_for(settings, db, RUNS) is None
    platform = Platform(db, [step(november(3), "run_1")])
    assert await platform.clean()
    check = await platform.check(
        None if settings.langfuse is None else settings.langfuse.environment
    )
    assert not check.ok
    assert "LANGFUSE_TRACING_ENVIRONMENT is not set" in check.detail


async def test_only_the_first_copy_works_and_only_once_a_day(db: Database):
    platform = Platform(db, a_team_s_calls())
    assert sorted(await asyncio.gather(*(platform.clean() for _ in range(3)))) == [
        False,
        False,
        True,
    ]
    asked = len(platform.langfuse.seen)
    platform.clock.now += timedelta(hours=23)
    assert not await platform.clean()
    assert len(platform.langfuse.seen) == asked
    platform.clock.now += timedelta(hours=1)
    assert await platform.clean()


async def test_nothing_goes_when_langfuse_gives_two_totals_for_a_day(db: Database):
    platform = Platform(db, a_team_s_calls())

    def one_more(request: httpx.Request) -> None:
        platform.langfuse.calls.append(step(november(2), "run_1"))

    platform.langfuse.on_request = one_more
    assert not await platform.clean()
    assert platform.langfuse.deletes == []
    assert (await SavedDays(db).until()) is None
    assert not await platform.healthy()


async def test_nothing_goes_when_the_totals_are_not_kept_as_given(
    db: Database, postgres: PostgresUrls
):
    platform = Platform(db, a_team_s_calls())
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("""
            CREATE FUNCTION monitoring.lose_a_cent() RETURNS trigger LANGUAGE plpgsql AS
            'BEGIN NEW.cost_usd := NEW.cost_usd - 0.01; RETURN NEW; END';
            CREATE TRIGGER lose BEFORE INSERT ON monitoring.ai_usage_lines
            FOR EACH ROW EXECUTE FUNCTION monitoring.lose_a_cent();
        """)
        try:
            assert not await platform.clean()
        finally:
            conn.execute("DROP FUNCTION monitoring.lose_a_cent CASCADE")
    assert platform.langfuse.deletes == []
    assert (await SavedDays(db).until()) is None


@pytest.mark.parametrize("at_request", [1, 3, 4, 9, 40, 85, 130, *range(154, 166)])
async def test_a_crash_anywhere_loses_no_call_and_counts_none_twice(db: Database, at_request: int):
    platform = Platform(db, a_team_s_calls())
    before = await platform.usage()
    start = len(platform.langfuse.seen)

    def crash(request: httpx.Request) -> None:
        if len(platform.langfuse.seen) - start == at_request:
            raise RuntimeError("the process died")

    platform.langfuse.on_request = crash
    with pytest.raises(RuntimeError):
        await platform.clean()
    platform.langfuse.on_request = lambda _: None
    assert await platform.usage() == before
    platform.clock.now += timedelta(days=1)
    assert await platform.clean()
    assert await platform.usage() == before
    assert len(platform.left) == 3


async def test_langfuse_away_is_tried_again_the_next_day(
    db: Database, caplog: pytest.LogCaptureFixture
):
    platform = Platform(db, a_team_s_calls())
    assert not await platform.healthy()
    assert await platform.clean()
    platform.langfuse.status = 503
    platform.clock.now += timedelta(days=1)
    assert not await platform.clean()
    assert "old traces stay until tomorrow's try: 503" in caplog.text
    assert await platform.healthy()
    platform.clock.now += timedelta(hours=3)
    assert not await platform.healthy()
    platform.langfuse.status = 200
    platform.clock.now += timedelta(hours=21)
    assert await platform.clean()
    assert await platform.healthy()


async def test_traces_langfuse_never_deletes_fail_the_check(
    db: Database, caplog: pytest.LogCaptureFixture
):
    platform = Platform(db, a_team_s_calls())
    platform.langfuse.deletes_late = True
    assert await platform.clean()
    platform.clock.now += timedelta(days=1)
    assert not await platform.clean()
    assert "Langfuse still has traces" in caplog.text
    assert len(platform.langfuse.deletes) == 8, "each run asks for the old traces again"


async def test_a_stop_in_the_middle_goes_on_at_the_next_start(db: Database):
    platform = Platform(db, a_team_s_calls())
    platform.langfuse.on_request = lambda _: platform.stop.set()
    assert not await platform.clean()
    assert platform.langfuse.deletes == []
    platform.langfuse.on_request = lambda _: None
    platform.stop.clear()
    assert await platform.clean()


async def test_the_page_reads_again_when_the_border_moved_while_it_read(db: Database):
    platform = Platform(db, a_team_s_calls())
    before = await platform.usage()

    class MovesOnce(SavedDays):
        moved = False

        async def month(self, month: date, next_month: date, since: date) -> SavedMonth:
            read = await super().month(month, next_month, since)
            if not self.moved:
                self.moved = True
                await platform.clean()
            return read

    usage = AiUsage(
        platform.langfuse.reader("default"), MovesOnce(db), RUNS, SINGAPORE, MovingClock(NOW)
    )
    assert await usage.month(NOV) == before


async def test_without_langfuse_there_is_no_such_check(db: Database):
    ready = await readiness_of(db, True)
    assert "old_traces" not in {check.name for check in ready.checks}


async def test_no_saved_day_may_be_changed_or_taken_away(db: Database):
    platform = Platform(db, [step(november(3), "run_1")])
    await platform.clean()
    assert (await platform.usage()).workflows[0].workflow == RELEASES
    for change in (
        "UPDATE monitoring.ai_usage_lines SET calls = 9",
        "DELETE FROM monitoring.ai_usage_lines",
        "DELETE FROM monitoring.ai_usage_days",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with db.transaction("monitoring") as uow:
                await uow.conn.execute(change)
