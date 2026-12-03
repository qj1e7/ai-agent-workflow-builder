"""The platform's own addresses (DG-NET): every service the platform runs, as platform-api's
settings name them, with loopback, link-local and the cloud's metadata addresses.

`named` judges an address as it is written, for the safety checker's stop (DG10). `reached`
resolves a name first, for a check before n8n calls it, such as Test connection (DG9), and
`VettedTransport` checks each address platform-api itself connects to. Any other address passes,
private ones too, so a system on DevNet works. An address with no single host that n8n, libpq and
this module all read the same way is refused. n8n's SSRF protection guards only n8n's HTTP calls,
so this also covers what it can't see, such as a Postgres key's host."""

import asyncio
import re
import socket
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address
from typing import cast
from urllib.parse import parse_qsl, urlsplit

import httpcore
import httpx

from platform_api.settings import Settings

type IpAddress = IPv4Address | IPv6Address
type Resolve = Callable[[str], Awaitable[frozenset[IpAddress]]]

METADATA = frozenset({ip_address("169.254.169.254"), ip_address("168.63.129.16")})
"""The cloud's instance metadata address, and Azure's platform address."""
MACHINE = frozenset({"localhost", "host.docker.internal", "gateway.docker.internal"})
"""Names for the machine the stack runs on, whose published ports reach the platform's services."""
NAT64 = IPv6Network("64:ff9b::/96")
LIBPQ_HOSTS = frozenset({"host", "hostaddr"})
"""Query parameters with which libpq connects somewhere other than the address's own host."""
POSTGRES = frozenset({"postgres", "postgresql"})
POSTGRES_QUERY = frozenset({"sslmode", "connect_timeout", "application_name"})
"""The only query parameters a Postgres address may carry. libpq reads others that send it
elsewhere, such as host, hostaddr and service, the last through pg_service.conf."""
_NUMBER = re.compile(r"[0-9a-fx.]+")
_URL = re.compile(r"[a-z][a-z0-9+.-]*://.*", re.IGNORECASE)
_BARE = re.compile(r"(\[[0-9a-f:.]+\]|[a-z0-9_.-]+)(:[0-9]{1,5})?", re.IGNORECASE)
_UNCLEAR = re.compile(r"[\s\\\x00-\x1f\x7f]")
"""What the WHATWG URL parser n8n uses drops (tab, line breaks) or reads as a slash (backslash),
and what no host holds."""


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
        """True when `address` names one of the platform's own addresses, or has no single host
        that n8n, libpq and this module all read the same way."""
        host = host_of(address)
        if host is None:
            return True
        if (ip := _ip_of(host)) is not None:
            return _machine_or_cloud(ip) or any(_ip_of(own) == ip for own in self.hosts)
        return host in self.hosts or host in MACHINE or host.endswith(".localhost")

    async def vetted(self, host: str) -> frozenset[IpAddress]:
        """The addresses `host` resolves to now, or none when it resolves to nothing or to any of
        the platform's own."""
        if self.named(host):
            return frozenset()
        found = await self.resolve(host)
        if any(_machine_or_cloud(ip) for ip in found):
            return frozenset()
        services = await asyncio.gather(*(self.resolve(own) for own in self.hosts))
        if any(not found.isdisjoint(addresses) for addresses in services):
            return frozenset()
        return found

    async def reached(self, address: str) -> bool:
        """True when a call to `address` would reach one of the platform's own services, or it
        can't be told now. It judges this lookup alone. Whoever connects later looks the name up
        again, so platform-api's own calls go through VettedTransport instead."""
        host = host_of(address)
        return host is None or not await self.vetted(host)


class VettedTransport(httpx.AsyncHTTPTransport):
    """platform-api's transport for a call to a system's address. It looks the host up as it
    connects, refuses a name that resolves to nothing or to a platform address, and connects to
    an address it checked, so a name that answers differently after a check gains nothing. TLS
    and the Host header still name the host, so its certificate is checked against the name."""

    def __init__(
        self, addresses: PlatformAddresses, network: httpcore.AsyncNetworkBackend | None = None
    ) -> None:
        super().__init__()
        # httpcore types AnyIOBackend apart from AsyncNetworkBackend for when anyio is missing.
        anyio = cast(httpcore.AsyncNetworkBackend, httpcore.AnyIOBackend())
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(),
            network_backend=_VettedNetwork(addresses, network or anyio),
        )


class _VettedNetwork(httpcore.AsyncNetworkBackend):
    def __init__(self, addresses: PlatformAddresses, network: httpcore.AsyncNetworkBackend) -> None:
        self._addresses = addresses
        self._network = network

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        vetted = await self._addresses.vetted(host)
        if not vetted:
            raise httpcore.ConnectError(
                f"{host} is one of the platform's own addresses, or resolves to none."
            )
        address = min(vetted, key=lambda ip: (ip.version, int(ip)))
        return await self._network.connect_tcp(
            str(address), port, timeout, local_address, socket_options
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("A system's address is never a socket file.")

    async def sleep(self, seconds: float) -> None:
        await self._network.sleep(seconds)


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
    if settings.blocks_api is not None:
        urls.append(settings.blocks_api.url)
    return PlatformAddresses(frozenset(host for url in urls if (host := host_of(url))))


def host_of(address: str) -> str | None:
    """The one host an address names, in lower case, without the root's dot, and an IP address
    in its usual form. None when there is no single host every reader reads the same way: the
    address holds a character a URL parser drops, maps or reads as a slash, a host list, a libpq
    host in its query or, for Postgres, a query parameter not on POSTGRES_QUERY, a # or a second
    @, or it is neither a URL nor a bare host and port."""
    text = address.strip()
    if not text or not text.isascii() or _UNCLEAR.search(text):
        return None
    if (ip := _ip_of(text.removeprefix("[").removesuffix("]"))) is not None:
        return str(ip)
    if _URL.fullmatch(text):
        url = text
    elif _BARE.fullmatch(text):
        url = f"//{text}"
    else:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        return None
    authority = parts.netloc.rpartition("@")[2]
    queried = {key for key, _ in parse_qsl(parts.query, keep_blank_values=True)}
    if not host or "%" in authority or "," in authority:
        return None
    if parts.scheme.lower() in POSTGRES:
        # libpq has no fragment, and looks for the user's @ past a ?, so it would read either
        # differently from urlsplit.
        if "#" in text or text.count("@") > 1 or text.count("@") != parts.netloc.count("@"):
            return None
        if not queried <= POSTGRES_QUERY:
            return None
    elif {key.lower() for key in queried} & LIBPQ_HOSTS:
        return None
    host = host.rstrip(".")
    return host if (ip := _ip_of(host)) is None else str(ip)


def _ip_of(host: str) -> IpAddress | None:
    """The address a resolver reads in `host`, in the short, decimal, octal and hex forms of
    IPv4 that inet_aton takes as well as the usual ones."""
    try:
        return ip_address(host)
    except ValueError:
        pass
    if not _NUMBER.fullmatch(host.lower()) or not any(c.isdigit() for c in host):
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
