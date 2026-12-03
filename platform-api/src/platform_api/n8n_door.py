"""The door n8n's blocks reach platform-api through (DG-NET).

platform-api also listens on WAB_API_URL's port, and a request that comes in on it is n8n's. On a
compose stack WAB_API_URL's host is platform-api's name on a network it shares with n8n alone, so
a request to platform-api's address there is n8n's on any port too. At the door a request gets
only the routes n8n calls, and Not Found for any other. The practice Jira's own gate refuses a
write there, as its key only browses.

n8n's SSRF protection lets a block call that host by name and checks the address the block calls,
never the Host header it writes. So the door goes by the address and port the connection reached,
which uvicorn reads from the socket, and a block can't name its way past it.

On Container Apps the door is the port alone. A block can still reach the public listener through
the environment's ingress, as anyone on the internet can, and Entra sign-in guards every person's
route there (infra/envs/dev/main.tf, callers_need_a_key)."""

import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from ipaddress import ip_address

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from platform_api.auth import ConfigError
from platform_api.settings import BlocksApi

N8N_ROUTES = ("/internal/v1/n8n/", "/practice-jira/rest/")
"""Our blocks' routes, and the practice Jira's API, which n8n's own Jira block reads with its
browse-only key (wiring.n8n_keys)."""


@dataclass(frozen=True)
class N8nDoor:
    port: int
    addresses: frozenset[str]
    """platform-api's own addresses that WAB_API_URL's host names, never loopback."""

    def came_through(self, server: Sequence[object] | None) -> bool:
        """`server` is the ASGI scope's: the address and port the connection reached."""
        if not server:
            return False
        return server[1] == self.port or server[0] in self.addresses

    def __str__(self) -> str:
        at = "".join(f", and every port at {address}" for address in sorted(self.addresses))
        return f"n8n's door: port {self.port}{at}"


def _lookup(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


def _own(address: str) -> bool:
    """Only an address of this machine's own can be bound."""
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.bind((address, 0))
    except OSError:
        return False
    return True


def door_for(
    api: BlocksApi,
    lookup: Callable[[str], list[str]] = _lookup,
    own: Callable[[str], bool] = _own,
) -> N8nDoor:
    if not api.own_network:
        return N8nDoor(api.port, frozenset())
    try:
        found = lookup(api.host)
    except OSError:
        found = []
    mine = {address for address in found if not ip_address(address).is_loopback and own(address)}
    if not mine:
        raise ConfigError(
            f"WAB_API_URL's host {api.host} names no address of platform-api's own, so a block "
            "could reach every route at it. Put platform-api on a network it shares with n8n "
            "alone, under that name."
        )
    return N8nDoor(api.port, frozenset(mine))


class OnlyN8nRoutes:
    def __init__(self, app: ASGIApp, door: N8nDoor) -> None:
        self.app = app
        self.door = door

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] in ("http", "websocket")
            and self.door.came_through(scope.get("server"))
            and not scope["path"].startswith(N8N_ROUTES)
        ):
            if scope["type"] == "http":
                await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
            else:
                await WebSocketClose()(scope, receive, send)
            return
        await self.app(scope, receive, send)
