"""The one port to the sandbox n8n's editor passes bytes to its one target and nowhere else."""

import argparse
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from platform_api.orchestration.sandbox_editor import Address, Forward, address

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def echo() -> AsyncIterator[tuple[Address, list[bytes]]]:
    """n8n's editor stands in as a server that answers each line it gets, and keeps them."""
    seen: list[bytes] = []

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            seen.append(line)
            writer.write(b"editor says " + line)
            await writer.drain()
        writer.write(b"bye\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    async with server:
        yield Address("127.0.0.1", server.sockets[0].getsockname()[1]), seen


@asynccontextmanager
async def door(forward: Forward) -> AsyncIterator[Address]:
    server = await forward.serve(Address("localhost", 0))
    async with server:
        yield Address("127.0.0.1", server.sockets[0].getsockname()[1])


async def test_it_passes_each_way_and_lets_the_answer_finish_after_the_browser_is_done():
    async with echo() as (editor, seen), door(Forward(editor)) as at:
        reader, writer = await asyncio.open_connection(at.host, at.port)
        writer.write(b"GET /signin\n")
        await writer.drain()
        assert await reader.readline() == b"editor says GET /signin\n"
        writer.write_eof()
        assert await reader.readline() == b"bye\n"
        assert await reader.read() == b""
        writer.close()
    assert seen == [b"GET /signin\n"]


async def test_it_listens_only_at_the_listen_hosts_own_address():
    async with echo() as (editor, _):
        server = await Forward(editor).serve(Address("localhost", 0))
        async with server:
            assert {s.getsockname()[0] for s in server.sockets} == {"127.0.0.1"}


async def test_an_editor_that_does_not_answer_closes_the_browsers_connection():
    closed = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = closed.sockets[0].getsockname()[1]
    closed.close()
    await closed.wait_closed()
    async with door(Forward(Address("127.0.0.1", port))) as at:
        reader, writer = await asyncio.open_connection(at.host, at.port)
        assert await asyncio.wait_for(reader.read(), 5) == b""
        writer.close()


async def test_connections_past_the_limit_are_closed_and_the_rest_still_pass():
    async with echo() as (editor, _), door(Forward(editor, limit=1)) as at:
        first_reader, first = await asyncio.open_connection(at.host, at.port)
        first.write(b"one\n")
        await first.drain()
        assert await first_reader.readline() == b"editor says one\n"
        second_reader, second = await asyncio.open_connection(at.host, at.port)
        assert await asyncio.wait_for(second_reader.read(), 5) == b""
        first.write(b"two\n")
        await first.drain()
        assert await first_reader.readline() == b"editor says two\n"
        first.close()
        second.close()


async def test_a_quiet_connection_is_closed():
    async with echo() as (editor, _), door(Forward(editor, idle=0.2)) as at:
        reader, writer = await asyncio.open_connection(at.host, at.port)
        assert await asyncio.wait_for(reader.read(), 5) == b""
        writer.close()


@pytest.mark.parametrize("text", ["n8n", "n8n:", ":5678", "n8n:http", "n8n:0", "n8n:70000"])
def test_an_address_needs_a_host_and_a_port(text: str):
    with pytest.raises(argparse.ArgumentTypeError):
        address(text)


def test_an_address_is_read():
    assert address("n8n:5678") == Address("n8n", 5678)
