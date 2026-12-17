"""Whose fault an answer is, and how long the request waited on others (ADR 0073, section 3).

`CountRequests` (platform_api.metrics) opens one record for each request. Whatever the request
then runs, in tasks it starts too, writes to that record where a call to another service is made,
so the cause never comes from a status code. Anything nobody recorded is ours, so a new or unknown
case alerts. Work outside a request records nothing.

Known limits:
- A failed call marks the request `outside` even when the code carried on without it.
- A call we cancel ourselves marks it too.
- Our own work done while a call is open is taken off the request's own time with the call."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Generator
from contextlib import contextmanager
from contextvars import Context, ContextVar
from typing import Any, Literal

import httpx

type Cause = Literal["ours", "outside", "not_set_up"]

FAILED_FOR_NOW = frozenset({408, 429})
"""Besides every 5xx: the other service didn't do it now. Any other 4xx is its answer to what we
sent, so what we make of it is ours."""
NEVER_LEFT_US = (httpx.PoolTimeout, httpx.UnsupportedProtocol, httpx.LocalProtocolError)


class RequestRecord:
    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self._started = clock()
        self._call_failed = False
        self._not_set_up = False
        self._waited = 0.0
        self._calls_open = 0
        self._waiting_since = 0.0

    @property
    def cause(self) -> Cause:
        if self._not_set_up:
            return "not_set_up"
        return "outside" if self._call_failed else "ours"

    @property
    def own_seconds(self) -> float:
        """The request's time so far, less what it waited on calls to other services. Calls that
        overlap are taken off once. One still open isn't: the request ends without it."""
        return self._clock() - self._started - self._waited

    def call_began(self) -> None:
        if self._calls_open == 0:
            self._waiting_since = self._clock()
        self._calls_open += 1

    def call_ended(self) -> None:
        self._calls_open -= 1
        if self._calls_open == 0:
            self._waited += self._clock() - self._waiting_since

    def call_failed(self) -> None:
        self._call_failed = True

    def call_answered(self, status: int) -> None:
        if status >= 500 or status in FAILED_FOR_NOW:
            self.call_failed()

    def part_not_set_up(self) -> None:
        self._not_set_up = True


_now: ContextVar[RequestRecord | None] = ContextVar("request_record", default=None)


@contextmanager
def recording(record: RequestRecord | None = None) -> Generator[RequestRecord]:
    record = record or RequestRecord()
    token = _now.set(record)
    try:
        yield record
    finally:
        _now.reset(token)


def apart() -> Context:
    """For a task a request starts and never waits for: its calls aren't the request's."""
    return Context()


@contextmanager
def outside_call() -> Generator[RequestRecord]:
    """Around one call to another service. Tell the record the status it answered with
    `call_answered`. PostgreSQL and the activity log are our own stores, so never around them."""
    record = _now.get() or RequestRecord()
    record.call_began()
    try:
        yield record
    except NEVER_LEFT_US:
        raise
    except httpx.TransportError, TimeoutError, asyncio.CancelledError:
        record.call_failed()
        raise
    finally:
        record.call_ended()


def not_set_up(words: str) -> str:
    """The words of an answer that says a person hasn't connected a part yet, which is no fault.
    tests/test_metrics_cause.py lists every place that may say it. A part the platform must have
    is never one: losing it is ours, and fails its check."""
    if (record := _now.get()) is not None:
        record.part_not_set_up()
    return words


class OutsideClient(httpx.AsyncClient):
    """The one HTTP client platform-api calls other services with, so no call goes unrecorded.
    tests/test_metrics_cause.py fails on any other."""

    async def send(self, request: httpx.Request, **options: Any) -> httpx.Response:
        with outside_call() as record:
            response = await super().send(request, **options)
            record.call_answered(response.status_code)
        if options.get("stream"):
            assert isinstance(response.stream, httpx.AsyncByteStream)
            response.stream = _RecordedBody(response.stream)
        return response


class _RecordedBody(httpx.AsyncByteStream):
    def __init__(self, body: httpx.AsyncByteStream) -> None:
        self._body = body

    async def __aiter__(self) -> AsyncIterator[bytes]:
        chunks = aiter(self._body)
        while True:
            with outside_call():
                chunk = await anext(chunks, None)
            if chunk is None:
                return
            yield chunk

    async def aclose(self) -> None:
        await self._body.aclose()
