"""The AI calls Langfuse recorded (ADR 0050), as the counts and sums its metrics API works out. It
is never asked for a prompt, an answer or a person."""

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Final, Literal

import httpx
from pydantic import BaseModel, BeforeValidator, Field, ValidationError

from platform_api.request_cause import OutsideClient

READ_SECONDS: Final = 10.0
LANGFUSE_STARTS: Final = datetime(2020, 1, 1, tzinfo=UTC)
"""Langfuse looks no further back than this for a list of observations."""
MOST_ROWS: Final = 1000
"""The most rows Langfuse's metrics API returns for one question."""
SHORTEST_SPAN: Final = timedelta(minutes=1)
A_MONTH: Final = timedelta(days=31)
JUDGE_ENVIRONMENT: Final = "langfuse-llm-as-a-judge"
"""Where Langfuse traces the judge's own calls (ADR 0050). Its other environments hold what a
person tries inside Langfuse, such as a prompt experiment."""
CACHE_WRITES_BY_AGE: Final = "cache_creation_ephemeral_"
"""A trace has the tokens Claude wrote to its cache twice: whole, and split by how long they are
kept, as kinds that start like this."""
COUNT: Final = {"measure": "count", "aggregation": "count"}
CALLS: Final = [
    COUNT,
    {"measure": "totalCost", "aggregation": "sum"},
    {"measure": "totalCost", "aggregation": "min"},
]
TOKENS: Final = [{"measure": "usageByType", "aggregation": "sum"}]


class LangfuseNotRead(Exception):
    """Langfuse didn't answer with the rows asked for. It names only the kind of failure."""


@dataclass(frozen=True)
class Tally:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: Decimal = Decimal(0)
    """US dollars, from list prices: every cost Langfuse worked out for these calls."""
    calls_without_cost: int = 0

    def __add__(self, other: Tally) -> Tally:
        return Tally(
            self.calls + other.calls,
            self.tokens_in + other.tokens_in,
            self.tokens_out + other.tokens_out,
            self.cost + other.cost,
            self.calls_without_cost + other.calls_without_cost,
        )


@dataclass(frozen=True)
class CallGroup:
    """The calls of one session to one model that share a trace name and an outcome."""

    trace: str | None
    session: str | None
    model: str | None
    failed: bool


type Filters = list[dict[str, str]]
type Asked = Mapping[str, object]
type Day = Annotated[date, BeforeValidator(lambda at: str(at)[:10])]
"""Langfuse may send a day with its midnight after it."""


class _DayRow(BaseModel):
    day: Day = Field(alias="time_dimension")
    calls: int = Field(alias="count_count")


class _GroupRow(BaseModel):
    trace: str | None = Field(default=None, alias="traceName")
    session: str | None = Field(default=None, alias="sessionId")
    model: str | None = Field(default=None, alias="providedModelName")
    level: str | None = None

    @property
    def group(self) -> CallGroup:
        return CallGroup(self.trace, self.session, self.model, self.level == "ERROR")


class _CallsRow(_GroupRow):
    calls: int = Field(alias="count_count")
    cost: Decimal | None = Field(default=None, alias="sum_totalCost")
    least_cost: Decimal | None = Field(default=None, alias="min_totalCost")

    @property
    def tally(self) -> Tally:
        # Langfuse gives a call it has no price for a cost of 0, and can't say which calls of a
        # group those are, so when the cheapest cost nothing the whole group counts as not known.
        return Tally(
            calls=self.calls,
            cost=self.cost or Decimal(0),
            calls_without_cost=0 if self.least_cost else self.calls,
        )


class _TokensRow(_GroupRow):
    kind: str = Field(alias="usageType")
    tokens: int = Field(alias="sum_usageByType")

    @property
    def tally(self) -> Tally:
        if self.kind.startswith(CACHE_WRITES_BY_AGE):
            return Tally()
        return Tally(
            tokens_in=self.tokens if "input" in self.kind else 0,
            tokens_out=self.tokens if "output" in self.kind else 0,
        )


class _Answer[Row](BaseModel):
    data: list[Row]


class LangfuseCalls:
    def __init__(
        self,
        base_url: str,
        public_key: str,
        secret_key: str,
        environment: str | None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._url = f"{base_url}/api/public/v2/metrics"
        self._auth = httpx.BasicAuth(public_key, secret_key)
        self._ours = [
            GENERATIONS,
            _where("environment", "does not contain", "langfuse")
            if environment is None
            else _where("environment", "=", environment),
        ]
        self._judges = [GENERATIONS, _where("environment", "=", JUDGE_ENVIRONMENT)]
        self._client = client or OutsideClient(timeout=READ_SECONDS)

    async def close(self) -> None:
        await self._client.aclose()

    async def first_day(self, start: datetime, end: datetime) -> datetime | None:
        """When the UTC day of the platform's first call from `start` until `end` began."""
        return await self._first(self._ours, start, end, "day")

    async def first_call(self, end: datetime) -> datetime | None:
        """When the UTC day of the first call before `end` began, the judge's calls included."""
        firsts: list[datetime] = []
        for filters in (self._ours, self._judges):
            # By month first: a question by day for every year would be more rows than it returns.
            month = await self._first(filters, LANGFUSE_STARTS, end, "month")
            if month is not None:
                day = await self._first(filters, month, min(end, month + A_MONTH), "day")
                firsts.append(day or month)
        return min(firsts, default=None)

    async def _first(
        self,
        filters: Filters,
        start: datetime,
        end: datetime,
        granularity: Literal["day", "month"],
    ) -> datetime | None:
        asked = {"metrics": [COUNT], "timeDimension": {"granularity": granularity}}
        rows = await self._rows(_Answer[_DayRow], filters, start, end, asked)
        # Langfuse sends a row for each day or month, and one with no calls counts 0.
        days = [row.day for row in rows if row.calls]
        return datetime.combine(min(days), datetime.min.time(), UTC) if days else None

    async def ours(self, start: datetime, end: datetime) -> dict[CallGroup, Tally]:
        """Every call the platform made from `start` until `end`."""
        return await self._tallies(self._ours, start, end)

    async def judges(self, start: datetime, end: datetime) -> dict[CallGroup, Tally]:
        """Every call Langfuse's judge made from `start` until `end` to score our answers."""
        return await self._tallies(self._judges, start, end)

    async def _tallies(
        self, filters: Filters, start: datetime, end: datetime
    ) -> dict[CallGroup, Tally]:
        calls, tokens = await asyncio.gather(
            self._every_row(_Answer[_CallsRow], filters, start, end, _top(CALLS, "count_count")),
            self._every_row(
                _Answer[_TokensRow],
                filters,
                start,
                end,
                _top(TOKENS, "sum_usageByType", "usageType"),
            ),
        )
        tallies: dict[CallGroup, Tally] = {}
        for row in calls:
            tallies[row.group] = tallies.get(row.group, Tally()) + row.tally
        for row in tokens:
            # A call Langfuse stored between the two answers waits for the next read.
            if row.group in tallies:
                tallies[row.group] += row.tally
        return tallies

    async def _every_row[Row: BaseModel](
        self,
        answer: type[_Answer[Row]],
        filters: Filters,
        start: datetime,
        end: datetime,
        asked: Asked,
    ) -> list[Row]:
        """A full page may have left some rows out, so the span is then read in two halves."""
        rows = await self._rows(answer, filters, start, end, asked)
        if len(rows) < MOST_ROWS:
            return rows
        if end - start < SHORTEST_SPAN:
            raise LangfuseNotRead("more rows than it returns")
        middle = start + (end - start) / 2
        return [
            *await self._every_row(answer, filters, start, middle, asked),
            *await self._every_row(answer, filters, middle, end, asked),
        ]

    async def _rows[Row: BaseModel](
        self,
        answer: type[_Answer[Row]],
        filters: Filters,
        start: datetime,
        end: datetime,
        asked: Asked,
    ) -> list[Row]:
        query = {
            "view": "observations",
            "filters": filters,
            "fromTimestamp": stamp(start),
            # Langfuse counts a call made at the very end of the range too.
            "toTimestamp": stamp(end - timedelta(milliseconds=1)),
            "config": {"row_limit": MOST_ROWS},
            **asked,
        }
        try:
            response = await self._client.get(
                self._url, params={"query": json.dumps(query)}, auth=self._auth
            )
        except httpx.HTTPError as error:
            raise LangfuseNotRead(type(error).__name__) from None
        if response.status_code != 200:
            raise LangfuseNotRead(str(response.status_code))
        try:
            return answer.model_validate_json(response.content).data
        except ValidationError:
            raise LangfuseNotRead("an answer not in the shape its docs promise") from None


def _where(column: str, operator: str, value: str) -> dict[str, str]:
    return {"column": column, "operator": operator, "value": value, "type": "string"}


GENERATIONS: Final = _where("type", "=", "GENERATION")


def _top(metrics: list[dict[str, str]], by: str, *also: str) -> Asked:
    """Langfuse groups by session only for a "top" question, with an order and a limit."""
    return {
        "dimensions": [
            {"field": name}
            for name in ("traceName", "sessionId", "providedModelName", "level", *also)
        ],
        "metrics": metrics,
        "orderBy": [{"field": by, "direction": "desc"}],
    }


def stamp(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
