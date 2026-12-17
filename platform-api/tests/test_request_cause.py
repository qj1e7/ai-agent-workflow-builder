"""What one request records about the other services it called (ADR 0073, section 3)."""

import asyncio
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from platform_api.request_cause import (
    OutsideClient,
    RequestRecord,
    not_set_up,
    outside_call,
    recording,
)

pytestmark = pytest.mark.anyio

JIRA = "https://jira.example/rest"


def answering(status: int) -> OutsideClient:
    return OutsideClient(transport=httpx.MockTransport(lambda _: httpx.Response(status)))


def raising(error: Exception) -> OutsideClient:
    def fail(_: httpx.Request) -> httpx.Response:
        raise error

    return OutsideClient(transport=httpx.MockTransport(fail))


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_a_request_that_called_nobody_is_ours():
    with recording() as record:
        pass
    assert record.cause == "ours"


@pytest.mark.parametrize("status", [200, 204, 302, 400, 401, 403, 404, 409])
async def test_a_call_the_other_service_answered_leaves_the_request_ours(status: int):
    with recording() as record:
        await answering(status).get(JIRA)
    assert record.cause == "ours"


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
async def test_a_call_the_other_service_failed_makes_it_outside(status: int):
    with recording() as record:
        await answering(status).get(JIRA)
    assert record.cause == "outside"


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.ReadError("cut")]
)
async def test_a_call_nobody_answered_makes_it_outside(error: Exception):
    with recording() as record, pytest.raises(type(error)):
        await raising(error).get(JIRA)
    assert record.cause == "outside"


@pytest.mark.parametrize(
    "error",
    [httpx.PoolTimeout("full"), httpx.UnsupportedProtocol("ftp"), httpx.LocalProtocolError("bad")],
)
async def test_a_call_that_never_left_us_stays_ours(error: Exception):
    with recording() as record, pytest.raises(type(error)):
        await raising(error).get(JIRA)
    assert record.cause == "ours"


async def test_a_call_our_own_time_limit_cut_off_makes_it_outside():
    async def hangs(_: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        raise AssertionError

    client = OutsideClient(transport=httpx.MockTransport(hangs))
    with recording() as record, pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await client.get(JIRA)
    assert record.cause == "outside"


async def test_a_call_made_in_a_task_the_request_started_counts():
    client = answering(503)
    with recording() as record:
        await asyncio.gather(client.get(JIRA), client.get(JIRA))
    assert record.cause == "outside"


async def test_requests_at_the_same_time_do_not_mix():
    async def request(client: OutsideClient) -> str:
        with recording() as record:
            await client.get(JIRA)
            await asyncio.sleep(0)
            return record.cause

    causes = await asyncio.gather(request(answering(503)), request(answering(200)))
    assert causes == ["outside", "ours"]


async def test_a_call_outside_any_request_records_nothing_and_still_answers():
    assert (await answering(503).get(JIRA)).status_code == 503


def test_a_part_nobody_has_connected_is_not_set_up_and_its_words_pass_through():
    with recording() as record:
        assert not_set_up("This platform is not connected to n8n.") == (
            "This platform is not connected to n8n."
        )
    assert record.cause == "not_set_up"


def test_own_time_is_the_request_s_time_less_what_it_waited():
    clock = Clock()
    record = RequestRecord(clock)
    clock.now += 1
    with recording(record), outside_call():
        clock.now += 10
    clock.now += 0.5
    assert record.own_seconds == pytest.approx(1.5)


def test_waits_that_overlap_are_taken_off_once():
    clock = Clock()
    record = RequestRecord(clock)
    with recording(record):
        with outside_call():
            clock.now += 2
            with outside_call():
                clock.now += 3
            clock.now += 1
        clock.now += 0.25
    assert record.own_seconds == pytest.approx(0.25)


def test_a_call_still_going_when_the_request_ends_takes_nothing_off():
    clock = Clock()
    record = RequestRecord(clock)
    with recording(record), outside_call():
        clock.now += 4
        assert record.own_seconds == pytest.approx(4)


class _Body(httpx.AsyncByteStream):
    def __init__(self, wait: Callable[[], None], cut: bool = False) -> None:
        self._wait = wait
        self._cut = cut

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b"one"
        self._wait()
        if self._cut:
            raise httpx.ReadTimeout("the body stopped")
        yield b"two"


async def test_the_wait_for_a_streamed_body_is_taken_off_too():
    clock = Clock()

    def wait() -> None:
        clock.now += 7

    client = OutsideClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=_Body(wait)))
    )
    record = RequestRecord(clock)
    with recording(record):
        async with client.stream("GET", JIRA) as response:
            chunks = [chunk async for chunk in response.aiter_bytes()]
    assert (chunks, record.cause) == ([b"one", b"two"], "ours")
    assert record.own_seconds == pytest.approx(0)


async def test_a_streamed_body_that_stops_makes_it_outside():
    cut = _Body(lambda: None, cut=True)
    client = OutsideClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=cut)))
    with recording() as record, pytest.raises(httpx.ReadTimeout):
        async with client.stream("GET", JIRA) as response:
            _ = [chunk async for chunk in response.aiter_bytes()]
    assert record.cause == "outside"
