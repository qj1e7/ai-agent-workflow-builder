from ipaddress import ip_address

import pytest

from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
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
    "",
)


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
}


async def answer(host: str) -> frozenset[IpAddress]:
    return ANSWERS.get(host, frozenset())


RESOLVED = PlatformAddresses(OWN.hosts, resolve=answer)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "address",
    ["https://metadata.example/x", "loop.example:5678", "rebound.example:5432", "postgres"],
)
async def test_a_name_that_resolves_to_a_platform_address_is_reached(address: str):
    assert await RESOLVED.reached(address)


@pytest.mark.anyio
@pytest.mark.parametrize("address", ["https://jira.devnet.example", "10.0.0.1", "unknown.example"])
async def test_a_name_that_resolves_elsewhere_or_nowhere_is_not_reached(address: str):
    assert not await RESOLVED.reached(address)
