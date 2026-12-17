"""The platform's own addresses (DG-NET): every service the platform runs, as platform-api's
settings and PLATFORM_SERVICES name them, with loopback, link-local, Container Apps' shared range
and the cloud's metadata addresses.

`named` judges an address as it is written, for the safety checker's stop (DG10). `reached`
resolves a name first, and `VettedTransport` checks each address platform-api itself connects to,
so a name that answers differently after a check gains nothing there.

For a system somebody typed, `refusal` and `VettedTransport` hold one more rule, as n8n's SSRF
protection does for n8n's calls. A private address is refused unless PRIVATE_SYSTEM_HOSTS names its
host, so a system on DevNet is named there, and a key goes over https (ADR 0078).

An address with no single host that n8n, libpq and this module all read the same way is refused,
and so is a scheme this module can't vouch for.

Settings, Systems calls it (DG9, orchestration/system_keys.py) before n8n tests a key. A name
in an n8n key is looked up again by n8n when it connects, and n8n's SSRF protection checks that
lookup only for HTTP, so DG9 writes the address it checked into a non-HTTP key.

The safety checker judges an address in a workflow with `named` alone and looks no name up, since
n8n looks it up again when it runs. `named` can't see the other names Docker answers for a
service, such as wab-n8n-1. For HTTP, n8n's SSRF protection refuses those, as they resolve to a
private range it doesn't let through by name. A non-HTTP host n8n connects to comes from a key,
which DG9 checks: in n8n 2.42.6's catalogue the only parameter that holds one is Weaviate's gRPC
proxy, which runs only with a Weaviate key and which the checker reads as an address."""

import asyncio
import re
import socket
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from typing import Final, cast
from urllib.parse import parse_qsl, urlsplit

import httpcore
import httpx

from platform_api.auth import ConfigError
from platform_api.settings import Settings, is_test_environment, plain_http_allowed

type IpAddress = IPv4Address | IPv6Address
type Resolve = Callable[[str], Awaitable[frozenset[IpAddress]]]

METADATA = frozenset({ip_address("169.254.169.254"), ip_address("168.63.129.16")})
"""The cloud's instance metadata address, and Azure's platform address."""
SHARED = IPv4Network("100.64.0.0/10")
"""Where Container Apps' own addresses sit, which n8n's SSRF protection refuses too."""
MACHINE = frozenset(
    {
        "localhost",
        "ip6-localhost",
        "ip6-loopback",
        "host.docker.internal",
        "gateway.docker.internal",
    }
)
"""Names for the machine the stack runs on, whose published ports reach the platform's services."""
NAT64 = IPv6Network("64:ff9b::/96")
N8N_BLOCKED: Final = (
    "default,100.64.0.0/10,168.63.129.16/32,224.0.0.0/4,240.0.0.0/4,::/128,ff00::/8,64:ff9b::/96,"
    "2002::/16"
)
"""N8N_SSRF_BLOCKED_IP_RANGES, as every stack and Terraform give n8n (ADR 0059, amended 3 Dec
2026). tests/test_platform_addresses.py holds deploy/compose.yaml to it."""
N8N_DEFAULT: Final = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "0.0.0.0/8",
    "192.0.0.0/24",
    "198.18.0.0/15",
    "192.0.2.0/24",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "::1/128",
    "fe80::/10",
    "fc00::/7",
)
"""n8n's own list, which `default` stands for in N8N_BLOCKED (ADR 0059)."""
OURS_TOO: Final = ("::/96", "::ffff:0:0:0/96", "fec0::/10", "64:ff9b:1::/48")
"""IPv6 ranges n8n's list leaves out, refused for the platform's own calls: three that carry an
IPv4 address (IPv4-compatible, IPv4-translated and local-use NAT64) and the old site-local one."""
BLOCKED: Final = tuple(
    ip_network(cidr)
    for part in (*N8N_BLOCKED.split(","), *OURS_TOO)
    for cidr in (N8N_DEFAULT if part == "default" else (part,))
)
"""Private, shared, reserved and the platform's cloud ranges: what n8n's SSRF protection refuses
for a web address, and OURS_TOO. The platform refuses them for every system, also one n8n reaches
outside that protection, such as a database, unless PRIVATE_SYSTEM_HOSTS names its host."""
PRIVATE_ADDRESS: Final = (
    "{host} is on a private network, and the platform connects there only for a server it is told "
    "about. Ask the team that runs the platform to add the server’s host name to "
    "PRIVATE_SYSTEM_HOSTS in the platform’s settings. Then use that name here."
)
NEEDS_HTTPS: Final = (
    "Use an address that starts with https. Without it, others on the network could read the token."
)
SCHEMES = frozenset({"http", "https", "postgres", "postgresql"})
"""The only URL schemes whose host this module can vouch for. Others, such as mongodb+srv, redis
or kafka, name one host and connect to others that DNS or the server announces."""
POSTGRES = frozenset({"postgres", "postgresql"})
POSTGRES_QUERY = frozenset({"sslmode", "connect_timeout", "application_name"})
"""The only query parameters a Postgres address may carry. libpq reads others that send it
elsewhere, such as host, hostaddr and service, the last through pg_service.conf."""
SPECIAL = frozenset({"http", "https", "ws", "wss", "ftp", "file"})
"""The WHATWG URL parser's special schemes, which it reads with no // after the colon too."""
_SCHEME = re.compile(r"([a-z][a-z0-9+.-]*)://", re.IGNORECASE)
_BARE = re.compile(r"(\[[0-9a-f:.]+\]|[a-z0-9_.-]+)(:[0-9]{1,5})?", re.IGNORECASE)
_UNCLEAR = re.compile(r"[\s\\\x00-\x1f\x7f]")
"""What the WHATWG URL parser n8n uses drops (tab, line breaks) or reads as a slash (backslash),
and what no host holds."""
_ENDS_IN_NUMBER = re.compile(r"(^|\.)([0-9]+|0x[0-9a-f]*)$", re.IGNORECASE)
_HOST_AT = re.compile(r"(?://|@|['\"`])\s*(\[[0-9a-f:.]+\]|[a-z0-9_.-]+)(?=[:/?#\s'\"`)}\],;]|$)")
"""A host where one stands in any text: after // or @, or just inside a quote."""
_WHOLE = re.compile(r"(\[[0-9a-f:.]+\]|[a-z0-9_.-]+)(?::[0-9]{1,5})?(?:/\S*)?")
"""A text that is a host alone, with its port and path."""
"""A host the WHATWG parser and resolvers read as an IPv4 address, in some form."""


class AddressRefused(httpx.ConnectError):
    """Nothing was sent, as the platform sends no key to this address. Its words say what to do."""


async def resolve(host: str) -> frozenset[IpAddress]:
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError, UnicodeError:
        return frozenset()
    return frozenset(ip_address(info[4][0]) for info in found)


@dataclass(frozen=True)
class PlatformAddresses:
    hosts: frozenset[str]
    """The hosts platform-api's settings name. Each must resolve, now or at its last good lookup,
    for a name to be judged, unless it is browser-only."""
    services: frozenset[str] = frozenset()
    """PLATFORM_SERVICES. One whose profile is off resolves to nothing, which is fine."""
    resolve: Resolve = resolve
    private_hosts: frozenset[str] = frozenset()
    """PRIVATE_SYSTEM_HOSTS: the hosts of systems on a private network, such as DevNet, that the
    team named. n8n gets the same names in N8N_SSRF_ALLOWED_HOSTNAMES."""
    settings_hosts: frozenset[str] = frozenset()
    """The hosts of the system keys and Teams flows the platform's settings give, each as
    host:port. The platform team chose them, so our own calls reach one on a private network, at
    that port alone. Typed on Settings, Systems, such a host still needs its name in
    `private_hosts`."""
    test_environment: bool = False
    """Where a key may go over plain http to a service of the stack's (`plain_http_allowed`)."""
    browser_only_hosts: frozenset[str] = frozenset()
    """The hosts the platform only hands to people's browsers and never calls. One that names this
    machine, such as the sandbox editor's sandbox.localhost, may resolve to nothing inside
    platform-api (walk 4, major 2). Any other, such as the Portal's name on Azure, must resolve as
    a called host must (the Fable review of walk 4's fixes, minor 1). Each is still one of
    `hosts`, so it is refused by name, and its addresses count whenever it resolves."""
    _last: dict[str, frozenset[IpAddress]] = field(
        default_factory=dict[str, frozenset[IpAddress]], init=False, compare=False, repr=False
    )
    """Each platform host's last good lookup, used while a lookup comes back empty, so a DNS blip
    neither refuses every save nor lets an address at that service's IP pass."""

    def private_unnamed(self, host: str, found: Iterable[IpAddress]) -> bool:
        """True when `host` resolves into a range n8n's SSRF protection refuses, and no setting
        names it."""
        return _canonical(host) not in self.private_hosts and any(
            in_blocked_range(ip) for ip in found
        )

    def refusal(self, address: str, host: str, found: Iterable[IpAddress]) -> str | None:
        """Why the platform sends no key to a system's `address`, whose host resolves to `found`,
        or None when it may. `VettedTransport` holds each call to the same rule as it connects."""
        if address.lower().startswith("http://") and not self.plain_http_allowed(host):
            return NEEDS_HTTPS
        return PRIVATE_ADDRESS.format(host=host) if self.private_unnamed(host, found) else None

    def plain_http_allowed(self, host: str) -> bool:
        return plain_http_allowed(host, test_environment=self.test_environment)

    def named(self, address: str) -> bool:
        """True when `address` names one of the platform's own addresses, or has no single host
        that n8n, libpq and this module all read the same way."""
        host = host_of(address)
        return host is None or self.own_host(host)

    def mentioned(self, text: str) -> bool:
        """True when `text` names one of the platform's own hosts where a host stands: after //
        or @, just inside a quote, or as the whole text with its port and path. For an n8n
        expression, or a parameter the checker can't read as an address, so a block can't hide
        one there (the security review of DG10). A word in a sentence is not one."""
        lowered = text.lower()
        found = [match[1] for match in _HOST_AT.finditer(lowered)]
        if (whole := _WHOLE.fullmatch(lowered.strip())) is not None:
            found.append(whole[1])
        return any(self.own_host(token.strip("[]").rstrip(".")) for token in found)

    def own_host(self, host: str) -> bool:
        """Whether a host, as `host_of` reads it, is one of the platform's own."""
        if (ip := _ip(host)) is not None:
            own = {carried(own_ip) for own in self.hosts if (own_ip := _ip(own)) is not None}
            return _machine_or_cloud(ip) or carried(ip) in own
        short = {own.split(".")[0] for own in self.hosts if _ip(own) is None}
        return host in self.hosts or host in self.services or host in short or _machine(host)

    async def vetted(self, host: str) -> frozenset[IpAddress]:
        """The addresses `host` resolves to now, or none when it names one of the platform's own
        hosts, resolves to nothing or to any of the platform's own addresses, or when a host
        platform-api calls has never resolved, as no judgement can be made then."""
        if self.named(host):
            return frozenset()
        found = await self.resolve(host)
        if not found or any(_machine_or_cloud(ip) for ip in found):
            return frozenset()
        own = await self._own_addresses()
        if own is None or any(carried(ip) in own for ip in found):
            return frozenset()
        return found

    async def _own_addresses(self) -> set[IpAddress] | None:
        """Every address a platform host resolves to now, or at its last good lookup while it
        resolves to nothing. None when a host has never resolved, unless browsers alone use it and
        it names this machine."""
        names = sorted(self.hosts | self.services)
        answers = await asyncio.gather(*(self.resolve(name) for name in names))
        own: set[IpAddress] = set()
        for name, answer in zip(names, answers, strict=True):
            if answer:
                self._last[name] = answer
            known = answer or self._last.get(name, frozenset())
            may_be_unknown = name in self.browser_only_hosts and _machine(name)
            if not known and name in self.hosts and not may_be_unknown:
                return None
            own |= {carried(ip) for ip in known}
        return own

    async def reached(self, address: str) -> bool:
        """True when a call to `address` would reach one of the platform's own services, or it
        can't be told now. It judges this lookup alone. Whoever connects later looks the name up
        again, so platform-api's own calls go through VettedTransport instead."""
        host = host_of(address)
        return host is None or not await self.vetted(host)


class VettedTransport(httpx.AsyncHTTPTransport):
    """platform-api's transport for a call to a system's address. It looks the host up as it
    connects, within the connect timeout, refuses a name that resolves to nothing or to a
    platform address, and tries each address it checked in turn. It refuses a private address no
    setting names, and plain http outside a test stack, with `AddressRefused`.

    TLS and the Host header still name the host, so its certificate is checked against the name.
    A client given this transport uses no proxy from the environment, so a stack behind an egress
    proxy must vet at the proxy."""

    def __init__(
        self, addresses: PlatformAddresses, network: httpcore.AsyncNetworkBackend | None = None
    ) -> None:
        super().__init__()
        self._addresses = addresses
        # httpcore types AnyIOBackend apart from AsyncNetworkBackend for when anyio is missing.
        anyio = cast(httpcore.AsyncNetworkBackend, httpcore.AnyIOBackend())
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(),
            network_backend=_VettedNetwork(addresses, network or anyio),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme != "https" and not self._addresses.plain_http_allowed(url.host):
            raise AddressRefused(NEEDS_HTTPS)
        return await super().handle_async_request(request)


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
        try:
            async with asyncio.timeout(timeout):
                vetted = await self._addresses.vetted(host)
        except TimeoutError as slow:
            raise httpcore.ConnectTimeout(f"Looking {host} up took too long.") from slow
        if not vetted:
            raise httpcore.ConnectError(
                f"{host} is one of the platform’s own addresses, or resolves to none."
            )
        chosen = f"{_canonical(host)}:{port}" in self._addresses.settings_hosts
        if not chosen and self._addresses.private_unnamed(host, vetted):
            raise AddressRefused(PRIVATE_ADDRESS.format(host=host))
        refused: list[Exception] = []
        for address in sorted(vetted, key=lambda ip: (ip.version, int(ip))):
            try:
                return await self._network.connect_tcp(
                    str(address), port, timeout, local_address, socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                refused.append(error)
        raise refused[-1]

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("A system’s address is never a socket file.")

    async def sleep(self, seconds: float) -> None:
        await self._network.sleep(seconds)


def platform_addresses(settings: Settings) -> PlatformAddresses:
    browsers = [settings.public_base_url]
    if settings.simulation is not None and settings.simulation.editor_url:
        browsers.append(settings.simulation.editor_url)
    urls = [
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
    given = [
        *(key.asks for key in settings.n8n_keys.values()),
        settings.teams_webhook_url,
        settings.teams_requests_webhook_url,
        settings.teams_tell_webhook_url,
    ]
    called = frozenset(host for url in urls for host in _setting_hosts(url))
    browser_only = frozenset(host for url in browsers for host in _setting_hosts(url)) - called
    addresses = PlatformAddresses(
        called | browser_only,
        frozenset(settings.platform_services),
        private_hosts=frozenset(settings.private_system_hosts),
        settings_hosts=frozenset(f"{_canonical(host)}:443" for host in settings.teams_flow_hosts)
        | {server for url in given if url is not None for server in _setting_servers(url)},
        test_environment=is_test_environment(settings.public_base_url),
        browser_only_hosts=browser_only,
    )
    if ours := sorted(host for host in addresses.private_hosts if addresses.own_host(host)):
        # n8n reads the same list, and would let a block reach the service by that name.
        raise ConfigError(
            f"PRIVATE_SYSTEM_HOSTS names {ours[0]}, one of the platform’s own services. "
            "Take it out."
        )
    return addresses


def _setting_hosts(url: str) -> list[str]:
    """A setting's hosts, read as the platform's own code reads it, whatever its query holds."""
    try:
        written = urlsplit(url).hostname
    except ValueError:
        written = None
    if not written:
        raise ConfigError(
            "A setting platform-api calls has no host it can read, so the platform’s own "
            "addresses would leave it out. Write it as scheme://host."
        )
    return [_canonical(host) for host in written.split(",")]


def _setting_servers(url: str) -> list[str]:
    """A web address in the settings, as the host:port a call to it connects to."""
    hosts, parts = _setting_hosts(url), urlsplit(url)
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise ConfigError("A setting platform-api calls has a port it can’t read.") from None
    return [f"{host}:{port}" for host in hosts]


def host_of(address: str) -> str | None:
    """The one host an address names, in lower case, without the root's dot, and an IP address
    in its usual form. None when there is no single host every reader reads the same way: the
    address holds a character a URL parser drops, maps or reads as a slash, a host list, or for
    Postgres a query parameter not on POSTGRES_QUERY, a # or a second @; its scheme is not on
    SCHEMES; its host ends in a number but isn't an IP address in its usual form; or it is
    neither a URL nor a bare host and port."""
    text = address.strip()
    if not text or not text.isascii() or _UNCLEAR.search(text):
        return None
    if (ip := _ip(text.removeprefix("[").removesuffix("]"))) is not None:
        return str(ip)
    if scheme_match := _SCHEME.match(text):
        scheme, url = scheme_match[1].lower(), text
        if scheme not in SCHEMES:
            return None
    elif _BARE.fullmatch(text) and text.partition(":")[0].lower() not in SPECIAL:
        scheme, url = "", f"//{text}"
    else:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        return None
    authority = parts.netloc.rpartition("@")[2]
    if not host or "%" in authority or "," in authority:
        return None
    if scheme in POSTGRES:
        # libpq has no fragment, and looks for the user's @ past a ?, so it would read either
        # differently from urlsplit.
        if "#" in text or text.count("@") > 1 or text.count("@") != parts.netloc.count("@"):
            return None
        if not {key for key, _ in parse_qsl(parts.query, keep_blank_values=True)} <= POSTGRES_QUERY:
            return None
    host = host.rstrip(".")
    if (ip := _ip(host)) is not None:
        return str(ip)
    return None if _ENDS_IN_NUMBER.search(host) else host


def carried(ip: IpAddress) -> IpAddress:
    """The IPv4 address an IPv6 one carries, mapped, 6to4 or NAT64, or the address itself."""
    if isinstance(ip, IPv6Address):
        inside = ip.ipv4_mapped or ip.sixtofour
        if inside is None and ip in NAT64:
            inside = IPv4Address(ip.packed[-4:])
        if inside is not None:
            return inside
    return ip


def in_blocked_range(ip: IpAddress) -> bool:
    return any(address in network for address in {ip, carried(ip)} for network in BLOCKED)


def _canonical(host: str) -> str:
    host = host.strip().lower().rstrip(".")
    return host if (ip := _ip(host)) is None else str(ip)


def _ip(host: str) -> IpAddress | None:
    """An IP address in its usual form only, so every reader reads it alike."""
    try:
        return ip_address(host)
    except ValueError:
        return None


def _machine(host: str) -> bool:
    """A name for the machine the stack runs on."""
    return host in MACHINE or host.endswith(".localhost")


def _machine_or_cloud(ip: IpAddress) -> bool:
    ip = carried(ip)
    return (
        ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or ip in METADATA
        or (isinstance(ip, IPv4Address) and ip in SHARED)
    )
