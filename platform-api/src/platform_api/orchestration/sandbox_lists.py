"""The sandbox editor's lists for our blocks (DG12). People build in the sandbox n8n's editor, where
our blocks list the team's places, agents and writes by name. The simulation gateway answers those
lists there, but reaches no real system and holds no key. So platform-api reads them as its own
editor's lists, with the platform's keys and settings, and sends them over the link.

The gateway keeps the lists in memory, so they go again at every tick: a change shows within a
tick, and so do the lists after the gateway restarts.
"""

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from datetime import timedelta
from typing import Final, Protocol

from platform_api.orchestration.n8n_calls import EditorList
from platform_api.orchestration.simulation_driver import SandboxDidntAnswer

log = logging.getLogger(__name__)

SEND_EVERY: Final = timedelta(minutes=1)


class Catalog(Protocol):
    async def editor_lists(self) -> list[EditorList]: ...


class ListsGateway(Protocol):
    async def send_editor_lists(self, lists: Sequence[EditorList]) -> SandboxDidntAnswer | None: ...


class SandboxLists:
    def __init__(self, catalog: Catalog, gateway: ListsGateway) -> None:
        self._catalog = catalog
        self._gateway = gateway

    async def send(self) -> bool:
        """Whether the gateway took the lists as the catalog answers them now."""
        return await self._gateway.send_editor_lists(await self._catalog.editor_lists()) is None

    async def send_forever(self, stop: asyncio.Event, every: timedelta = SEND_EVERY) -> None:
        taken = True
        while not stop.is_set():
            try:
                sent = await self.send()
            except Exception:
                log.exception("the editor's lists could not be read")
                sent = False
            if taken and not sent:
                log.warning("the simulation gateway did not take the editor's lists")
            taken = sent
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())
