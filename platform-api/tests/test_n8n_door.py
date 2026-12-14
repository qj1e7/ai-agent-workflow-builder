import asyncio
import socket
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager

import httpx
import pytest
import uvicorn
from starlette.types import Receive, Scope, Send

from platform_api import serve
from platform_api.auth import ConfigError
from platform_api.n8n_door import N8N_ROUTES, N8nDoor, OnlyN8nRoutes, door_for
from platform_api.orchestration import n8n_calls_http
from platform_api.practice_jira import http as practice_jira_http
from platform_api.settings import BlocksApi, blocks_api_from_env, settings_from_env
from platform_api.wiring import n8n_keys
from tests.support import LOCAL_ENV

AT_THE_DOOR = {**LOCAL_ENV, "WAB_API_URL": "http://blocks-api:8001"}


def test_wab_api_url_names_the_door_n8n_calls():
    assert blocks_api_from_env(AT_THE_DOOR) == BlocksApi(
        "http://blocks-api:8001", "blocks-api", 8001
    )
    assert blocks_api_from_env(LOCAL_ENV) is None
    on_compose = {**AT_THE_DOOR, "WAB_API_OWN_NETWORK": "true"}
    assert blocks_api_from_env(on_compose) == BlocksApi(
        "http://blocks-api:8001", "blocks-api", 8001, own_network=True
    )
    with pytest.raises(ConfigError, match="WAB_API_OWN_NETWORK"):
        blocks_api_from_env({**AT_THE_DOOR, "WAB_API_OWN_NETWORK": "yes"})


@pytest.mark.parametrize(
    "url",
    [
        "http://blocks-api",
        "http://blocks-api:8000",
        "https://blocks-api:8001",
        "http://blocks-api:8001/internal",
        "http://blocks-api:8001?x=1",
        "http://blocks-api:99999",
    ],
)
def test_wab_api_url_is_plain_http_on_a_port_of_its_own_with_no_path(url: str):
    with pytest.raises(ConfigError, match="WAB_API_URL"):
        blocks_api_from_env({**LOCAL_ENV, "WAB_API_URL": url})


def test_platform_api_listens_on_the_door_s_port_too_only_when_there_is_one():
    assert serve.ports(LOCAL_ENV) == [8000]
    assert serve.ports(AT_THE_DOOR) == [8000, 8001]


def test_a_request_is_n8n_s_on_the_door_s_port_or_at_the_door_s_address_on_any_port():
    door = N8nDoor(8001, frozenset({"172.20.0.5"}))
    assert door.came_through(("172.19.0.4", 8001))
    assert door.came_through(("172.20.0.5", 8000))
    assert door.came_through(("172.20.0.5", 22))
    assert not door.came_through(("172.19.0.4", 8000))
    assert not door.came_through(None)


def test_the_door_s_address_is_platform_api_s_own_and_never_loopback():
    def lookup(host: str) -> list[str]:
        assert host == "blocks-api"
        return ["172.20.0.5", "127.0.0.1", "10.9.9.9", "::1"]

    def own(address: str) -> bool:
        return address in {"172.20.0.5", "127.0.0.1", "::1"}

    door = door_for(COMPOSE, lookup, own)
    assert door == N8nDoor(8001, frozenset({"172.20.0.5"}))


COMPOSE = BlocksApi("http://blocks-api:8001", "blocks-api", 8001, own_network=True)


def nowhere(host: str) -> list[str]:
    raise socket.gaierror("no such name")


def test_on_container_apps_the_port_alone_is_the_door_and_no_name_is_looked_up():
    def never(host: str) -> list[str]:
        raise AssertionError("Container Apps' name for platform-api is not an address of its own")

    door = door_for(BlocksApi("http://platform-api:8001", "platform-api", 8001), never)
    assert door == N8nDoor(8001, frozenset())


@pytest.mark.parametrize(
    ("lookup", "own"),
    [(nowhere, lambda address: True), (lambda host: ["172.20.0.5"], lambda address: False)],
)
def test_on_a_network_of_its_own_a_door_host_with_no_address_of_ours_stops_the_start(
    lookup: Callable[[str], list[str]], own: Callable[[str], bool]
):
    with pytest.raises(ConfigError, match="blocks-api"):
        door_for(COMPOSE, lookup, own)


def test_the_door_lets_in_the_prefixes_of_the_routers_n8n_calls():
    assert (
        n8n_calls_http.router.prefix + "/",
        practice_jira_http.API.split("api/")[0],
    ) == N8N_ROUTES


async def echo(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": scope["path"].encode()})


N8N_PATHS = (
    "/internal/v1/n8n/options",
    "/internal/v1/n8n/calls/record",
    "/practice-jira/rest/api/2/search",
    "/practice-jira/rest/api/3/issue/MOCK-1",
)
OTHER_PATHS = (
    "/api/v1/me",
    "/api/v1/setup-approvals/sa_1/decisions",
    "/healthz",
    "/openapi.json",
    "/docs",
    "/internal/v1/runs/run_1/steps/check",
    "/internal/v1/n8nx/options",
    "/internal/v1/n8n",
    "//internal/v1/n8n/options",
    "/practice-jira/browse/MOCK-1",
    "/api/v1/dev/practice-jira/answering",
    "/api/v1/dev/practice-jira/fields",
)


def door_client(server: tuple[str, int]) -> httpx.AsyncClient:
    door = OnlyN8nRoutes(echo, N8nDoor(8001, frozenset({"172.20.0.5"})))

    async def at(scope: Scope, receive: Receive, send: Send) -> None:
        await door({**scope, "server": server}, receive, send)

    return httpx.AsyncClient(transport=httpx.ASGITransport(at))


def written(path: str) -> httpx.URL:
    """The path as written, which httpx would read as a host after a double slash."""
    return httpx.URL("http://blocks-api:8001").copy_with(raw_path=path.encode())


@pytest.mark.anyio
@pytest.mark.parametrize("path", N8N_PATHS)
async def test_the_door_lets_in_only_what_n8n_calls(path: str):
    async with door_client(("172.19.0.4", 8001)) as client:
        answer = await client.get(written(path))
    assert (answer.status_code, answer.text) == (200, path)


@pytest.mark.anyio
@pytest.mark.parametrize("path", OTHER_PATHS)
@pytest.mark.parametrize("server", [("172.19.0.4", 8001), ("172.20.0.5", 8000)])
async def test_the_door_answers_anything_else_not_found_whatever_host_it_names(
    path: str, server: tuple[str, int]
):
    async with door_client(server) as client:
        answer = await client.get(
            written(path), headers={"Host": "platform-api:8000", "X-Dev-User": "bob"}
        )
    assert answer.status_code == 404
    assert answer.json() == {"detail": "Not Found"}


@pytest.mark.anyio
@pytest.mark.parametrize("path", OTHER_PATHS)
async def test_everyone_else_is_let_through(path: str):
    async with door_client(("172.19.0.4", 8000)) as client:
        answer = await client.get(written(path))
    assert (answer.status_code, answer.text) == (200, path)


@asynccontextmanager
async def serving(door: N8nDoor, listeners: Sequence[socket.socket]) -> AsyncIterator[None]:
    config = uvicorn.Config(OnlyN8nRoutes(echo, door), lifespan="off", log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=list(listeners)))
    try:
        while not server.started:
            await asyncio.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        await task


@pytest.mark.anyio
async def test_under_uvicorn_the_door_is_the_port_and_address_a_connection_came_in_on():
    """The door reads the address and port the connection reached, which uvicorn takes from the
    socket, so a Host header a block writes changes nothing."""
    people = socket.create_server(("0.0.0.0", 0))
    door = socket.create_server(("0.0.0.0", 0))
    people_port, door_port = people.getsockname()[1], door.getsockname()[1]
    spoofed = {"Host": f"platform-api:{people_port}", "X-Dev-User": "bob"}
    async with serving(N8nDoor(door_port, frozenset()), [people, door]), httpx.AsyncClient() as c:
        assert (await c.get(f"http://127.0.0.1:{people_port}/api/v1/me")).status_code == 200
        at_door = await c.get(f"http://127.0.0.1:{door_port}/api/v1/me", headers=spoofed)
        assert at_door.status_code == 404
        n8n_s = await c.get(f"http://127.0.0.1:{door_port}/internal/v1/n8n/options")
        assert n8n_s.status_code == 200

    people = socket.create_server(("0.0.0.0", 0))
    people_port = people.getsockname()[1]
    async with (
        serving(N8nDoor(door_port, frozenset({"127.0.0.1"})), [people]),
        httpx.AsyncClient() as c,
    ):
        assert (await c.get(f"http://127.0.0.1:{people_port}/api/v1/me")).status_code == 404


def test_the_practice_jira_key_n8n_s_jira_block_reads_with_points_at_the_door():
    at_the_door = n8n_keys(settings_from_env(AT_THE_DOOR))["jira"]
    assert at_the_door.data["domain"] == "http://blocks-api:8001/practice-jira"
    assert at_the_door.asks == "http://platform-api:8000/practice-jira"
    without = n8n_keys(settings_from_env(LOCAL_ENV))["jira"]
    assert without.data["domain"] == "http://platform-api:8000/practice-jira"
