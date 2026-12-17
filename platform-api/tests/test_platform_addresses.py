import asyncio
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import replace
from ipaddress import ip_address

import httpcore
import httpx
import pytest

from platform_api.auth import ConfigError
from platform_api.orchestration.platform_addresses import (
    N8N_BLOCKED,
    AddressRefused,
    IpAddress,
    PlatformAddresses,
    VettedTransport,
    host_of,
    in_blocked_range,
    platform_addresses,
)
from platform_api.settings import settings_from_env
from tests.support import COMPOSE, LOCAL_ENV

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
    "PLATFORM_SERVICES": "portal,valkey",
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
    "portal",
    "valkey",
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
    "ip6-localhost",
    "ip6-loopback",
)
LINK_LOCAL = ("169.254.1.2", "http://[fe80::1]/", "2002:a9fe:0102::1")
METADATA = (
    "http://169.254.169.254/metadata/instance?api-version=2021-02-01",
    "168.63.129.16",
    "[::ffff:a9fe:a9fe]",
    "64:ff9b::a83f:8110",
    "100.64.0.1",
    "http://[::ffff:100.100.1.1]/",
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
    "https://api.example.com/search?host=web01",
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
    "mongodb+srv://evil.example/db",
    "redis://cache.example:6379",
    "postgresql+psycopg://u@db.example/app?service=elsewhere",
    "http://127.1.0x/",
    "http://foo.0x7f/",
    "http:5432",
    "ftp:21",
    "10.1",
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


def test_an_address_a_setting_writes_as_a_number_is_named_in_every_form_that_carries_it():
    on_an_address = {
        **STACK,
        "DATABASE_URL_BUILDER": "postgresql://wab_builder:x@10.1.0.4:5432/platform",
    }
    own = platform_addresses(settings_from_env(on_an_address))
    assert own.named("10.1.0.4")
    assert own.named("postgresql://someone@10.1.0.4/other")
    for carried in ("[::ffff:10.1.0.4]", "::ffff:a01:4", "64:ff9b::a01:4", "2002:a01:4::1"):
        assert own.named(carried), carried
    assert not own.named("10.1.0.5")


def test_a_service_is_named_by_its_short_name_too_as_container_apps_answers_it():
    on_azure = {**STACK, "AGENT_RUNTIME_URL": "https://agent-runtime.internal.example.io"}
    own = platform_addresses(settings_from_env(on_azure))
    assert own.named("agent-runtime")
    assert own.named("http://agent-runtime:8100/v1/tools")


def test_a_setting_is_read_as_written_with_any_query_and_one_with_no_host_stops_the_start():
    with_options = {
        **STACK,
        "DATABASE_URL_BUILDER": "postgresql://wab_builder:x@pg-own:5432/platform?options=-c%20x",
    }
    assert platform_addresses(settings_from_env(with_options)).named("pg-own")
    no_host = {**STACK, "DATABASE_URL_BUILDER": "postgresql:///platform"}
    with pytest.raises(ConfigError, match="no host"):
        platform_addresses(settings_from_env(no_host))


def ips(*addresses: str) -> frozenset[IpAddress]:
    return frozenset(ip_address(address) for address in addresses)


OWN_ANSWERS: dict[str, frozenset[IpAddress]] = {
    "localhost": ips("127.0.0.1"),
    "postgres": ips("172.18.0.2"),
    "n8n": ips("172.18.0.3"),
    "agent-runtime": ips("172.18.0.4"),
    "platform-api": ips("172.18.0.6"),
    "cosmos": ips("172.18.0.7"),
    "langfuse-web": ips("172.18.0.8"),
    "simulation-gateway": ips("172.19.0.2"),
    "blocks-api": ips("172.20.0.5"),
    "portal": ips("172.18.0.9"),
}
"""Every host the settings name resolves, and valkey, whose profile is off, resolves to none."""
ANSWERS: dict[str, frozenset[IpAddress]] = {
    **OWN_ANSWERS,
    "mapped.example": ips("::ffff:172.18.0.2"),
    "portal-rebound.example": ips("172.18.0.9"),
    "api-rebound.example": ips("172.18.0.6"),
    "metadata.example": frozenset({ip_address("169.254.169.254")}),
    "loop.example": frozenset({ip_address("127.0.0.1")}),
    "rebound.example": frozenset({ip_address("10.9.9.9"), ip_address("172.18.0.2")}),
    "jira.devnet.example": frozenset({ip_address("10.9.9.9")}),
    "10.0.0.1": frozenset({ip_address("10.0.0.1")}),
}


async def answer(host: str) -> frozenset[IpAddress]:
    return ANSWERS.get(host, frozenset())


RESOLVED = PlatformAddresses(
    OWN.hosts,
    OWN.services,
    resolve=answer,
    private_hosts=frozenset({"jira.devnet.example", "two.example"}),
)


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
        "postgres://u@mapped.example/app",
        "portal-rebound.example",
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
    "url",
    ["https://unknown.example/", "https://metadata.example/latest", "https://postgres:5432/"],
)
async def test_platform_api_never_connects_to_a_platform_address_or_a_name_that_doesn_t_resolve(
    url: str,
):
    network = Network()
    async with httpx.AsyncClient(transport=VettedTransport(RESOLVED, network)) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(url)
    assert network.connected == []


SYSTEMS: dict[str, frozenset[IpAddress]] = {
    "jira.inside.example": ips("10.9.9.9"),
    "half.inside.example": ips("93.184.216.34", "10.9.9.9"),
    "jira.public.example": ips("93.184.216.34"),
    "mock-github": ips("172.20.0.9"),
    "mock-jira": ips("93.184.216.35"),
    "git.ncs": ips("10.9.9.9"),
    "flows.example": ips("10.9.9.7"),
    "portal.codesparks.example": ips("93.184.216.36"),
}


async def lookup(host: str) -> frozenset[IpAddress]:
    try:
        return ips(host)
    except ValueError:
        return SYSTEMS.get(host.rstrip("."), ANSWERS.get(host, frozenset()))


TYPED = replace(RESOLVED, resolve=lookup, private_hosts=frozenset({"git.ncs"}))


async def called(addresses: PlatformAddresses, url: str) -> list[tuple[str, int]]:
    """Where a call to `url` connected."""
    network = Network()
    async with httpx.AsyncClient(transport=VettedTransport(addresses, network)) as client:
        await client.get(url)
    return network.connected


async def refused(addresses: PlatformAddresses, url: str) -> str:
    """What the platform says when it sends nothing to `url`."""
    network = Network()
    async with httpx.AsyncClient(transport=VettedTransport(addresses, network)) as client:
        with pytest.raises(AddressRefused) as said:
            await client.get(url)
    assert network.connected == []
    return str(said.value)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "host",
    [
        "jira.inside.example",
        "half.inside.example",
        "10.9.9.9",
        "[fd00::9]",
        "[::ffff:10.9.9.9]",
        "[64:ff9b::a09:909]",
        "[2002:a09:909::1]",
        "[::10.9.9.9]",
        "[::ffff:0:10.9.9.9]",
        "[fec0::1]",
        "[64:ff9b:1::a09:909]",
    ],
)
async def test_our_own_call_to_a_private_address_no_setting_names_sends_nothing(host: str):
    """What n8n's SSRF protection refuses for n8n's calls, the platform refuses for its own."""
    said = await refused(TYPED, f"https://{host}/rest")

    assert "PRIVATE_SYSTEM_HOSTS" in said and host.strip("[]") in said


@pytest.mark.anyio
@pytest.mark.parametrize("written", ["git.ncs", "GIT.ncs", "git.ncs."])
async def test_our_own_call_reaches_a_private_host_the_setting_names(written: str):
    assert await called(TYPED, f"https://{written}/api") == [("10.9.9.9", 443)]


@pytest.mark.anyio
async def test_a_public_name_that_turns_private_after_the_save_is_refused_as_we_connect():
    assert await called(TYPED, "https://jira.public.example/rest") == [("93.184.216.34", 443)]

    async def moved(host: str) -> frozenset[IpAddress]:
        return ips("10.9.9.9") if host == "jira.public.example" else await lookup(host)

    said = await refused(replace(TYPED, resolve=moved), "https://jira.public.example/rest")
    assert "PRIVATE_SYSTEM_HOSTS" in said


@pytest.mark.anyio
async def test_our_own_call_reaches_a_private_host_the_settings_give_a_key_for():
    """The end-to-end stack's mock GitHub, and a GitHub the team runs on a private network. Only
    what the settings name passes, and typing that host on Settings, Systems names nothing."""
    given = {
        **STACK,
        "N8N_KEY_GITHUB_URL": "http://mock-github:8200",
        "N8N_KEY_GITHUB_TOKEN": "-".join(("made", "up")),
    }
    addresses = replace(platform_addresses(settings_from_env(given)), resolve=lookup)

    assert await called(addresses, "http://mock-github:8200/repos") == [("172.20.0.9", 8200)]
    assert "PRIVATE_SYSTEM_HOSTS" in await refused(addresses, "http://mock-github:9999/repos")
    assert addresses.private_unnamed("mock-github", ips("172.20.0.9"))


@pytest.mark.anyio
async def test_a_teams_flow_at_a_private_address_is_reached_where_the_settings_name_its_host():
    flows = {**STACK, "TEAMS_FLOW_HOSTS": "flows.example"}
    addresses = replace(platform_addresses(settings_from_env(flows)), resolve=lookup)

    assert await called(addresses, "https://flows.example/run") == [("10.9.9.7", 443)]
    assert "PRIVATE_SYSTEM_HOSTS" in await refused(addresses, "https://flows.example:8443/run")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("portal", "url", "goes"),
    [
        ("http://localhost:8080", "http://mock-jira:8700/rest", True),
        ("http://localhost:8080", "http://jira.public.example/rest", False),
        ("http://localhost:8080", "http://93.184.216.34/rest", False),
        ("http://localhost:8080", "http://[2606:2800:21f::1]/rest", False),
        ("https://portal.codesparks.example", "http://mock-jira:8700/rest", False),
        ("https://portal.codesparks.example", "https://jira.public.example/rest", True),
    ],
)
async def test_a_key_goes_over_plain_http_only_inside_a_test_stack(
    portal: str, url: str, goes: bool
):
    """ADR 0078, section 1: a test environment, to a host with no dot in its name."""
    settings = replace(settings_from_env(STACK), public_base_url=portal)
    addresses = replace(platform_addresses(settings), resolve=lookup)

    if goes:
        assert len(await called(addresses, url)) == 1
    else:
        assert "https" in await refused(addresses, url)


EDITOR = platform_addresses(
    settings_from_env(
        {
            **STACK,
            "SANDBOX_EDITOR_URL": "http://sandbox.localhost:5690",
            "SETTINGS_ENCRYPTION_KEY": "e" * 44,
        }
    )
)
"""The local stack's settings: the sandbox editor's sandbox.localhost is a name for people's
browsers, which resolves to nothing inside platform-api (walk 4, major 2)."""


@pytest.mark.anyio
async def test_a_browser_only_host_that_resolves_to_nothing_stops_only_an_address_that_names_it():
    own = replace(EDITOR, resolve=answer)
    assert "sandbox.localhost" in own.hosts and not await answer("sandbox.localhost")

    assert not await own.reached("https://jira.devnet.example")
    assert await own.reached("http://sandbox.localhost:5690/home")
    assert await own.reached("portal-rebound.example"), "held to the addresses that resolve"
    assert await own.reached("unknown.example"), "a name that resolves to nothing"


PORTAL_ON_A_NAME = platform_addresses(
    settings_from_env(
        {
            **STACK,
            "AUTH_MODE": "oidc",
            "OIDC_ISSUER": "https://idp.test",
            "OIDC_AUDIENCE": "platform-api",
            "PUBLIC_BASE_URL": "https://portal.wab.example",
        }
    )
)
"""A stack whose Portal people open at a name of its own, as on Azure, which platform-api hands
only to browsers and never calls."""


@pytest.mark.anyio
async def test_a_browser_only_host_off_this_machine_that_has_never_resolved_refuses_every_name():
    """The Fable review of walk 4's fixes, minor 1: a Portal name that has not resolved since the
    start would leave its addresses unguarded, so a name that resolves to them would pass."""
    own = replace(PORTAL_ON_A_NAME, resolve=answer)
    assert not await answer("portal.wab.example")

    assert await own.reached("https://jira.devnet.example")


def gone(*names: str, after: int = 0) -> Callable[[str], Awaitable[frozenset[IpAddress]]]:
    """Resolves as ANSWERS does, until each of `names` has answered `after` times. Then they
    resolve to nothing, as a service does in a DNS blip or while it restarts."""
    asked = dict.fromkeys(names, 0)

    async def resolve(host: str) -> frozenset[IpAddress]:
        if host in asked:
            asked[host] += 1
            if asked[host] > after:
                return frozenset()
        return ANSWERS.get(host, frozenset())

    return resolve


@pytest.mark.anyio
async def test_a_platform_host_platform_api_calls_that_has_never_resolved_refuses_every_name():
    own = replace(EDITOR, resolve=gone("platform-api"))

    assert await own.reached("https://jira.devnet.example")
    assert await own.reached("postgres://u@platform-api:8000/app")


@pytest.mark.anyio
async def test_a_platform_host_that_stops_resolving_keeps_its_last_good_addresses():
    own = replace(EDITOR, resolve=gone("platform-api", after=1))
    assert not await own.reached("https://jira.devnet.example"), "the first lookup answered"

    assert not await own.reached("https://jira.devnet.example")
    assert await own.reached("api-rebound.example"), "it resolves to platform-api's address"


class Refusing(Network):
    """Refuses its first address, as a host whose first record is down does."""

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if not self.connected:
            self.connected.append((host, port))
            raise httpcore.ConnectError("refused")
        return await super().connect_tcp(host, port, timeout, local_address, socket_options)


@pytest.mark.anyio
async def test_platform_api_tries_each_checked_address_until_one_answers():
    async def two(host: str) -> frozenset[IpAddress]:
        return (
            ips("10.9.9.8", "10.9.9.9") if host == "two.example" else ANSWERS.get(host, frozenset())
        )

    network = Refusing()
    transport = VettedTransport(replace(RESOLVED, resolve=two), network)
    async with httpx.AsyncClient(transport=transport) as client:
        answer = await client.get("https://two.example/")
    assert answer.status_code == 204
    assert network.connected == [("10.9.9.8", 443), ("10.9.9.9", 443)]


@pytest.mark.anyio
async def test_a_lookup_that_hangs_ends_at_the_connect_timeout():
    async def hangs(host: str) -> frozenset[IpAddress]:
        await asyncio.Event().wait()
        return frozenset()

    network = Network()
    transport = VettedTransport(PlatformAddresses(OWN.hosts, resolve=hangs), network)
    async with httpx.AsyncClient(transport=transport, timeout=0.2) as client:
        with pytest.raises(httpx.ConnectTimeout):
            await asyncio.wait_for(client.get("https://slow.example/"), 5)
    assert network.connected == []


def test_the_ranges_refused_for_a_database_are_the_ones_n8n_refuses_for_a_web_address():
    """One list (the Fable review of DG9, M2): what n8n's SSRF protection blocks in every stack is
    what the platform refuses for a system n8n reaches outside it."""
    compose = COMPOSE.read_text()
    [written] = re.findall(r"N8N_SSRF_BLOCKED_IP_RANGES: (\S+)", compose)

    assert written == N8N_BLOCKED
    for address in ("10.1.2.3", "172.20.0.1", "192.168.0.9", "100.100.0.1", "240.0.0.1", "fd00::1"):
        assert in_blocked_range(ip_address(address)), address
    assert not in_blocked_range(ip_address("93.184.216.34"))


def test_private_system_hosts_names_each_host_by_name():
    settings = settings_from_env(
        {**LOCAL_ENV, "PRIVATE_SYSTEM_HOSTS": " DB.DevNet.example ,git.ncs"}
    )

    assert platform_addresses(settings).private_hosts == {"db.devnet.example", "git.ncs"}
    with pytest.raises(ConfigError, match="PRIVATE_SYSTEM_HOSTS"):
        settings_from_env({**LOCAL_ENV, "PRIVATE_SYSTEM_HOSTS": "10.0.0.0/8"})


@pytest.mark.parametrize("ours", ["n8n", "localhost"])
def test_private_system_hosts_never_names_one_of_the_platforms_own_services(ours: str):
    settings = settings_from_env({**LOCAL_ENV, "PRIVATE_SYSTEM_HOSTS": f"git.ncs,{ours}"})

    with pytest.raises(ConfigError, match=f"names {ours}, one of the platform’s own services"):
        platform_addresses(settings)
