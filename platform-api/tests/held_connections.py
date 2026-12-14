"""Whether the task that runs now holds a database connection, for tests that prove the live
check never waits on Jira while it holds one (#495, ADR 0067, section 5).

`tracked` counts each connection a task takes, through a transaction or a workflow's lock too,
in a context variable, so a task it starts sees its count. `asked_free` fails a test whose write
check is asked while one is held."""

from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Any

import pytest

from platform_api.builder.checks_before_deploy import LiveLine, WriteChecks, WriteReading
from platform_api.db import Connection, Database
from platform_api.settings import Context

HELD: ContextVar[int] = ContextVar("held_connections", default=0)


@contextmanager
def tracked() -> Iterator[None]:
    """Counts the connections each task holds while the block runs."""
    taking = Database.connection

    @asynccontextmanager
    async def connection(self: Database, context: Context) -> AsyncIterator[Connection]:
        token = HELD.set(HELD.get() + 1)
        try:
            async with taking(self, context) as conn:
                yield conn
        finally:
            HELD.reset(token)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Database, "connection", connection)
        yield


class AskedFree:
    """A write check that fails the test when it is asked while a connection is held, and keeps
    each set of lines it was asked about."""

    def __init__(self, writes: WriteChecks) -> None:
        self.writes = writes
        self.asked: list[list[LiveLine]] = []

    def write_lines(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        return self.writes.write_lines(document)

    async def check_writes(
        self, lines: Sequence[LiveLine], *, fresh: bool = False
    ) -> Sequence[WriteReading]:
        assert HELD.get() == 0, "the live check was asked while a database connection was held"
        self.asked.append(list(lines))
        return await self.writes.check_writes(lines, fresh=fresh)
