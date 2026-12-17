import asyncio
import hashlib
import weakref
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from psycopg import AsyncConnection, Notify, OperationalError, sql
from psycopg.abc import PQGen
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from platform_api.settings import CONTEXTS, Context, DatabaseUrls

ROLE_OWNER = "wab_owner"
ROLES: Mapping[Context, str] = {
    "builder": "wab_builder",
    "orchestration": "wab_orchestration",
    "monitoring": "wab_monitoring",
}
PLATFORM_DATABASE = "platform"

type Clock = Callable[[], datetime]
type Connection = AsyncConnection[DictRow]

ANSWERS_WITHIN = 600.0
"""Seconds. No real call comes near it, not even one that waits for a lock."""
KEPT_ALIVE = {
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 60_000,
}
"""When the network drops a connection without a word, the operating system finds out within about
a minute, for a connection that only listens too. Left alone, Linux takes two hours for a quiet one
and a quarter of an hour for a call under way."""


class Answered(AsyncConnection[DictRow]):
    """A connection whose every call ends within `answers_within`, even when the network keeps the
    connection open and delivers nothing. Listening has no end."""

    answers_within: float | None = ANSWERS_WITHIN

    async def wait[T](
        self, gen: PQGen[T], interval: float = 0.1, timeout: float | None = None
    ) -> T:
        limit = asyncio.timeout(self.answers_within)
        try:
            async with limit:
                return await super().wait(gen, interval=interval, timeout=timeout)
        except TimeoutError as error:
            if not limit.expired():
                raise
            raise OperationalError("The database didn’t answer in time.") from error

    async def notifies(
        self, *, timeout: float | None = None, stop_after: int | None = None
    ) -> AsyncGenerator[Notify]:
        within, self.answers_within = self.answers_within, None
        try:
            async with aclosing(super().notifies(timeout=timeout, stop_after=stop_after)) as heard:
                async for notice in heard:
                    yield notice
        finally:
            self.answers_within = within


def utcnow() -> datetime:
    return datetime.now(UTC)


def json(value: object) -> Jsonb:
    return Jsonb(value)


@dataclass(frozen=True)
class UnitOfWork:
    conn: Connection
    now: datetime


class Database:
    def __init__(
        self,
        urls: DatabaseUrls,
        clock: Clock = utcnow,
        pool_size: int = 8,
        answers_within: float = ANSWERS_WITHIN,
    ) -> None:
        self._urls = urls
        self._pool_size = pool_size
        self._answers_within = answers_within
        self._clock = clock
        self._pools: dict[Context, AsyncConnectionPool[Connection]] = {}
        self._turns: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        self._nesting = {context: asyncio.Semaphore(max(1, pool_size // 2)) for context in CONTEXTS}

    @property
    def clock(self) -> Clock:
        return self._clock

    async def _limit(self, conn: Connection) -> None:
        assert isinstance(conn, Answered)
        conn.answers_within = self._answers_within

    async def open(self) -> None:
        for context in CONTEXTS:
            pool: AsyncConnectionPool[Connection] = AsyncConnectionPool(
                self._urls.for_context(context),
                open=False,
                min_size=1,
                max_size=self._pool_size,
                connection_class=Answered,
                configure=self._limit,
                kwargs={"row_factory": dict_row, **KEPT_ALIVE},
            )
            await pool.open(wait=True, timeout=30)
            self._pools[context] = pool

    async def close(self) -> None:
        for pool in self._pools.values():
            await pool.close()
        self._pools.clear()

    @asynccontextmanager
    async def connection(self, context: Context) -> AsyncGenerator[Connection]:
        async with self._pools[context].connection() as conn:
            yield conn

    @asynccontextmanager
    async def transaction(self, context: Context) -> AsyncGenerator[UnitOfWork]:
        async with self.connection(context) as conn, conn.transaction():
            yield UnitOfWork(conn, self._clock())

    @asynccontextmanager
    async def nesting(self, context: Context) -> AsyncGenerator[UnitOfWork]:
        """A transaction whose holder takes one more connection of the same pool at a time before
        it ends, as a block's call does when it checks the version it runs: the systems held now
        are read on a connection of their own. At most half the pool's connections are held so in
        this process, and the rest wait their turn before they take one, so the one more each
        holder asks for is soon free. Without the turn, as many calls at once as the pool holds
        each held one and waited for another, and none moved until PoolTimeout (#506's load test).

        Take it only where no turn is held yet: a holder waiting for a second turn could wait
        forever."""
        async with self._nesting[context], self.transaction(context) as uow:
            yield uow

    @asynccontextmanager
    async def holding(self, context: Context, use_case_id: str) -> AsyncGenerator[UnitOfWork]:
        """A transaction that holds the workflow's lock alone (`hold_workflow`). Requests for
        the same lock wait their turn in this process before they take a connection, so none
        holds one of the pool's connections while it waits for a holder that still needs more
        (I20)."""
        turn = self._turns.setdefault(use_case_id, asyncio.Lock())
        async with turn, self.transaction(context) as uow:
            await hold_workflow(uow.conn, use_case_id, alone=True)
            yield uow


def create_roles_sql(passwords: Mapping[str, str]) -> list[sql.Composed]:
    statements: list[sql.Composed] = []
    for role in (ROLE_OWNER, *ROLES.values()):
        statements.append(
            sql.SQL(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {name}) "
                "THEN CREATE ROLE {role} LOGIN PASSWORD {password}; "
                "ELSE ALTER ROLE {role} WITH LOGIN PASSWORD {password}; END IF; END $$"
            ).format(
                name=sql.Literal(role),
                role=sql.Identifier(role),
                password=sql.Literal(passwords[role]),
            )
        )
    return statements


def workflow_lock_key(use_case_id: str) -> int:
    """The advisory lock key for one workflow. Both contexts derive it here, so they name the
    same lock."""
    digest = hashlib.blake2b(f"use_case:{use_case_id}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


async def hold_workflow(conn: Connection, use_case_id: str, *, alone: bool) -> None:
    """Orders a run's start against a pause or delete of its workflow (#56), until the
    transaction on conn ends. A start holds it shared, from the state read to the run insert,
    so starts don't wait for each other. A pause or delete holds it alone, so it waits for a
    start that has read the state, and a start waits for it, then reads the new state.

    Take it once per start, on one connection. A second request for it on another connection
    queues behind a pause that is already waiting, and neither ever moves. It works only because
    every context's database URL names the same PostgreSQL database, so they share its locks."""
    take = "pg_advisory_xact_lock" if alone else "pg_advisory_xact_lock_shared"
    await conn.execute(f"SELECT {take}(%s)", (workflow_lock_key(use_case_id),))
