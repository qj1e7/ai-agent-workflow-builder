"""platform-api's command. uvicorn listens on PLATFORM_API_PORT for everyone and, with
WAB_API_URL set, on its port too, for n8n alone (n8n_door). With WAB_METRICS_KEY set it also
listens on METRICS_PORT, for Prometheus alone (metrics). One app serves all three."""

import os
import socket
from collections.abc import Mapping

import uvicorn

from platform_api.company_certificates import trust_company_certificates
from platform_api.settings import (
    METRICS_PORT,
    PLATFORM_API_PORT,
    blocks_api_from_env,
    metrics_key_from_env,
    team_time_zone_from_env,
)

EVENT_LOOP = "asyncio:SelectorEventLoop"


def ports(env: Mapping[str, str]) -> list[int]:
    api = blocks_api_from_env(env)
    opened = [PLATFORM_API_PORT]
    if api is not None:
        opened.append(api.port)
    if metrics_key_from_env(env) is not None:
        opened.append(METRICS_PORT)
    return opened


def main() -> None:
    trust_company_certificates(os.environ, team_time_zone_from_env(os.environ))
    listeners = [
        socket.create_server(("0.0.0.0", port), backlog=2048) for port in ports(os.environ)
    ]
    uvicorn.Server(config()).run(sockets=listeners)


def config() -> uvicorn.Config:
    # On Windows uvicorn picks the ProactorEventLoop, which psycopg's async mode refuses.
    return uvicorn.Config("platform_api.app:create_app", factory=True, loop=EVENT_LOOP)


if __name__ == "__main__":
    main()
