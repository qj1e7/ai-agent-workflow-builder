"""The platform's own addresses (DG-NET): every service the platform runs, as platform-api's
settings name them, with loopback, link-local and the cloud's metadata addresses.

`named` judges an address as it is written, for the safety checker's stop (DG10). `reached`
resolves a name first, for platform-api's own calls out, such as Test connection (DG9). Any other
address passes both, private ones too, so a system on DevNet works. n8n's SSRF protection guards
only n8n's HTTP calls, so this also covers what it can't see, such as a Postgres key's host."""

import asyncio
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address
from urllib.parse import urlsplit

from platform_api.settings import Settings

type IpAddress = IPv4Address | IPv6Address
type Resolve = Callable[[str], Awaitable[frozenset[IpAddress]]]

METADATA = frozenset({ip_address("169.254.169.254"), ip_address("168.63.129.16")})
"""The cloud's instance metadata address, and Azure's platform address."""
MACHINE = frozenset({"localhost", "host.docker.internal", "gateway.docker.internal"})
"""Names for the machine the stack runs on, whose published ports reach the platform's services."""
NAT64 = IPv6Network("64:ff9b::/96")
_NUMBER = re.compile(r"[0-9a-fx.]+")


async def resolve(host: str) -> frozenset[IpAddress]:
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError, UnicodeError:
        return frozenset()
    return frozenset(ip_address(info[4][0]) for info in found)


@dataclass(frozen=True)
class PlatformAddresses:
    hosts: frozenset[str]
    resolve: Resolve = resolve

    def named(self, address: str) -> bool:
        host = host_of(address)
        if not host:
            return False
        if (ip := _ip_of(host)) is not None:
            return _machine_or_cloud(ip) or any(_ip_of(own) == ip for own in self.hosts)
        return host in self.hosts or host in MACHINE or host.endswith(".localhost")

    async def reached(self, address: str) -> bool:
        if self.named(address):
            return True
        found = await self.resolve(host_of(address))
        if any(_machine_or_cloud(ip) for ip in found):
            return True
        services = await asyncio.gather(*(self.resolve(host) for host in self.hosts))
        return any(not found.isdisjoint(addresses) for addresses in services)


def platform_addresses(settings: Settings) -> PlatformAddresses:
    urls = [
        settings.public_base_url,
        settings.agent_runtime_url,
        settings.n8n_base_url,
        settings.platform_internal_url,
        settings.database.builder,
        settings.database.orchestration,
        settings.database.monitoring,
    ]
    if settings.cosmos is not None:
        urls.append(settings.cosmos.endpoint)
    if settings.langfuse is not None:
        urls.append(settings.langfuse.base_url)
    if settings.simulation is not None:
        urls.append(settings.simulation.url)
    return PlatformAddresses(frozenset(host for url in urls if (host := host_of(url))))


def host_of(address: str) -> str:
    """The host an address names, in lower case and without the root's dot, or "" for none."""
    text = address.strip().lower()
    if _ip_of(text.strip("[]")) is not None:
        return text.strip("[]")
    try:
        host = urlsplit(text if "//" in text else f"//{text}").hostname
    except ValueError:
        return ""
    return (host or "").rstrip(".")


def _ip_of(host: str) -> IpAddress | None:
    """The address a resolver reads in `host`, in the short, decimal, octal and hex forms of
    IPv4 that inet_aton takes as well as the usual ones."""
    try:
        return ip_address(host)
    except ValueError:
        pass
    if not _NUMBER.fullmatch(host) or not any(c.isdigit() for c in host):
        return None
    try:
        return IPv4Address(socket.inet_aton(host))
    except OSError:
        return None


def _machine_or_cloud(ip: IpAddress) -> bool:
    if isinstance(ip, IPv6Address):
        inside = ip.ipv4_mapped or ip.sixtofour
        if inside is None and ip in NAT64:
            inside = IPv4Address(ip.packed[-4:])
        if inside is not None:
            return _machine_or_cloud(inside)
    return ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip in METADATA
