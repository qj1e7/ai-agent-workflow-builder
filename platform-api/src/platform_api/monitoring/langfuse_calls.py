"""The AI calls Langfuse recorded (ADR 0050), as the counts and sums its metrics API works out. It
is never asked for a prompt, an answer or a person."""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Final

import httpx
from pydantic import BaseModel, BeforeValidator, Field, ValidationError

READ_SECONDS: Final = 10.0
MOST_ROWS: Final = 1000
"""The most rows Langfuse's metrics API returns for one question."""
SHORTEST_SPAN: Final = timedelta(minutes=1)
COUNT: Final = {"measure": "count", "aggregation": "count"}
SUMS: Final = [
    COUNT,
    {"measure": "inputTokens", "aggregation": "sum"},
    {"measure": "outputTokens", "aggregation": "sum"},
    {"measure": "totalCost", "aggregation": "sum"},
    {"measure": "totalCost", "aggregation": "min"},
]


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
    tally: Tally


type Day = Annotated[date, BeforeValidator(lambda at: str(at)[:10])]
"""Langfuse may send a day with its midnight after it."""


class _Row(BaseModel):
    trace: str | None = Field(default=None, alias="traceName")
    session: str | None = Field(default=None, alias="sessionId")
    model: str | None = Field(default=None, alias="providedModelName")
    level: str | None = None
    day: Day | None = Field(default=None, alias="time_dimension")
    calls: int = Field(alias="count_count")
    tokens_in: int | None = Field(default=None, alias="sum_inputTokens")
    tokens_out: int | None = Field(default=None, alias="sum_outputTokens")
    cost: Decimal | None = Field(default=None, alias="sum_totalCost")
    least_cost: Decimal | None = Field(default=None, alias="min_totalCost")

    def group(self) -> CallGroup:
        # Langfuse gives a call it has no price for a cost of 0, and can't say which calls of a
        # group those are, so when the cheapest cost nothing the whole group counts as not known.
        tally = Tally(
            self.calls,
            self.tokens_in or 0,
            self.tokens_out or 0,
            self.cost or Decimal(0),
            0 if self.least_cost else self.calls,
        )
        return CallGroup(self.trace, self.session, self.model, self.level == "ERROR", tally)


class _Answer(BaseModel):
    data: list[_Row]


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
        self._filters = [
            _where("type", "=", "GENERATION"),
            # The judge's own calls are in an environment of Langfuse's.
            _where("environment", "does not contain", "langfuse")
            if environment is None
            else _where("environment", "=", environment),
        ]
        self._client = client or httpx.AsyncClient(timeout=READ_SECONDS)

    async def close(self) -> None:
        await self._client.aclose()

    async def first_day(self, start: datetime, end: datetime) -> datetime | None:
        """When the UTC day of the first call made from `start` until `end` began."""
        rows = await self._rows(
            start, end, {"metrics": [COUNT], "timeDimension": {"granularity": "day"}}
        )
        # Langfuse sends a row for each day, and one with no calls counts 0.
        days = [row.day for row in rows if row.calls and row.day]
        return datetime.combine(min(days), datetime.min.time(), UTC) if days else None

    async def groups(self, start: datetime, end: datetime) -> list[CallGroup]:
        """Every call made from `start` until `end`. A full page may have left some out, so the
        span is then read in two halves."""
        dimensions = ("traceName", "sessionId", "providedModelName", "level")
        rows = await self._rows(
            start,
            end,
            {
                "dimensions": [{"field": name} for name in dimensions],
                "metrics": SUMS,
                # Langfuse groups by session only for a "top" question, with an order and a limit.
                "orderBy": [{"field": "count_count", "direction": "desc"}],
            },
        )
        if len(rows) < MOST_ROWS:
            return [row.group() for row in rows]
        if end - start < SHORTEST_SPAN:
            raise LangfuseNotRead("more rows than it returns")
        middle = start + (end - start) / 2
        return [*await self.groups(start, middle), *await self.groups(middle, end)]

    async def _rows(self, start: datetime, end: datetime, asked: dict[str, object]) -> list[_Row]:
        query = {
            "view": "observations",
            "filters": self._filters,
            "fromTimestamp": _stamp(start),
            # Langfuse counts a call made at the very end of the range too.
            "toTimestamp": _stamp(end - timedelta(milliseconds=1)),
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
            return _Answer.model_validate_json(response.content).data
        except ValidationError:
            raise LangfuseNotRead("an answer not in the shape its docs promise") from None


def _where(column: str, operator: str, value: str) -> dict[str, str]:
    return {"column": column, "operator": operator, "value": value, "type": "string"}


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
