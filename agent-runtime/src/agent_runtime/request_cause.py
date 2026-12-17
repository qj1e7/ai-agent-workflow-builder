"""Whose fault an answer is, and how long the request waited on others (ADR 0073, section 3).

`CountRequests` (agent_runtime.metrics) opens one record for each request. Whatever the request
then runs, in threads it hands its context to, writes to that record where a call to another
service is made, so the cause never comes from a status code. Anything nobody recorded is ours, so
a new or unknown case alerts. A fix runs on after its request has ended, and records nothing.

`OutsideClient` records the HTTP calls, and `CallsSeen` (agent_runtime.model_calls) the AI
provider's. No part here waits for a person to connect it: a request with no model is told so in a
good answer. So `not_set_up`, the third cause, is never said.

Known limits:
- A failed call marks the request `outside` even when the code carried on without it.
- Our own work done while a call is open is taken off the request's own time with the call."""

import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Final, Literal

import httpx

type Cause = Literal["ours", "outside"]

FAILED_FOR_NOW: Final = frozenset({408, 429})
"""Besides every 5xx: the other service didn't do it now. Any other 4xx is its answer to what we
sent, so what we make of it is ours."""
NEVER_LEFT_US: Final = (httpx.PoolTimeout, httpx.UnsupportedProtocol, httpx.LocalProtocolError)


class RequestRecord:
    """One request's calls, which several of its threads can make at once."""

    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self._started = clock()
        self._call_failed = False
        self._waited = 0.0
        self._calls_open = 0
        self._waiting_since = 0.0
        self._lock = threading.Lock()

    @property
    def cause(self) -> Cause:
        return "outside" if self._call_failed else "ours"

    @property
    def own_seconds(self) -> float:
        """The request's time so far, less what it waited on calls to other services. Calls that
        overlap are taken off once. One still open isn't: the request ends without it."""
        with self._lock:
            return self._clock() - self._started - self._waited

    def call_began(self) -> None:
        with self._lock:
            if self._calls_open == 0:
                self._waiting_since = self._clock()
            self._calls_open += 1

    def call_ended(self) -> None:
        with self._lock:
            self._calls_open -= 1
            if self._calls_open == 0:
                self._waited += self._clock() - self._waiting_since

    def call_failed(self) -> None:
        self._call_failed = True

    def call_answered(self, status: int) -> None:
        if status >= 500 or status in FAILED_FOR_NOW:
            self.call_failed()


_NOW: ContextVar[RequestRecord | None] = ContextVar("request_record", default=None)


@contextmanager
def recording(record: RequestRecord | None = None) -> Generator[RequestRecord]:
    record = record or RequestRecord()
    token = _NOW.set(record)
    try:
        yield record
    finally:
        _NOW.reset(token)


def this_request() -> RequestRecord:
    """The request's record, or one nobody reads for work outside a request."""
    return _NOW.get() or RequestRecord()


@contextmanager
def _outside_call() -> Generator[RequestRecord]:
    record = this_request()
    record.call_began()
    try:
        yield record
    except NEVER_LEFT_US:
        raise
    except httpx.TransportError:
        record.call_failed()
        raise
    finally:
        record.call_ended()


class OutsideClient(httpx.Client):
    """The one HTTP client the runtime calls other services with, so no call goes unrecorded.
    tests/test_metrics_cause.py fails on any other."""

    def send(self, request: httpx.Request, **options: Any) -> httpx.Response:
        with _outside_call() as record:
            response = super().send(request, **options)
            record.call_answered(response.status_code)
        if options.get("stream"):
            assert isinstance(response.stream, httpx.SyncByteStream)
            response.stream = _RecordedBody(response.stream)
        return response


class _RecordedBody(httpx.SyncByteStream):
    def __init__(self, body: httpx.SyncByteStream) -> None:
        self._body = body

    def __iter__(self) -> Iterator[bytes]:
        chunks = iter(self._body)
        while True:
            with _outside_call():
                chunk = next(chunks, None)
            if chunk is None:
                return
            yield chunk

    def close(self) -> None:
        self._body.close()
