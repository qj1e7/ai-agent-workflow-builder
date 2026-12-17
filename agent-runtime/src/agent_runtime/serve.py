"""agent-runtime's command. uvicorn listens on API_PORT for platform-api and, with WAB_METRICS_KEY
set, on METRICS_PORT too, for Prometheus alone (metrics). One app serves both."""

import os
import socket
from collections.abc import Mapping

import uvicorn

from agent_runtime.api import metrics_key_from_env
from agent_runtime.metrics import METRICS_PORT

API_PORT = 8100


def ports(env: Mapping[str, str]) -> list[int]:
    return [API_PORT] if metrics_key_from_env(env) is None else [API_PORT, METRICS_PORT]


def main() -> None:
    listeners = [
        socket.create_server(("0.0.0.0", port), backlog=2048) for port in ports(os.environ)
    ]
    uvicorn.Server(uvicorn.Config("agent_runtime.api:create_app", factory=True)).run(
        sockets=listeners
    )


if __name__ == "__main__":
    main()
