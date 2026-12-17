"""Langfuse's metrics route, over a list of calls, and its routes that list observations and delete
traces. The metrics route groups, filters, limits and answers as its
v2 API documents: the time range holds both its ends, a full page is the first rows, days are UTC
days with a row for each day, whole numbers come as text, and a call with no price costs 0. Tokens
come by kind, one row for each, as the traces name them."""

import asyncio
import itertools
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx

from platform_api.monitoring import LangfuseCalls, LangfuseTraces

PUBLIC_KEY = "pk-lf-not-real"
SECRET_KEY = "-".join(("sk", "lf", "not", "real"))
BASE_URL = "http://langfuse-web:3000"
METRICS = "/api/public/v2/metrics"
MOST_ROWS = 1000
JUDGE = "langfuse-llm-as-a-judge"
NO_TOKENS: Mapping[str, int] = {}
SOME_PAGE = 2
"""The observations a page holds here, so every list takes a few pages."""
_ids = itertools.count(1)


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
    trace_id: str = field(default_factory=lambda: f"trace_{next(_ids):04}")

    def dimension(self, name: str) -> str | None:
        return {
            "traceName": self.trace,
            "sessionId": self.session,
            "providedModelName": self.model,
            "level": self.level,
            "environment": self.environment,
            "type": self.type,
        }[name]


def _began(day: date, granularity: str) -> str:
    assert granularity in ("day", "month")
    return (day if granularity == "day" else day.replace(day=1)).isoformat()


def _asked_for(call: Call, asked: httpx.QueryParams) -> bool:
    if "toStartTime" in asked and call.at >= _moment(asked["toStartTime"]):
        return False
    if "environment" in asked and call.environment != asked["environment"]:
        return False
    for one in json.loads(asked.get("filter", "[]")):
        assert one["type"] == "stringOptions"
        held = {"traceId": call.trace_id, "environment": call.environment}[one["column"]]
        if (held in one["value"]) != {"any of": True, "none of": False}[one["operator"]]:
            return False
    return True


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
    deletes: list[list[str]] = field(default_factory=list[list[str]])
    """The trace ids of each request to delete."""
    ignores_filters: bool = False
    """Lists observations as if no filter was sent."""
    deletes_late: bool = False
    """Says yes to a deletion and keeps the traces, as Langfuse does for some minutes."""
    on_request: Callable[[httpx.Request], None] = lambda _: None

    @property
    def queries(self) -> list[dict[str, Any]]:
        return [
            json.loads(request.url.params["query"])
            for request in self.seen
            if request.url.path == METRICS
        ]

    def reader(self, environment: str | None = None) -> LangfuseCalls:
        return LangfuseCalls(BASE_URL, PUBLIC_KEY, SECRET_KEY, environment, self._client())

    def traces(self, environment: str = "default") -> LangfuseTraces:
        return LangfuseTraces(BASE_URL, PUBLIC_KEY, SECRET_KEY, environment, self._client())

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        self.on_request(request)
        if self.waits is not None:
            await self.waits.wait()
        if self.error is not None:
            raise self.error
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "no"})
        if self.answer is not None:
            return httpx.Response(200, json=self.answer)
        if (request.method, request.url.path) == ("DELETE", "/api/public/traces"):
            return self._delete(json.loads(request.content)["traceIds"])
        assert request.method == "GET"
        if request.url.path == "/api/public/v2/observations":
            return httpx.Response(200, json=self._observations(request.url.params))
        assert request.url.path == METRICS
        return httpx.Response(200, json={"data": self._rows(self.queries[-1])})

    def _delete(self, trace_ids: list[str]) -> httpx.Response:
        assert 1 <= len(trace_ids) <= 1000
        self.deletes.append(trace_ids)
        if not self.deletes_late:
            self.calls = [call for call in self.calls if call.trace_id not in trace_ids]
        return httpx.Response(200, json={"message": "Traces deleted successfully"})

    def _observations(self, asked: httpx.QueryParams) -> dict[str, object]:
        """Newest first. The cursor is the last one shown, and the page after the last full one
        may be empty."""
        assert asked["fields"] == "basic", "no prompt and no answer is asked for"
        assert 1 <= int(asked["limit"]) <= 1000
        found = sorted(self.calls, key=lambda call: (call.at, call.trace_id), reverse=True)
        if not self.ignores_filters:
            found = [call for call in found if _asked_for(call, asked)]
        if "cursor" in asked:
            at, trace_id = asked["cursor"].split("|")
            found = [call for call in found if (call.at, call.trace_id) < (_moment(at), trace_id)]
        page = found[: min(int(asked["limit"]), SOME_PAGE)]
        last = f"{page[-1].at.isoformat()}|{page[-1].trace_id}" if page else None
        return {
            "data": [
                {
                    "id": "o",
                    "traceId": c.trace_id,
                    "startTime": c.at.isoformat(),
                    "environment": c.environment,
                    "statusMessage": "words someone typed",
                }
                for c in page
            ],
            "meta": {} if last is None else {"cursor": last},
        }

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
            by = query["timeDimension"]["granularity"]
            day = start.astimezone(UTC).date()
            while day <= end.astimezone(UTC).date():
                groups.setdefault((_began(day, by), *(None for _ in dimensions)), [])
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
                by = query["timeDimension"]["granularity"]
                key = (_began(call.at.astimezone(UTC).date(), by), *key)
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
