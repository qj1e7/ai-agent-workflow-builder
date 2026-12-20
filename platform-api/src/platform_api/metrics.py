"""platform-api's metrics page, which Prometheus reads (ADR 0073, sections 2 and 3).

The page answers only `GET /metrics`, only on METRICS_PORT and only with WAB_METRICS_KEY. Anything
else there gets Not Found. It shows numbers alone: no label ever holds a person, a workflow, a run
or an address anyone typed. tests/test_metrics_page.py lists every label it may show."""

import asyncio
import hmac
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final

import prometheus_client
import psycopg
from prometheus_client import (
    CollectorRegistry,
    Counter,
    GCCollector,
    Histogram,
    PlatformCollector,
    ProcessCollector,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from starlette.datastructures import Headers, State
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from platform_api.n8n_door import N8nDoor, OnlyN8nRoutes
from platform_api.orchestration.run_numbers import RunNumbers, run_numbers
from platform_api.readiness import (
    ReadinessCheck,
    listening_checks,
    not_run_yet,
    recorded_checks,
)
from platform_api.request_cause import Cause, recording
from platform_api.settings import METRICS_PORT

log = logging.getLogger(__name__)

METHODS: Final = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
SECONDS: Final = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0)
"""The Slow alert reads the 2 second line (ADR 0073, section 4)."""
HEALTH: Final = ("/healthz", "/healthz/ready")
PRACTICE_JIRA: Final = "/practice-jira/"
"""It stands in for an outside Jira, so its answers, the failures it plays included, are no more
platform-api's own than a real Jira's."""
CONTENT_TYPE: Final = "text/plain; version=0.0.4; charset=utf-8"
POSTGRESQL_ANSWERS_IN = 3.0
"""Seconds the page waits for PostgreSQL, so it still answers inside Prometheus's 10 seconds."""

# Each histogram would also show when each of its series began, which nothing reads.
prometheus_client.disable_created_metrics()


class RequestTimes:
    """`wab_http_request_duration_seconds`: each request's own time, less what it waited on calls
    to other services."""

    def __init__(self, registry: CollectorRegistry) -> None:
        self._times = Histogram(
            "wab_http_request_duration_seconds",
            "Own time of each request in seconds, less what it waited on other services.",
            ("method", "route", "status", "cause"),
            buckets=SECONDS,
            registry=registry,
        )

    def add(self, scope: Scope, status: int, cause: Cause, own_seconds: float) -> None:
        method: str = scope["method"]
        self._times.labels(
            method=method if method in METHODS else "other",
            # The pattern the router matched, such as /api/v1/runs/{run_id}.
            route=getattr(scope.get("route"), "path", "unmatched"),
            status=f"{status // 100}xx",
            cause=cause,
        ).observe(own_seconds)


class OfflineAnswers:
    """`wab_planner_offline_answers_total`: Planner answers that came back as the fallback, such as
    a model that was too slow. They are 200s, so the request times alone never show them. No
    labels, so it names no person or task (ADR 0073, section 3)."""

    def __init__(self, registry: CollectorRegistry) -> None:
        self._count = Counter(
            "wab_planner_offline_answers",
            "Planner answers that were the fallback, not a reading of the task.",
            registry=registry,
        )

    def add(self) -> None:
        self._count.inc()


class CountRequests:
    """Adds each request to the page as it ends. A stream is added as it starts, since the live
    activity view stays open for minutes."""

    def __init__(self, app: ASGIApp, times: RequestTimes) -> None:
        self.app = app
        self.times = times

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _left_out(scope["path"]):
            await self.app(scope, receive, send)
            return
        status: int | None = None
        added = False

        def add(ended_with: int, cause: Cause) -> None:
            nonlocal added
            if not added:
                added = True
                self.times.add(scope, ended_with, cause, record.own_seconds)

        async def send_and_add(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                kind = Headers(raw=message["headers"]).get("content-type", "")
                if kind.startswith("text/event-stream"):
                    add(message["status"], record.cause)
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                assert status is not None
                add(status, record.cause)
            await send(message)

        with recording() as record:
            try:
                await self.app(scope, receive, send_and_add)
            except Exception:
                # Nobody caught it, so it is our fault whatever a call came to.
                add(500, "ours")
                raise


def _left_out(path: str) -> bool:
    return path in HEALTH or path.startswith(PRACTICE_JIRA)


@dataclass(frozen=True)
class Recorded:
    """What PostgreSQL answered."""

    checks: list[ReadinessCheck]
    not_run_yet: Mapping[str, bool]
    runs: RunNumbers


class PlatformNumbers:
    """The checks and the run numbers, read as the page is asked for. `state` is the app's, so
    the page goes by the parts platform-api runs with now."""

    def __init__(self, state: State) -> None:
        self._state = state
        self._reading: asyncio.Task[Recorded | None] | None = None

    async def families(self) -> list[Metric]:
        if getattr(self._state, "db", None) is None:
            return [_checks({"start": False})]
        recorded = await self.recorded()
        copier, sweep = self._state.copier, self._state.builder.sweep
        checks = {
            check.name: check.ok
            for check in (
                *listening_checks(
                    self._state.activity_log.listening, None if copier is None else copier.listening
                ),
                *(() if recorded is None else recorded.checks),
            )
        } | {
            "postgresql": recorded is not None,
            "sealing_key": self._state.settings.settings_encryption_key is not None,
            "write_gateway": self._state.node_calls.can_write,
            "start": sweep is None or sweep.looked_at_all,
        }
        if recorded is None:
            return [_checks(checks)]
        return [_checks(checks), _not_run_yet(recorded.not_run_yet), *_runs(recorded.runs)]

    async def recorded(self) -> Recorded | None:
        """None while PostgreSQL doesn't answer. One question at a time: a PostgreSQL that hangs
        keeps the one connection it was asked on, however often the page is read."""
        if self._reading is None or self._reading.done():
            self._reading = asyncio.create_task(self._read())
        await asyncio.wait({self._reading}, timeout=POSTGRESQL_ANSWERS_IN)
        return self._reading.result() if self._reading.done() else None

    async def _read(self) -> Recorded | None:
        try:
            async with self._state.db.transaction("orchestration") as uow:
                return Recorded(
                    await recorded_checks(uow, langfuse=self._state.settings.langfuse),
                    await not_run_yet(uow, langfuse=self._state.settings.langfuse),
                    await run_numbers(uow),
                )
        except psycopg.Error as error:
            log.warning("the metrics page could not read PostgreSQL: %s", type(error).__name__)
            return None


def _checks(ok: Mapping[str, bool]) -> Metric:
    family = GaugeMetricFamily(
        "wab_check_ok", "Whether each check passes, 1 or 0.", labels=["check"]
    )
    for name, passes in ok.items():
        family.add_metric([name], float(passes))
    return family


def _not_run_yet(waiting: Mapping[str, bool]) -> Metric:
    family = GaugeMetricFamily(
        "wab_check_not_run_yet",
        "1 while a daily check has never run and its first run is not late.",
        labels=["check"],
    )
    for name, waits in waiting.items():
        family.add_metric([name], float(waits))
    return family


def _runs(numbers: RunNumbers) -> list[Metric]:
    by_state = GaugeMetricFamily(
        "wab_runs_last_day",
        "Live runs started in the last 24 hours, by the state each is in now.",
        labels=["state"],
    )
    for state, count in numbers.last_day.items():
        by_state.add_metric([state], count)
    return [
        by_state,
        GaugeMetricFamily(
            "wab_approval_requests_last_day",
            "Times a live run asked an Approver in the last 24 hours.",
            value=numbers.requests_last_day,
        ),
        GaugeMetricFamily(
            "wab_runs_waiting",
            "Live runs waiting for an Approver now.",
            value=numbers.waiting,
        ),
    ]


class _Read(Collector):
    def __init__(self, families: list[Metric]) -> None:
        self._families = families

    def collect(self) -> Iterable[Metric]:
        return self._families


class MetricsPage:
    def __init__(self, key: str, registry: CollectorRegistry, numbers: PlatformNumbers) -> None:
        self._expects = f"Bearer {key}".encode()
        self._registry = registry
        self._numbers = numbers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        sent = Headers(scope=scope).get("authorization", "").encode("latin-1")
        if (
            (scope["method"], scope["path"]) != ("GET", "/metrics")
            # Compared on every such request, in a time that says nothing about the key.
            or not hmac.compare_digest(sent, self._expects)
        ):
            await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
            return
        read = _Read(await self._numbers.families())
        page = generate_latest(self._registry) + generate_latest(read)
        await Response(page, media_type=CONTENT_TYPE)(scope, receive, send)


class MetricsPort:
    """Answers METRICS_PORT with the page alone, and every other port with the app. At n8n's door
    the page is behind the door too, so a block gets Not Found even with the key."""

    def __init__(self, app: ASGIApp, page: ASGIApp, door: N8nDoor | None) -> None:
        self.app = app
        self.page = page if door is None else OnlyN8nRoutes(page, door)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        server = scope.get("server")
        on_its_port = scope["type"] == "http" and server is not None and server[1] == METRICS_PORT
        await (self.page if on_its_port else self.app)(scope, receive, send)


def page_registry() -> CollectorRegistry:
    """Python's own numbers, such as memory, beside the request times."""
    registry = CollectorRegistry()
    ProcessCollector(registry=registry)
    PlatformCollector(registry=registry)
    GCCollector(registry=registry)
    return registry
