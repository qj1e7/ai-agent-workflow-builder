"""Langfuse's metrics route, over a list of calls. It groups, filters, limits and answers as its
v2 API documents: the time range holds both its ends, a full page is the first rows, days are UTC
days with a row for each day, whole numbers come as text, and a call with no price costs 0. Tokens
come by kind, one row for each, as the traces name them."""

import asyncio
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx

from platform_api.monitoring import LangfuseCalls

PUBLIC_KEY = "pk-lf-not-real"
SECRET_KEY = "-".join(("sk", "lf", "not", "real"))
BASE_URL = "http://langfuse-web:3000"
MOST_ROWS = 1000
JUDGE = "langfuse-llm-as-a-judge"
NO_TOKENS: Mapping[str, int] = {}


@dataclass(frozen=True)
class Call:
    at: datetime
    trace: str | None
    session: str | None
    model: str | None = "claude-sonnet-5-5"
    cost: str = "0.01"
    tokens: Mapping[str, int] = field(
        default_factory=lambda: {"input": 1000, "output": 100, "total": 1100}
    )
    level: str = "DEFAULT"
    environment: str = "default"
    type: str = "GENERATION"

    def dimension(self, name: str) -> str | None:
        return {
            "traceName": self.trace,
            "sessionId": self.session,
            "providedModelName": self.model,
            "level": self.level,
            "environment": self.environment,
            "type": self.type,
        }[name]


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


@dataclass
class FakeLangfuse:
    calls: list[Call] = field(default_factory=list[Call])
    status: int = 200
    error: Exception | None = None
    answer: object = None
    """Sent in place of the rows, for an answer that isn't what the docs promise."""
    seen: list[httpx.Request] = field(default_factory=list[httpx.Request])
    waits: asyncio.Event | None = None

    @property
    def queries(self) -> list[dict[str, Any]]:
        return [json.loads(request.url.params["query"]) for request in self.seen]

    def reader(self, environment: str | None = None) -> LangfuseCalls:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        return LangfuseCalls(BASE_URL, PUBLIC_KEY, SECRET_KEY, environment, client)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.waits is not None:
            await self.waits.wait()
        if self.error is not None:
            raise self.error
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "no"})
        if self.answer is not None:
            return httpx.Response(200, json=self.answer)
        assert request.method == "GET" and request.url.path == "/api/public/v2/metrics"
        return httpx.Response(200, json={"data": self._rows(self.queries[-1])})

    def _rows(self, query: dict[str, Any]) -> list[dict[str, object]]:
        assert query["view"] == "observations"
        dimensions = [d["field"] for d in query.get("dimensions", [])]
        by_kind = "usageType" in dimensions
        assert by_kind == (query["metrics"] == [{"measure": "usageByType", "aggregation": "sum"}])
        limit = query["config"]["row_limit"]
        assert 1 <= limit <= MOST_ROWS
        by_day = "timeDimension" in query
        if "sessionId" in dimensions:
            assert not by_day and any(o["direction"] == "desc" for o in query["orderBy"])
        start, end = _moment(query["fromTimestamp"]), _moment(query["toTimestamp"])
        groups: dict[tuple[str | None, ...], list[Call]] = {}
        if by_day:
            assert query["timeDimension"] == {"granularity": "day"}
            day = start.astimezone(UTC).date()
            while day <= end.astimezone(UTC).date():
                groups[(day.isoformat(), *(None for _ in dimensions))] = []
                day += timedelta(days=1)
        sums: dict[tuple[str | None, ...], int] = {}
        for call in self.calls:
            if not start <= call.at <= end or not self._kept(call, query.get("filters", [])):
                continue
            if by_kind:
                shared = tuple(call.dimension(name) for name in dimensions if name != "usageType")
                for kind, tokens in call.tokens.items():
                    sums[(*shared, kind)] = sums.get((*shared, kind), 0) + tokens
                continue
            key = tuple(call.dimension(name) for name in dimensions)
            if by_day:
                key = (call.at.astimezone(UTC).date().isoformat(), *key)
            groups.setdefault(key, []).append(call)
        if by_kind:
            assert dimensions[-1] == "usageType"
            return [
                {**dict(zip(dimensions, key, strict=True)), "sum_usageByType": str(tokens)}
                for key, tokens in sums.items()
            ][:limit]
        names = ["time_dimension", *dimensions] if by_day else dimensions
        rows = [
            {**dict(zip(names, key, strict=True)), **self._sums(calls)}
            for key, calls in groups.items()
        ]
        return rows[:limit]

    @staticmethod
    def _kept(call: Call, filters: Iterable[dict[str, Any]]) -> bool:
        for one in filters:
            assert one["type"] == "string"
            held = call.dimension(one["column"]) or ""
            if one["operator"] == "=":
                kept = held == one["value"]
            else:
                assert one["operator"] == "does not contain"
                kept = one["value"] not in held
            if not kept:
                return False
        return True

    @staticmethod
    def _sums(calls: list[Call]) -> dict[str, object]:
        costs = [Decimal(call.cost) for call in calls]
        return {
            "count_count": str(len(calls)),
            "sum_totalCost": float(sum(costs)),
            "min_totalCost": float(min(costs, default=Decimal(0))),
        }
