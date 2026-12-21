"""agent-runtime's metrics page, which Prometheus reads (ADR 0073, sections 2 and 3).

The page answers only `GET /metrics`, only on METRICS_PORT and only with WAB_METRICS_KEY. Anything
else there gets Not Found. It shows numbers alone: no label ever holds a person, a workflow, a run
or an address anyone typed. tests/test_metrics_page.py lists every label it may show."""

import hmac
from typing import Final

import prometheus_client
from prometheus_client import (
    CollectorRegistry,
    Counter,
    GCCollector,
    Histogram,
    PlatformCollector,
    ProcessCollector,
    generate_latest,
)
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agent_runtime.call_failures import CALL_FAILURES, CallFailure
from agent_runtime.request_cause import Cause, recording

METRICS_PORT: Final = 9464
"""The same port on every service (ADR 0073, section 2)."""
METHODS: Final = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
SECONDS: Final = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0)
"""The same steps as platform-api's, so one panel can show both."""
HEALTH: Final = "/healthz"
CONTENT_TYPE: Final = "text/plain; version=0.0.4; charset=utf-8"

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
            route=getattr(scope.get("route"), "path", "unmatched"),
            status=f"{status // 100}xx",
            cause=cause,
        ).observe(own_seconds)


class OfflineAnswers:
    """`wab_planner_offline_answers_total`: the Planner's answers that came back as a model problem
    because its reading failed, which platform-api shows as the offline answer, by the kind of
    failure that ended the reading (`call_failures`). platform-api counts the offline answers it
    shows under the same name, its own limit and a runtime that doesn't answer included, so the
    two side by side say why. `kind` holds only CALL_FAILURES, so it names no person or task. It
    is not the request's `cause` (ours or outside), which says whose fault a failed request was."""

    def __init__(self, registry: CollectorRegistry) -> None:
        self._count = Counter(
            "wab_planner_offline_answers",
            "Planner answers that came back as a model problem, by the kind of failure that ended "
            "the reading.",
            ("kind",),
            registry=registry,
        )
        # Each kind starts at 0, so the first offline answer of a kind shows as an increase.
        for kind in CALL_FAILURES:
            self._count.labels(kind=kind)

    def add(self, kind: CallFailure) -> None:
        self._count.labels(kind=kind).inc()


class CountRequests:
    """Adds each request to the page as it ends, and a stream as it starts."""

    def __init__(self, app: ASGIApp, times: RequestTimes) -> None:
        self.app = app
        self.times = times

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == HEALTH:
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


class MetricsPage:
    def __init__(self, key: str, registry: CollectorRegistry) -> None:
        self._expects = f"Bearer {key}".encode()
        self._registry = registry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        sent = Headers(scope=scope).get("authorization", "").encode("latin-1")
        if (
            (scope["method"], scope["path"]) != ("GET", "/metrics")
            # Compared on every such request, in a time that says nothing about the key.
            or not hmac.compare_digest(sent, self._expects)
        ):
            await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
            return
        page = generate_latest(self._registry)
        await Response(page, media_type=CONTENT_TYPE)(scope, receive, send)


class MetricsPort:
    """Answers METRICS_PORT with the page alone, and every other port with the app."""

    def __init__(self, app: ASGIApp, page: ASGIApp) -> None:
        self.app = app
        self.page = page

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
