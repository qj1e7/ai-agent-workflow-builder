from collections.abc import Iterable
from ipaddress import ip_address

import httpcore
import httpx
import pytest

from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
    host_of,
    platform_addresses,
)
from platform_api.settings import settings_from_env
from tests.support import LOCAL_ENV

STACK = {
    **LOCAL_ENV,
    "PUBLIC_BASE_URL": "http://localhost:8080",
    "DATABASE_URL_BUILDER": "postgresql://wab_builder:x@postgres:5432/platform",
    "DATABASE_URL_ORCHESTRATION": "postgresql://wab_orchestration:x@postgres:5432/platform",
    "DATABASE_URL_MONITORING": "postgresql://wab_monitoring:x@postgres:5432/platform",
    "COSMOS_ENDPOINT": "http://cosmos:8081",
    "COSMOS_KEY": "test-cosmos-key",
    "LANGFUSE_BASE_URL": "http://langfuse-web:3000",
    "LANGFUSE_PUBLIC_KEY": "pk",
    "LANGFUSE_SECRET_KEY": "sk",
    "SIMULATION_URL": "http://simulation-gateway:8600",
    "SIMULATION_START_SECRET": "s" * 32,
    "SANDBOX_ROUTES_SECRET": "r" * 32,
    "WAB_API_URL": "http://blocks-api:8001",
}
OWN = platform_addresses(settings_from_env(STACK))

SERVICES = (
    "postgres",
    "cosmos",
    "agent-runtime",
    "n8n",
    "platform-api",
    "langfuse-web",
    "simulation-gateway",
    "blocks-api",
)
LOOPBACK = (
    "localhost",
    "app.localhost",
    "http://127.0.0.1:5678/healthz",
    "127.0.0.2",
    "[::1]:5678",
    "::1",
    "0.0.0.0",
    "[::]",
    "2130706433",
    "0x7f.1",
    "017700000001",
    "::ffff:127.0.0.1",
    "host.docker.internal:8000",
)
LINK_LOCAL = ("169.254.1.2", "http://[fe80::1]/", "2002:a9fe:0102::1")
METADATA = (
    "http://169.254.169.254/metadata/instance?api-version=2021-02-01",
    "168.63.129.16",
    "[::ffff:a9fe:a9fe]",
    "64:ff9b::a83f:8110",
)
ELSEWHERE = (
    "10.0.0.1",
    "http://10.20.30.40:8080/api",
    "192.168.1.10:5432",
    "172.16.5.4",
    "https://jira.devnet.example",
    "https://api.github.com",
    "8.8.8.8",
    "mock-github",
    "postgresql://u:p@db.example:5432/app",
    "postgres://u:p@db.example/app?sslmode=require&connect_timeout=5&application_name=wab",
)
UNCLEAR = (
    "",
    "   ",
    "http://127.0.0.1\\@jira.example/",
    "http://jira.example\\@127.0.0.1/",
    "http://%31%32%37.0.0.1/",
    "http://%6c%6fcalhost/",
    "http://ⓛocalhost/",
    "http://ｌｏｃａｌｈｏｓｔ/",
    "http://loc­alhost/",
    "http://jira.exa\tmple/",
    "http://jira.example\n.evil/",
    "http://jira.example /",
    "http://jira.example\x00/",
    "http://127.0.0.1:80:80/",
    "http://[127.0.0.1]/",
    "http:/127.0.0.1/",
    "http:127.0.0.1",
    "postgresql://u@db1.example,127.0.0.1/app",
    "postgresql://u@/app?host=127.0.0.1",
    "postgresql://u@db.example/app?hostaddr=127.0.0.1",
    "postgresql://u@db.example/app?HOST=/var/run/postgresql",
    "postgresql://u@db.example/app#?host=127.0.0.1",
    "postgresql://u@db.example/app?service=elsewhere",
    "postgresql://u@db.example/app?%68ost=127.0.0.1",
    "postgres://u@db.example/app?hostaddr=127.0.0.1",
    "postgresql://db.example?sslmode=@127.0.0.1/app",
    "postgresql://a@127.0.0.1@db.example/app",
    "postgresql://u@db.example/app?options=-c%20x%3Dy",
    "postgresql:///app",
    "host=127.0.0.1 port=5432 dbname=app",
    "host=127.0.0.1",
    "db.example/app",
    "user@db.example",
)
"""Addresses with no single host that every reader reads the same way: a character a URL parser
drops, maps or reads as a slash, a host given twice, in a list or in the query as libpq allows, or
a form that is neither a URL nor a bare host and port."""

WHATWG = {
    "http://user@jira.example@127.0.0.1/": "127.0.0.1",
    "http://jira.example#@127.0.0.1": "jira.example",
    "http://jira.example?@127.0.0.1": "jira.example",
    "http://0x7f.1/": "127.0.0.1",
    "http://2130706433/": "127.0.0.1",
    "http://017700000001/": "127.0.0.1",
    "http://127.1/": "127.0.0.1",
    "http://[::ffff:7f00:1]/": "[::ffff:7f00:1]",
    "http://LOCALHOST./": "localhost.",
    "https://jira.example:8443/rest": "jira.example",
    "postgresql://u:p@db.example:5432/app": "db.example",
    "http://jira.example./": "jira.example.",
    "http://1.2.3.4./": "1.2.3.4",
    "http://jira.example:/": "jira.example",
    "HTTP://Jira.Example/": "jira.example",
    "http://127.0.0.1\\@jira.example/": "127.0.0.1",
    "http://jira.example\\@127.0.0.1/": "jira.example",
    "http://%31%32%37.0.0.1/": "127.0.0.1",
    "http://ⓛocalhost/": "localhost",
    "http://loc­alhost/": "localhost",
    "http://jira.exa\tmple/": "jira.example",
    "http://jira.example\n.evil/": "jira.example.evil",
    "http:/127.0.0.1/": "127.0.0.1",
    "http:127.0.0.1": "127.0.0.1",
    "postgresql://u@db1.example,127.0.0.1/app": "db1.example,127.0.0.1",
}
"""The host n8n reads in each address, with the WHATWG URL parser (`new URL(a).hostname`, Node
26.11.1)."""


@pytest.mark.parametrize("service", SERVICES)
def test_each_service_the_platform_runs_is_named_however_it_is_written(service: str):
    assert OWN.named(service)
    assert OWN.named(f"http://{service}:1234/any/path")
    assert OWN.named(f"{service.upper()}.:99")


@pytest.mark.parametrize("address", LOOPBACK)
def test_the_machine_itself_is_named_in_every_form_a_resolver_takes(address: str):
    assert OWN.named(address)


@pytest.mark.parametrize("address", LINK_LOCAL + METADATA)
def test_link_local_and_both_metadata_addresses_are_named(address: str):
    assert OWN.named(address)


@pytest.mark.parametrize("address", ELSEWHERE)
def test_any_other_address_passes_private_ones_too_so_a_devnet_system_works(address: str):
    assert not OWN.named(address)


@pytest.mark.parametrize("address", UNCLEAR)
def test_an_address_with_no_single_clear_host_is_refused(address: str):
    assert host_of(address) is None
    assert OWN.named(address)


@pytest.mark.parametrize(("address", "read_by_n8n"), WHATWG.items())
def test_the_host_read_is_the_one_n8n_reads_or_none(address: str, read_by_n8n: str):
    read = host_of(address)
    if read is not None:
        assert host_of(read_by_n8n) == read


def test_an_address_a_setting_writes_as_a_number_is_named():
    on_an_address = {
        **STACK,
        "DATABASE_URL_BUILDER": "postgresql://wab_builder:x@10.1.0.4:5432/platform",
    }
    own = platform_addresses(settings_from_env(on_an_address))
    assert own.named("10.1.0.4")
    assert own.named("postgresql://someone@10.1.0.4/other")
    assert not own.named("10.1.0.5")


ANSWERS: dict[str, frozenset[IpAddress]] = {
    "postgres": frozenset({ip_address("172.18.0.2")}),
    "n8n": frozenset({ip_address("172.18.0.3")}),
    "metadata.example": frozenset({ip_address("169.254.169.254")}),
    "loop.example": frozenset({ip_address("127.0.0.1")}),
    "rebound.example": frozenset({ip_address("10.9.9.9"), ip_address("172.18.0.2")}),
    "jira.devnet.example": frozenset({ip_address("10.9.9.9")}),
    "10.0.0.1": frozenset({ip_address("10.0.0.1")}),
}


async def answer(host: str) -> frozenset[IpAddress]:
    return ANSWERS.get(host, frozenset())


RESOLVED = PlatformAddresses(OWN.hosts, resolve=answer)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "address",
    [
        "https://metadata.example/x",
        "loop.example:5678",
        "rebound.example:5432",
        "postgres",
        "unknown.example",
        "http://127.0.0.1\\@jira.devnet.example/",
    ],
)
async def test_a_name_that_resolves_to_a_platform_address_or_to_nothing_is_reached(address: str):
    assert await RESOLVED.reached(address)


@pytest.mark.anyio
@pytest.mark.parametrize("address", ["https://jira.devnet.example", "10.0.0.1"])
async def test_a_name_that_resolves_only_elsewhere_is_not_reached(address: str):
    assert not await RESOLVED.reached(address)


class Answer(httpcore.AsyncNetworkStream):
    """The far end of one connection: it keeps what is sent, and answers 204."""

    def __init__(self) -> None:
        self.sent = b""
        self.tls_name: str | None = None
        self._answer = b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\n\r\n"

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.sent += buffer

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        answer, self._answer = self._answer, b""
        return answer

    async def aclose(self) -> None:
        pass

    async def start_tls(
        self, ssl_context: object, server_hostname: str | None = None, timeout: float | None = None
    ) -> httpcore.AsyncNetworkStream:
        self.tls_name = server_hostname
        return self


class Network(httpcore.AsyncNetworkBackend):
    def __init__(self) -> None:
        self.connected: list[tuple[str, int]] = []
        self.streams: list[Answer] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.connected.append((host, port))
        self.streams.append(Answer())
        return self.streams[-1]

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise AssertionError("no call goes to a socket file")

    async def sleep(self, seconds: float) -> None:
        pass


@pytest.mark.anyio
async def test_platform_api_connects_to_the_address_it_checked_and_tls_and_host_name_the_system():
    network = Network()
    async with httpx.AsyncClient(transport=VettedTransport(RESOLVED, network)) as client:
        answer = await client.get("https://jira.devnet.example:8443/rest/api/2/serverInfo")
    assert answer.status_code == 204
    assert network.connected == [("10.9.9.9", 8443)]
    [stream] = network.streams
    assert stream.tls_name == "jira.devnet.example"
    assert b"\r\nHost: jira.devnet.example:8443\r\n" in stream.sent


@pytest.mark.anyio
async def test_a_name_that_rebinds_to_a_platform_address_after_the_check_is_refused_at_connect():
    answers = {"jira.devnet.example": [ip_address("10.9.9.9"), ip_address("172.18.0.2")]}

    async def rebinding(host: str) -> frozenset[IpAddress]:
        if host in answers:
            return frozenset({answers[host].pop(0)})
        return ANSWERS.get(host, frozenset())

    own = PlatformAddresses(OWN.hosts, resolve=rebinding)
    assert not await own.reached("https://jira.devnet.example")
    network = Network()
    async with httpx.AsyncClient(transport=VettedTransport(own, network)) as client:
        with pytest.raises(httpx.ConnectError, match="jira.devnet.example"):
            await client.get("https://jira.devnet.example/rest")
    assert network.connected == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "url", ["http://unknown.example/", "http://metadata.example/latest", "http://postgres:5432/"]
)
async def test_platform_api_never_connects_to_a_platform_address_or_a_name_that_doesn_t_resolve(
    url: str,
):
    network = Network()
    async with httpx.AsyncClient(transport=VettedTransport(RESOLVED, network)) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(url)
    assert network.connected == []
