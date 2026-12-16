"""Two copies of platform-api, as an Azure deploy runs for a moment, on one database and one fake
n8n (#514). The sweep deletes every key the platform has no record of, so while one copy makes,
tries or records a key, no sweep of the other may look."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, LiteralString

import psycopg
import pytest

from platform_api.db import Database
from platform_api.orchestration import n8n_credentials
from platform_api.orchestration.key_tests import Passed
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n import N8nCredential
from platform_api.orchestration.n8n_credentials import PlatformKeys, Put, Putting
from platform_api.orchestration.since_it_worked import SinceItWorked
from platform_api.settings import KeySystem, N8nKey
from tests.conftest import PostgresUrls
from tests.fake_n8n import FakeN8n
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for
from tests.test_system_keys import Outside

pytestmark = pytest.mark.anyio

SLACK_GIVEN = N8nKey("slackApi", {"accessToken": "a-test-token"}, "https://slack.com/api")
ADMINS_KEY = Putting(
    "zendesk",
    "Zendesk",
    "zendeskApi",
    {"subdomain": "acme", "email": "ops@example.test", "apiToken": "a-test-token"},
    "https://acme.zendesk.com",
    "ops@example.test",
    "alice",
)


@dataclass
class Copies:
    """Copies of platform-api, each with its own pool, in front of one n8n and one database."""

    postgres: PostgresUrls
    n8n: FakeN8n = field(default_factory=FakeN8n)
    opened: list[tuple[Database, PlatformKeys]] = field(
        default_factory=list[tuple[Database, PlatformKeys]]
    )

    async def another(self, given: Mapping[KeySystem, N8nKey] | None = None) -> PlatformKeys:
        db = Database(self.postgres.contexts)
        await db.open()

        async def home() -> str:
            return PLATFORM_PROJECT

        keys = PlatformKeys(
            db,
            api_for(self.n8n),
            given or {},
            KeyBox("a-test-sealing-secret"),
            home,
            outside=Outside().client(),
        )
        self.opened.append((db, keys))
        return keys

    async def asks(self, query: LiteralString) -> list[Any]:
        """What PostgreSQL's superuser reads, who may also end another's connection."""
        async with await psycopg.AsyncConnection.connect(
            self.postgres.superuser.rsplit("/", 1)[0] + "/platform", autocommit=True
        ) as conn:
            return [row[0] for row in await (await conn.execute(query)).fetchall()]

    async def waits_or_ends(self, task: asyncio.Task[Any]) -> None:
        """Until the task ended, or PostgreSQL has a connection waiting for a lock."""
        async with asyncio.timeout(10):
            while not task.done() and not await self.asks(
                "SELECT pid FROM pg_locks WHERE NOT granted"
            ):
                await asyncio.sleep(0.01)


@pytest.fixture
async def copies(postgres: PostgresUrls, db: Database) -> AsyncIterator[Copies]:
    copies = Copies(postgres)
    yield copies
    for opened, keys in copies.opened:
        await keys.close()
        await opened.close()


def after_create(
    keys: PlatformKeys, then: Callable[[str], Awaitable[None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs `then` with each key's id once n8n holds it, before the copy that made it goes on."""
    api = keys._api  # pyright: ignore[reportPrivateUsage]
    assert api is not None
    create = api.create_credential

    async def made(*args: Any) -> N8nCredential:
        found = await create(*args)
        await then(found.id)
        return found

    monkeypatch.setattr(api, "create_credential", made)


@pytest.mark.parametrize("trial", [True, False], ids=["the key it tries", "the key it keeps"])
async def test_a_key_an_admin_saves_outlives_the_sweep_of_another_copy(
    copies: Copies, monkeypatch: pytest.MonkeyPatch, trial: bool
):
    saving, sweeping = await copies.another(), await copies.another()
    sweeps: list[asyncio.Task[Any]] = []

    async def the_other_sweeps(key: str) -> None:
        if key.startswith(n8n_credentials.TRYING) is trial:
            sweeps.append(asyncio.create_task(sweeping.sweep()))
            await copies.waits_or_ends(sweeps[0])

    after_create(saving, the_other_sweeps, monkeypatch)
    put = await saving.put(ADMINS_KEY)

    assert put == Put(Passed()), "the Admin hears what n8n's test said"
    assert await asyncio.gather(*sweeps) == [[]], "and the sweep deleted nothing"
    [kept] = copies.n8n.credentials
    assert set(await sweeping.made()) == {kept}


async def test_a_key_one_copy_s_sweep_makes_outlives_the_sweep_of_another(
    copies: Copies, monkeypatch: pytest.MonkeyPatch
):
    given: Mapping[KeySystem, N8nKey] = {"slack": SLACK_GIVEN}
    making, sweeping = await copies.another(given), await copies.another(given)
    await making.adopt()
    sweeps: list[asyncio.Task[Any]] = []

    async def the_other_sweeps(_: str) -> None:
        sweeps.append(asyncio.create_task(sweeping.sweep()))
        await copies.waits_or_ends(sweeps[0])

    after_create(making, the_other_sweeps, monkeypatch)
    copies.n8n.calls.clear()
    await making.sweep()

    assert await asyncio.gather(*sweeps) == [[]]
    assert not [c for c in copies.n8n.calls if c.startswith("DELETE")]
    assert set(await sweeping.made()) == set(copies.n8n.credentials) == {"wab-slack-send"}


async def lines(db: Database) -> list[tuple[str, ...] | None]:
    """What each line of the settings history about a key says changed."""
    found = await SinceItWorked(db, None).saves(datetime(2020, 1, 1, tzinfo=UTC))
    return [getattr(each, "parts", None) for each in found]


@pytest.mark.parametrize("comes", [True, False], ids=["added", "removed"])
async def test_two_copies_that_start_together_write_one_line_for_a_key(
    copies: Copies, db: Database, monkeypatch: pytest.MonkeyPatch, comes: bool
):
    given: Mapping[KeySystem, N8nKey] = {"slack": SLACK_GIVEN}
    if not comes:
        await (await copies.another(given)).adopt()
    before = await lines(db)
    first, second = [await copies.another(given if comes else {}) for _ in range(2)]
    history = n8n_credentials._history  # pyright: ignore[reportPrivateUsage]
    record = history.record_systems_change
    starts: list[asyncio.Task[None]] = []

    async def the_other_starts(*args: Any, **named: Any) -> None:
        if not starts:
            starts.append(asyncio.create_task(second.adopt()))
            await copies.waits_or_ends(starts[0])
        await record(*args, **named)

    monkeypatch.setattr(history, "record_systems_change", the_other_starts)
    await first.adopt()
    await asyncio.gather(*starts)

    assert await lines(db) == [() if comes else ("removed",), *before]
