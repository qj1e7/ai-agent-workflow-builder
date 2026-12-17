"""Whose fault an answer is, and how long it waited on others (ADR 0073, section 3)."""

import contextvars
import threading
from collections.abc import Generator, Iterator

import httpx
import httpx2
import pytest
from anthropic import APIConnectionError, APITimeoutError
from langchain_core.messages import AIMessage

from agent_runtime.addresses import AddressRefused, AddressRefusedError
from agent_runtime.model_calls import seen
from agent_runtime.request_cause import Cause, OutsideClient, RequestRecord, recording
from tests.test_trace_masking import ToolChat

PLATFORM = "http://platform-api:8000/internal/v1/jira/search"
MODEL = httpx2.Request("POST", "https://api.example/v1/messages")


def answering(status: int) -> OutsideClient:
    return OutsideClient(transport=httpx.MockTransport(lambda _: httpx.Response(status)))


def raising(error: Exception) -> OutsideClient:
    def refuse(_: httpx.Request) -> httpx.Response:
        raise error

    return OutsideClient(transport=httpx.MockTransport(refuse))


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_a_request_that_called_nobody_is_ours():
    with recording() as record:
        pass
    assert record.cause == "ours"


@pytest.mark.parametrize("status", [200, 302, 400, 401, 404, 409, 422])
def test_a_call_the_other_service_answered_leaves_the_request_ours(status: int):
    with recording() as record:
        assert answering(status).get(PLATFORM).status_code == status
    assert record.cause == "ours"


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
def test_a_call_the_other_service_failed_makes_it_outside(status: int):
    with recording() as record:
        answering(status).get(PLATFORM)
    assert record.cause == "outside"


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("x"), httpx.ReadTimeout("x"), httpx.RemoteProtocolError("x")]
)
def test_a_call_nobody_answered_makes_it_outside(error: Exception):
    with recording() as record, pytest.raises(type(error)):
        raising(error).get(PLATFORM)
    assert record.cause == "outside"


@pytest.mark.parametrize(
    "error", [httpx.PoolTimeout("x"), httpx.UnsupportedProtocol("x"), ValueError("x")]
)
def test_a_call_that_never_left_us_stays_ours(error: Exception):
    with recording() as record, pytest.raises(type(error)):
        raising(error).get(PLATFORM)
    assert record.cause == "ours"


def test_a_call_made_in_a_thread_the_request_gave_its_context_counts():
    with recording() as record:
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(answering(503).get, PLATFORM))
        thread.start()
        thread.join()
    assert record.cause == "outside"


def test_two_requests_at_the_same_time_do_not_mix():
    both = threading.Barrier(2)
    causes: dict[int, Cause] = {}

    def one(status: int) -> None:
        with recording() as record:
            both.wait(5)
            answering(status).get(PLATFORM)
            both.wait(5)
            causes[status] = record.cause

    threads = [threading.Thread(target=one, args=(status,)) for status in (200, 503)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert causes == {200: "ours", 503: "outside"}


def test_a_call_outside_any_request_still_answers():
    assert answering(503).get(PLATFORM).status_code == 503


# The AI provider's calls, which LangChain's own clients make


class StatusError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__("the provider's words")
        self.status_code = status


def behind(error: Exception, cause: Exception) -> Exception:
    error.__cause__ = cause
    return error


def asked(reply: AIMessage | Exception) -> Cause:
    with recording() as record, seen():
        try:
            ToolChat(script=[reply]).invoke("hi")
        except Exception as error:
            assert error is reply
    return record.cause


@pytest.mark.parametrize(
    "error",
    [
        StatusError(500),
        StatusError(529),
        StatusError(429),
        APIConnectionError(request=MODEL),
        APITimeoutError(request=MODEL),
        TimeoutError(),
    ],
    ids=["500", "overloaded", "rate-limited", "unreachable", "too-slow", "a-plain-timeout"],
)
def test_a_model_call_the_provider_failed_makes_it_outside(error: Exception):
    assert asked(error) == "outside"


REFUSED = AddressRefusedError(AddressRefused("address_not_allowed", "That address isn't allowed."))


@pytest.mark.parametrize(
    "reply",
    [
        AIMessage("hello"),
        StatusError(400),
        StatusError(401),
        behind(APIConnectionError(request=MODEL), REFUSED),
        KeyError("a fault in our own code"),
    ],
    ids=["answered", "invalid", "key-refused", "an-address-we-refuse", "our-own-fault"],
)
def test_any_other_model_call_leaves_the_request_ours(reply: AIMessage | Exception):
    assert asked(reply) == "ours"


# The clock


def test_own_time_is_the_request_s_time_less_what_it_waited():
    clock = Clock()
    record = RequestRecord(clock)
    clock.now += 1
    record.call_began()
    clock.now += 5
    record.call_ended()
    clock.now += 2
    assert record.own_seconds == 3


def test_waits_that_overlap_are_taken_off_once():
    clock = Clock()
    record = RequestRecord(clock)
    record.call_began()
    clock.now += 1
    record.call_began()
    clock.now += 1
    record.call_ended()
    clock.now += 1
    record.call_ended()
    assert record.own_seconds == 0


def test_a_call_still_going_when_the_request_ends_takes_nothing_off():
    clock = Clock()
    record = RequestRecord(clock)
    record.call_began()
    clock.now += 2
    assert record.own_seconds == 2


def test_the_wait_for_a_model_is_taken_off():
    clock = Clock()

    class Slow(ToolChat):
        def _generate(self, *args: object, **kwargs: object):  # noqa: ANN202
            clock.now += 8
            return super()._generate(*args, **kwargs)  # pyright: ignore[reportArgumentType]

    with recording(RequestRecord(clock)) as record, seen():
        clock.now += 1
        Slow(script=[AIMessage("hello")]).invoke("hi")
    assert record.own_seconds == 1


class Body(httpx.SyncByteStream):
    def __init__(self, clock: Clock, *parts: bytes | Exception) -> None:
        self._clock = clock
        self._parts = parts
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        for part in self._parts:
            self._clock.now += 4
            if isinstance(part, Exception):
                raise part
            yield part

    def close(self) -> None:
        self.closed = True


def streamed(body: Body) -> OutsideClient:
    return OutsideClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=body)))


@pytest.fixture
def clock() -> Generator[Clock]:
    yield Clock()


def test_the_wait_for_a_streamed_body_is_taken_off_too(clock: Clock):
    body = Body(clock, b"a", b"b")
    with recording(RequestRecord(clock)) as record, streamed(body).stream("GET", PLATFORM) as got:
        for _ in got.iter_bytes():
            clock.now += 1
    assert (record.own_seconds, record.cause, body.closed) == (2, "ours", True)


def test_a_streamed_body_that_stops_makes_it_outside(clock: Clock):
    body = Body(clock, b"a", httpx.ReadError("gone"))
    with (
        recording(RequestRecord(clock)) as record,
        pytest.raises(httpx.ReadError),
        streamed(body).stream("GET", PLATFORM) as got,
    ):
        got.read()
    assert record.cause == "outside"
