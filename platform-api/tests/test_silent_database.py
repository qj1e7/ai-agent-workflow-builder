"""A network that goes silent tells neither side. A database call gives up then, and a connection
that only listens lives on."""

import asyncio
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from platform_api.db import Database
from platform_api.settings import CONTEXTS, DatabaseUrls
from tests.conftest import PostgresUrls

pytestmark = pytest.mark.anyio


class Wire:
    """The network to PostgreSQL. Cut, it takes what each side sends and delivers none of it."""

    def __init__(self) -> None:
        self.cut = False

    async def _carry(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with suppress(ConnectionError):
            while data := await reader.read(65536):
                if not self.cut:
                    writer.write(data)
        writer.close()

    @asynccontextmanager
    async def laid(self, urls: DatabaseUrls) -> AsyncGenerator[DatabaseUrls]:
        there = urlsplit(urls.orchestration)

        async def connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            answers, asks = await asyncio.open_connection(there.hostname, there.port)
            await asyncio.gather(self._carry(reader, asks), self._carry(answers, writer))

        server = await asyncio.start_server(connected, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        def by_wire(url: str) -> str:
            parts = urlsplit(url)
            people = parts.netloc.rpartition("@")[0]
            return urlunsplit(parts._replace(netloc=f"{people}@127.0.0.1:{port}"))

        yield DatabaseUrls(**{each: by_wire(urls.for_context(each)) for each in CONTEXTS})
        server.close()


async def test_a_call_gives_up_once_the_network_is_silent_and_the_next_one_works(
    postgres: PostgresUrls,
):
    wire = Wire()
    async with wire.laid(postgres.contexts) as urls:
        db = Database(urls, pool_size=1, answers_within=0.5)
        await db.open()
        # psycopg itself gives the server ten more seconds to take back what it was asked.
        async with asyncio.timeout(15):
            with pytest.raises(psycopg.OperationalError, match="didn’t answer"):
                async with db.transaction("orchestration") as uow:
                    wire.cut = True
                    await uow.conn.execute("SELECT 1")
        wire.cut = False
        async with asyncio.timeout(15), db.transaction("orchestration") as uow:
            assert await (await uow.conn.execute("SELECT 1 AS one")).fetchone() == {"one": 1}
        await db.close()


async def test_a_connection_that_listens_longer_than_a_call_may_take_still_hears(
    postgres: PostgresUrls,
):
    db = Database(postgres.contexts, answers_within=0.3)
    await db.open()
    async with db.connection("monitoring") as conn:
        await conn.set_autocommit(True)
        await conn.execute("LISTEN still_here")

        async def speak() -> None:
            await asyncio.sleep(1)
            async with db.transaction("monitoring") as uow:
                await uow.conn.execute("SELECT pg_notify('still_here', 'hello')")

        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            tasks.create_task(speak())
            heard = [notice.payload async for notice in conn.notifies(stop_after=1)]
        assert heard == ["hello"]
    await db.close()


async def test_the_operating_system_asks_after_a_quiet_connection(postgres: PostgresUrls):
    db = Database(postgres.contexts)
    await db.open()
    async with db.connection("monitoring") as conn:
        kept = socket.socket(fileno=conn.fileno())
        try:
            assert kept.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
            assert kept.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL) == 10
        finally:
            kept.detach()
    await db.close()
