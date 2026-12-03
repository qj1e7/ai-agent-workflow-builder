"""platform-api sends the lists n8n's editor shows for our blocks to the simulation gateway, so the
sandbox editor lists the team's places by name while the gateway reaches no real system (DG12).
The gateway keeps them in memory, so they go again at every tick, and a restart costs one tick."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta

import pytest

from platform_api.orchestration.n8n_calls import EditorList, NodeOption
from platform_api.orchestration.sandbox_lists import SandboxLists
from platform_api.orchestration.simulation_driver import SandboxDidntAnswer
from platform_api.wiring import sandbox_lists_for

pytestmark = pytest.mark.anyio

PLACES = EditorList("places", {"source": "jira_tickets"}, (NodeOption("SUP", "Support"),))
AGENTS = EditorList("agents", {}, (NodeOption("crd_compare", "Compare"),))
TICK = timedelta(milliseconds=5)


@dataclass
class FakeCatalog:
    lists: list[EditorList] = field(default_factory=lambda: [PLACES, AGENTS])
    fails: int = 0

    async def editor_lists(self) -> list[EditorList]:
        if self.fails:
            self.fails -= 1
            raise RuntimeError("the database did not answer")
        return list(self.lists)


@dataclass
class FakeGateway:
    down: int = 0
    sent: list[list[EditorList]] = field(default_factory=list[list[EditorList]])

    async def send_editor_lists(self, lists: Sequence[EditorList]) -> SandboxDidntAnswer | None:
        if self.down:
            self.down -= 1
            return SandboxDidntAnswer()
        self.sent.append(list(lists))
        return None


async def run_until(sender: SandboxLists, gateway: FakeGateway, sends: int) -> None:
    stop = asyncio.Event()
    task = asyncio.create_task(sender.send_forever(stop, every=TICK))
    async with asyncio.timeout(5):
        while len(gateway.sent) < sends:
            await asyncio.sleep(0.001)
    stop.set()
    await task


async def test_the_lists_go_to_the_gateway_as_the_catalog_answers_them():
    gateway = FakeGateway()
    assert await SandboxLists(FakeCatalog(), gateway).send() is True
    assert gateway.sent == [[PLACES, AGENTS]]


async def test_they_go_at_once_and_again_at_every_tick_until_stopped():
    catalog, gateway = FakeCatalog(), FakeGateway()
    sender = SandboxLists(catalog, gateway)
    await run_until(sender, gateway, 1)
    catalog.lists = [AGENTS]
    await run_until(sender, gateway, 3)
    assert gateway.sent[0] == [PLACES, AGENTS]
    assert gateway.sent[-1] == [AGENTS]


async def test_a_gateway_that_did_not_answer_gets_them_at_the_next_tick(
    caplog: pytest.LogCaptureFixture,
):
    gateway = FakeGateway(down=3)
    with caplog.at_level(logging.WARNING, "platform_api"):
        await run_until(SandboxLists(FakeCatalog(), gateway), gateway, 1)
    assert gateway.sent[0] == [PLACES, AGENTS]
    said = [r.getMessage() for r in caplog.records]
    assert said.count("the simulation gateway did not take the editor's lists") == 1


async def test_a_catalog_that_fails_stops_nothing():
    gateway = FakeGateway()
    await run_until(SandboxLists(FakeCatalog(fails=2), gateway), gateway, 1)
    assert gateway.sent[0] == [PLACES, AGENTS]


def test_the_lists_go_only_where_people_edit_in_a_linked_sandbox():
    catalog, gateway = FakeCatalog(), FakeGateway()
    assert isinstance(sandbox_lists_for(catalog, gateway, "sandbox"), SandboxLists)
    assert sandbox_lists_for(catalog, gateway, "none") is None
    assert sandbox_lists_for(catalog, None, "sandbox") is None
