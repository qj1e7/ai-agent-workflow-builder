"""platform-api's command. uvicorn listens on PLATFORM_API_PORT for everyone and, with
WAB_API_URL set, on its port too, for n8n alone (n8n_door). One app serves both."""

import os
import socket
from collections.abc import Mapping

import uvicorn

from platform_api.settings import PLATFORM_API_PORT, blocks_api_from_env

EVENT_LOOP = "asyncio:SelectorEventLoop"


def ports(env: Mapping[str, str]) -> list[int]:
    api = blocks_api_from_env(env)
    return [PLATFORM_API_PORT] if api is None else [PLATFORM_API_PORT, api.port]


def main() -> None:
    listeners = [
        socket.create_server(("0.0.0.0", port), backlog=2048) for port in ports(os.environ)
    ]
    uvicorn.Server(config()).run(sockets=listeners)


def config() -> uvicorn.Config:
    # On Windows uvicorn picks the ProactorEventLoop, which psycopg's async mode refuses.
    return uvicorn.Config("platform_api.app:create_app", factory=True, loop=EVENT_LOOP)


if __name__ == "__main__":
    main()
