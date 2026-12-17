import asyncio
import logging
from collections.abc import Collection, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from platform_api.monitoring import (
    AiUsage,
    MonthNotOffered,
    MonthUsage,
    NotCounted,
    RanWorkflow,
    SavedMonth,
    Tally,
    UsageNotRead,
)
from platform_api.shared import RunId, UseCaseId
from tests.fake_langfuse import JUDGE, NO_TOKENS, PUBLIC_KEY, SECRET_KEY, Call, FakeLangfuse
from tests.support import MovingClock

pytestmark = pytest.mark.anyio

SINGAPORE = ZoneInfo("Asia/Singapore")
NOW = datetime(2026, 12, 17, 4, 0, tzinfo=UTC)
NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)
UNPRICED = "azure_ai/claude-haiku-5-5"

RELEASES = RanWorkflow(UseCaseId("uc_releases"), "LangGraph release check", deleted=False)
LEAVERS = RanWorkflow(UseCaseId("uc_leavers"), "Leavers report", deleted=True)


class Runs:
    """The platform's own runs, by id."""

    def __init__(self, runs: Mapping[str, RanWorkflow]) -> None:
        self.runs = runs
        self.error: Exception | None = None

    async def workflows_of(self, run_ids: Collection[RunId]) -> Mapping[RunId, RanWorkflow]:
        if self.error is not None:
            raise self.error
        return {run_id: self.runs[run_id] for run_id in run_ids if run_id in self.runs}

    async def workflows_called(
        self, use_case_ids: Collection[UseCaseId]
    ) -> Mapping[UseCaseId, RanWorkflow]:
        return {w.use_case_id: w for w in self.runs.values() if w.use_case_id in use_case_ids}

    async def use_cases_of(self, run_ids: Collection[RunId]) -> Mapping[RunId, UseCaseId]:
        return {run: w.use_case_id for run, w in (await self.workflows_of(run_ids)).items()}


class NothingSaved:
    """No trace is old enough to go."""

    async def until(self) -> datetime | None:
        return None

    async def month(self, month: date, next_month: date, since: date) -> SavedMonth:
        return SavedMonth(None, None, {})


RUNS = Runs({"run_1": RELEASES, "run_2": RELEASES, "run_9": LEAVERS})


def at(day: int, hour: int = 4, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, tzinfo=UTC)


def chat(when: datetime, **kwargs: object) -> Call:
    return Call(when, "planner-turn", "chat_1", **kwargs)  # type: ignore[arg-type]


def judged(when: datetime, **kwargs: object) -> Call:
    """One of the judge's own calls, as Langfuse traces it."""
    return Call(when, "Execute evaluator: judge_useful", None, environment=JUDGE, **kwargs)  # type: ignore[arg-type]


def step(when: datetime, run_id: str, **kwargs: object) -> Call:
    return Call(when, "agent-run", run_id, **kwargs)  # type: ignore[arg-type]


def usage_of(
    langfuse: FakeLangfuse,
    clock: MovingClock | None = None,
    environment: str | None = None,
    runs: Runs = RUNS,
) -> AiUsage:
    return AiUsage(
        langfuse.reader(environment), NothingSaved(), runs, SINGAPORE, clock or MovingClock(NOW)
    )


async def counted(langfuse: FakeLangfuse, month: date | None = DEC) -> MonthUsage:
    read = await usage_of(langfuse).month(month)
    assert isinstance(read, MonthUsage), read
    return read


async def test_every_call_is_on_one_line_and_the_total_is_the_sum_of_the_lines():
    month = await counted(
        FakeLangfuse(
            [
                step(at(2), "run_1", cost="0.02"),
                step(at(3), "run_2", cost="0.03"),
                step(at(3), "run_9", cost="0.40"),
                chat(at(4), cost="0.015"),
                chat(at(5), cost="0.015"),
                step(at(6), "run_gone", cost="0.01"),
                Call(at(6), "someone-else", None, cost="0.005"),
            ]
        )
    )
    assert [(line.workflow, line.tally) for line in month.workflows] == [
        (LEAVERS, Tally(1, 1000, 100, Decimal("0.4"), 0)),
        (RELEASES, Tally(2, 2000, 200, Decimal("0.05"), 0)),
    ], "the dearest first"
    assert month.planner_chat == Tally(2, 2000, 200, Decimal("0.03"), 0)
    assert month.untied == Tally(2, 2000, 200, Decimal("0.015"), 0)
    assert month.total == Tally(7, 7000, 700, Decimal("0.495"), 0)


async def test_a_fix_counts_for_the_workflow_whose_run_it_mends():
    month = await counted(
        FakeLangfuse(
            [
                step(at(2), "run_1", cost="0.02"),
                Call(at(3), "fix", "run_1", cost="0.30"),
                Call(at(3), "fix", "run_gone", cost="0.10"),
            ]
        )
    )
    assert [(line.workflow, line.tally) for line in month.workflows] == [
        (RELEASES, Tally(2, 2000, 200, Decimal("0.32"), 0))
    ]
    assert month.untied == Tally(1, 1000, 100, Decimal("0.1"), 0)
    assert month.total == Tally(3, 3000, 300, Decimal("0.42"), 0)


@pytest.mark.parametrize(
    ("trace", "session"),
    [
        ("workflow-draft", None),
        ("refinement", "draft_1"),
        ("a-job-added-next-year", None),
        ("a-job-added-next-year", "run_1"),
        (None, None),
    ],
)
async def test_calls_the_page_does_not_know_still_show_and_count_in_the_total(
    trace: str | None, session: str | None
):
    month = await counted(
        FakeLangfuse([step(at(2), "run_1", cost="0.02"), Call(at(3), trace, session, cost="0.30")])
    )
    assert month.untied == Tally(1, 1000, 100, Decimal("0.3"), 0)
    assert month.total == Tally(2, 2000, 200, Decimal("0.32"), 0)


async def test_calls_langfuse_gave_no_cost_are_counted_as_not_known_and_their_model_is_named():
    month = await counted(
        FakeLangfuse(
            [
                step(at(2), "run_1", cost="0.02"),
                step(at(2), "run_2", model=UNPRICED, cost="0"),
                step(at(2), "run_2", model=UNPRICED, cost="0"),
                chat(at(4), level="ERROR", cost="0", tokens=NO_TOKENS),
            ]
        )
    )
    assert month.workflows[0].tally == Tally(3, 3000, 300, Decimal("0.02"), 2)
    assert month.planner_chat == Tally(1, 0, 0, Decimal(0), 1)
    assert month.total.calls_without_cost == 3
    assert month.models_without_price == ("azure_ai/claude-haiku-5-5",)
    assert month.failed_without_cost == 1


async def test_a_call_that_used_no_tokens_does_not_blame_its_models_price():
    month = await counted(FakeLangfuse([chat(at(4)), chat(at(4), cost="0", tokens=NO_TOKENS)]))
    assert month.total.calls_without_cost == 2
    assert month.models_without_price == ()


async def test_a_run_whose_model_got_its_price_midway_keeps_every_cost_langfuse_worked_out():
    month = await counted(
        FakeLangfuse(
            [
                step(at(4, 2), "run_1", cost="0"),
                step(at(4, 3), "run_1", cost="0.02"),
                step(at(5), "run_2", cost="0.02"),
            ]
        )
    )
    assert month.total == Tally(3, 3000, 300, Decimal("0.04"), 2)


async def test_the_judges_calls_have_a_line_of_their_own_in_the_total():
    """ADR 0050 expects the judge to cost about as much as the Planner's own answers."""
    month = await counted(
        FakeLangfuse(
            [
                chat(at(4), cost="0.015"),
                judged(at(4), model="claude-opus-5-5", cost="0.025"),
                judged(at(5), model="azure_ai/claude-opus-5-5", cost="0"),
            ]
        )
    )
    assert month.planner_chat == Tally(1, 1000, 100, Decimal("0.015"), 0)
    assert month.judge == Tally(2, 2000, 200, Decimal("0.025"), 1)
    assert month.untied is None
    assert month.total == Tally(3, 3000, 300, Decimal("0.04"), 1)
    assert month.models_without_price == ("azure_ai/claude-opus-5-5",)


WROTE_TO_THE_CACHE = {
    "input": 300,
    "output": 100,
    "cache_read_input_tokens": 700,
    "cache_creation_input_tokens": 5000,
    "cache_creation_ephemeral_5m_input_tokens": 5000,
    "cache_creation_ephemeral_1h_input_tokens": 0,
    "total": 11_100,
}
"""The kinds of tokens on a trace of Claude's answer, from the Langfuse Python SDK 5.2.0."""


async def test_tokens_written_to_claudes_cache_count_once():
    month = await counted(
        FakeLangfuse(
            [
                step(at(2), "run_1", tokens=WROTE_TO_THE_CACHE),
                step(at(3), "run_1", tokens=WROTE_TO_THE_CACHE),
                chat(at(4), tokens={"input": 80, "input_cached_tokens": 20, "output": 7}),
            ]
        )
    )
    assert (month.workflows[0].tally.tokens_in, month.workflows[0].tally.tokens_out) == (
        12_000,
        200,
    )
    assert month.planner_chat is not None
    assert (month.planner_chat.tokens_in, month.planner_chat.tokens_out) == (100, 7)
    assert (month.total.tokens_in, month.total.tokens_out) == (12_100, 207)


async def test_a_month_runs_from_midnight_to_midnight_in_the_teams_time_zone():
    last_of_november = datetime(2026, 11, 30, 15, 59, 59, 999000, tzinfo=UTC)
    first_of_december = datetime(2026, 11, 30, 16, tzinfo=UTC)
    langfuse = FakeLangfuse([chat(last_of_november), chat(first_of_december)])
    assert (await counted(langfuse, NOV)).total.calls == 1
    assert (await counted(langfuse, DEC)).total.calls == 1


async def test_this_month_is_still_going_and_the_default():
    langfuse = FakeLangfuse([chat(at(20, month=11)), chat(at(4))])
    this = await counted(langfuse, None)
    assert (this.month, this.so_far) == (DEC, True)
    last = await counted(langfuse, NOV)
    assert (last.month, last.so_far) == (NOV, False)


async def test_the_months_to_pick_go_back_to_the_first_call_langfuse_has():
    langfuse = FakeLangfuse([chat(at(14, month=10)), chat(at(4))])
    month = await counted(langfuse)
    assert month.months == (DEC, NOV, date(2026, 10, 1))
    assert (await counted(FakeLangfuse())).months == (DEC,)


@pytest.mark.parametrize(
    "month", [date(2025, 11, 1), date(2000, 1, 1), date(2027, 1, 1), date(2099, 12, 1)]
)
async def test_a_month_no_one_can_pick_is_refused_and_langfuse_is_not_asked(month: date):
    langfuse = FakeLangfuse([chat(at(4))])
    assert await usage_of(langfuse).month(month) == MonthNotOffered()
    assert langfuse.seen == []
    assert (
        await AiUsage(None, NothingSaved(), RUNS, SINGAPORE, MovingClock(NOW)).month(month)
        == MonthNotOffered()
    )


async def test_a_year_back_is_the_oldest_month_to_pick():
    year_back = date(2025, 12, 1)
    langfuse = FakeLangfuse([chat(datetime(2025, month, 20, tzinfo=UTC)) for month in (11, 12)])
    assert (await counted(langfuse)).months[-1] == year_back
    assert (await counted(langfuse, year_back)).month == year_back


@pytest.mark.parametrize(
    ("first", "month", "said"),
    [
        pytest.param(at(14, month=11), NOV, date(2026, 11, 14), id="part of the month"),
        pytest.param(at(14, month=11), DEC, None, id="a later month is whole"),
        pytest.param(at(1, month=11), NOV, None, id="from its first day"),
        pytest.param(at(4), NOV, date(2026, 12, 4), id="nothing yet that month"),
    ],
)
async def test_a_month_that_began_before_the_first_call_says_which_day_the_numbers_start(
    first: datetime, month: date, said: date | None
):
    assert (await counted(FakeLangfuse([chat(first)]), month)).no_calls_before == said


async def test_a_month_with_no_calls_is_empty_and_not_an_error():
    month = await counted(FakeLangfuse())
    assert month.workflows == ()
    assert (month.planner_chat, month.judge, month.untied) == (None, None, None)
    assert month.total == Tally()


async def test_a_month_with_more_runs_than_one_answer_holds_drops_none(
    monkeypatch: pytest.MonkeyPatch,
):
    runs = {f"run_{n}": RELEASES for n in range(60)}
    monkeypatch.setattr("platform_api.monitoring.langfuse_calls.MOST_ROWS", 20)
    langfuse = FakeLangfuse([step(at(1 + n % 16, n % 24), id) for n, id in enumerate(runs)])
    read = await usage_of(langfuse, runs=Runs(runs)).month(DEC)
    assert isinstance(read, MonthUsage)
    assert read.workflows[0].tally.calls == 60 and read.untied is None


async def test_only_model_calls_of_this_environment_and_the_judges_count():
    langfuse = FakeLangfuse(
        [
            chat(at(4), environment="dev"),
            chat(at(4), environment="other"),
            chat(at(4), environment="langfuse-prompt-experiment"),
            chat(at(4), environment="dev", type="SPAN"),
            judged(at(4)),
            judged(at(4), type="SPAN"),
        ]
    )
    read = await usage_of(langfuse, environment="dev").month(DEC)
    assert isinstance(read, MonthUsage)
    assert read.judge is not None and read.judge.calls == 1
    assert read.total.calls == 2


async def test_with_no_environment_named_a_test_someone_runs_inside_langfuse_does_not_count():
    """On Azure the agent runtime names its environment and platform-api doesn't."""
    langfuse = FakeLangfuse(
        [
            chat(at(4), environment="azure-dev"),
            chat(at(4), environment="default"),
            chat(at(4), environment="langfuse-prompt-experiment"),
            judged(at(4)),
        ]
    )
    month = await counted(langfuse)
    assert month.planner_chat is not None and month.planner_chat.calls == 2
    assert month.total.calls == 3


async def test_langfuse_is_asked_for_no_text_and_no_person():
    langfuse = FakeLangfuse([step(at(2), "run_1")])
    await counted(langfuse)
    named = {
        one.get("field") or one.get("measure") or one.get("column")
        for query in langfuse.queries
        for part in ("dimensions", "metrics", "filters")
        for one in query.get(part, [])
    }
    assert named <= {
        "traceName",
        "sessionId",
        "providedModelName",
        "level",
        "type",
        "environment",
        "count",
        "usageType",
        "usageByType",
        "totalCost",
    }


async def test_with_langfuse_off_nothing_is_counted_and_it_says_so():
    usage = AiUsage(None, NothingSaved(), RUNS, SINGAPORE, MovingClock(NOW))
    assert await usage.month(DEC) == NotCounted()


@pytest.mark.parametrize(
    ("langfuse", "logged"),
    [
        pytest.param(FakeLangfuse(status=500), "500", id="server error"),
        pytest.param(FakeLangfuse(status=401), "401", id="wrong keys"),
        pytest.param(FakeLangfuse(error=httpx.ConnectError("refused")), "ConnectError", id="down"),
        pytest.param(FakeLangfuse(answer={"rows": []}), "not in the shape", id="another shape"),
        pytest.param(FakeLangfuse(answer=[]), "not in the shape", id="no object"),
        pytest.param(
            FakeLangfuse(answer={"data": [{"time_dimension": "soon", "count_count": 1}]}),
            "not in the shape",
            id="a day that is no day",
        ),
    ],
)
async def test_when_langfuse_does_not_answer_it_says_so_and_logs_the_kind_and_no_key(
    langfuse: FakeLangfuse, logged: str, caplog: pytest.LogCaptureFixture
):
    with caplog.at_level(logging.DEBUG):
        assert await usage_of(langfuse).month(DEC) == UsageNotRead()
    assert logged in caplog.text
    assert PUBLIC_KEY not in caplog.text and SECRET_KEY not in caplog.text


async def test_a_langfuse_that_never_answers_is_given_up_on(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("platform_api.monitoring.ai_usage.READ_SECONDS", 0.05)
    langfuse = FakeLangfuse(waits=asyncio.Event())
    assert await usage_of(langfuse).month(DEC) == UsageNotRead()


async def test_a_month_is_read_once_a_minute_however_many_ask():
    langfuse, clock = FakeLangfuse([chat(at(4))], waits=asyncio.Event()), MovingClock(NOW)
    usage = usage_of(langfuse, clock)
    asking = [asyncio.create_task(usage.month(DEC)) for _ in range(5)]
    await asyncio.sleep(0)
    assert langfuse.waits is not None
    langfuse.waits.set()
    assert len({id(read) for read in await asyncio.gather(*asking)}) == 1
    once = len(langfuse.seen)
    await usage.month(DEC)
    assert len(langfuse.seen) == once
    clock.now += timedelta(seconds=61)
    await usage.month(DEC)
    assert len(langfuse.seen) == 2 * once


async def test_one_person_leaving_the_page_does_not_stop_the_read_for_another():
    langfuse = FakeLangfuse([chat(at(4))], waits=asyncio.Event())
    usage = usage_of(langfuse)
    leaving, staying = (asyncio.create_task(usage.month(DEC)) for _ in range(2))
    await asyncio.sleep(0)
    leaving.cancel()
    assert langfuse.waits is not None
    langfuse.waits.set()
    assert isinstance(await staying, MonthUsage)


async def test_a_failed_read_is_never_kept_so_trying_again_reads_again():
    langfuse = FakeLangfuse([chat(at(4))], status=503)
    usage = usage_of(langfuse)
    assert await usage.month(DEC) == UsageNotRead()
    langfuse.status = 200
    assert isinstance(await usage.month(DEC), MonthUsage)


async def test_a_fault_of_the_platforms_own_is_not_blamed_on_langfuse():
    runs = Runs({})
    runs.error = RuntimeError("the database is down")
    usage = usage_of(FakeLangfuse([step(at(2), "run_1")]), runs=runs)
    with pytest.raises(RuntimeError):
        await usage.month(DEC)
