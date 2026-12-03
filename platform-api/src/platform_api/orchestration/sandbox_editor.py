"""The one port to the sandbox n8n's editor on a laptop (ADR 0058, decision 3).

The sandbox n8n sits on internal networks only, and Docker publishes no port from an internal
network. So deploy/compose.simulation-editor.yaml runs this beside it, on the sandbox's network and
on one network of its own, whose port Docker publishes on 127.0.0.1 alone. It listens only at its
address on that network of its own, so nothing in the sandbox can open it, and it passes requests
to the one address it was given, n8n's editor, and nowhere else. It reads no setting and holds no
key.

People open the editor at its own host name, such as sandbox.localhost:5690, so a browser never
sends it the cookies of the real n8n on localhost or 127.0.0.1 (cookies follow the host name, not
the port). Each request is read and checked before any of it goes on:

- it must be HTTP/1.1, with a target of a path and an optional query in plain URL characters,
  headers it can read, and its body's length in Content-Length. A path with a '.' or '..' part,
  '//', an encoded dot, slash or backslash, or any encoding in its first part is refused too.
  Anything else is 400, so nothing reads one way here and another way to n8n;
- its Host must be exactly the editor's, so a page whose name was rebound to 127.0.0.1 gets 421;
- an Origin, when sent, must be the editor's own, else 403;
- the path's first part must be one the editor needs, from n8n 2.42.6 itself: its pages, its
  files and its REST API. Anything else is 404, which covers n8n's webhooks, forms, MCP and OAuth
  endpoints, its public API, and any prefix not known here. A workflow published in the sandbox
  can't be called from a browser;
- the one upgrade let through is the editor's push connection, a WebSocket at /rest/push;
- a request that would add, change or remove a key is 403: a POST, PUT, PATCH or DELETE whose path,
  decoded and in any case, has a part named credentials or free-credits. Those are n8n 2.42.6's
  routes that save a key: its credentials API under /rest/credentials, Instance AI's gateway, an
  agent's Slack app and free AI credits. The sandbox holds only the mock keys the simulation
  gateway makes through n8n's own API, so nobody can put a real key there by hand. The editor
  still lists them.

It takes one request per connection: it asks n8n to close the connection after its answer, and
reads nothing more from the browser, so a second request can't follow unchecked. A WebSocket, once
checked, is passed through both ways.

    python -I -m platform_api.orchestration.sandbox_editor \\
        --listen sandbox-editor:5678 --to n8n:5678 --host sandbox.localhost:5690
"""

import argparse
import asyncio
import contextlib
import logging
import re
import socket
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import unquote

MAX_CONNECTIONS: Final = 64
"""A browser opens a few at a time. More waiting at once is something else, and is closed."""
IDLE_SECONDS: Final = 600.0
"""A connection quiet this long in both directions is closed. n8n's editor keeps its push
connection alive well inside it."""
CONNECT_SECONDS: Final = 10.0
CHUNK: Final = 65536
HEAD_LIMIT: Final = 32 * 1024
"""The most a request line and its headers may take."""
BODY_LIMIT: Final = 64 * 1024 * 1024
"""Past n8n's own limit of 16 MiB, so n8n gives its own answer up to there."""

EDITOR_PATHS: Final = frozenset(
    {
        # The page at / and n8n's REST API, which the editor calls, with its push connection.
        "",
        "rest",
        # Files the editor loads: n8n-editor-ui's dist folder (assets, static, favicon.ico and the
        # two tree-sitter files), and the routes n8n serves to signed-in people for node types,
        # icons and schemas (server.js, protectTypeFiles and registerAuthenticatedRoutes).
        "assets",
        "static",
        "favicon.ico",
        "tree-sitter.wasm",
        "tree-sitter-bash.wasm",
        "types",
        "icons",
        "schemas",
        # n8n's health, which compose's health check asks.
        "healthz",
        # The editor's own pages, the first part of each path in its router (app-*.js), but SAML,
        # OAuth consent and the API tutorial, which editing in the sandbox doesn't use.
        "assistant",
        "change-password",
        "collections",
        "confirm-email-change",
        "credentials",
        "entity-not-authorized",
        "entity-not-found",
        "executions",
        "forgot-password",
        "home",
        "insights",
        "instance-ai",
        "projects",
        "resource-center",
        "reviews",
        "settings",
        "setup",
        "shared",
        "signin",
        "signout",
        "signup",
        "templates",
        "variables",
        "workflow",
        "workflows",
    }
)
"""The first part of each path the editor needs, read from n8n 2.42.6. Every other path is 404:
n8n's webhook, form and MCP endpoints, live, test and waiting, its OAuth server and MCP routes, its
public API and metrics, and whatever a later n8n adds."""
PUSH_PATH: Final = "/rest/push"
METHODS: Final = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
WRITES: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
KEY_PARTS: Final = frozenset({"credentials", "free-credits"})
"""A path part that marks one of n8n 2.42.6's routes that save a key, read from the image's
controllers that create or change a credential."""
DROPPED: Final = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-connection",
        "upgrade",
        "te",
        "trailer",
        "forwarded",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-forwarded-port",
        "x-real-ip",
    }
)
"""Headers that steer the connection or claim where a request came from. This sets its own."""

REQUEST_LINE: Final = re.compile(rb"([A-Z]+) ([\x21-\x7e]+) HTTP/1\.1")
PATH_CHARACTERS: Final = r"A-Za-z0-9\-._~!$&'()*+,;=:@"
TARGET: Final = re.compile(
    rf"(/(?:[{PATH_CHARACTERS}/]|%[0-9A-Fa-f]{{2}})*)"
    rf"(?:\?(?:[{PATH_CHARACTERS}/?\[\]]|%[0-9A-Fa-f]{{2}})*)?"
)
"""A path, then an optional query, in plain URL characters or %XX. The query may also hold
'?', '[' and ']', which the editor's REST calls send. No '#', no backslash, no space."""
TOKEN: Final = re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
VALUE: Final = re.compile(rb"[\t\x20-\x7e\x80-\xff]*")
ENCODED_DOT_OR_SLASH: Final = re.compile(r"%2e|%2f|%5c", re.IGNORECASE)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Address:
    host: str
    port: int


def address(text: str) -> Address:
    host, sep, port = text.rpartition(":")
    if not sep or not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise argparse.ArgumentTypeError(f"{text!r} is not host:port")
    return Address(host, int(port))


@dataclass(frozen=True)
class Request:
    method: str
    target: str
    headers: tuple[tuple[bytes, bytes], ...]
    length: int
    upgrade: bool


class Refused(Exception):
    def __init__(self, status: int, reason: str, words: str) -> None:
        super().__init__(words)
        self.status = status
        self.reason = reason
        self.words = words


def bad(words: str) -> Refused:
    return Refused(400, "Bad Request", words)


def read_request(head: bytes, host: str) -> Request:
    """The request line and headers, up to the blank line, read and checked. Raises Refused."""
    if not head.endswith(b"\r\n\r\n"):
        raise bad("The request has no end to its headers.")
    lines = head[:-4].split(b"\r\n")
    if any(b"\n" in line or b"\r" in line for line in lines):
        raise bad("A line ends without a carriage return.")
    first = REQUEST_LINE.fullmatch(lines[0])
    if first is None:
        raise bad("The request line isn't an HTTP/1.1 request.")
    method, target = first.group(1).decode(), first.group(2).decode()
    shaped = TARGET.fullmatch(target)
    if shaped is None:
        raise bad("The request's target isn't a plain path and query.")
    if method not in METHODS:
        raise Refused(405, "Method Not Allowed", f"{method} isn't taken here.")
    headers: list[tuple[bytes, bytes]] = []
    for line in lines[1:]:
        name, colon, value = line.partition(b":")
        if not colon or TOKEN.fullmatch(name) is None:
            raise bad("A header can't be read.")
        value = value.strip(b" \t")
        if VALUE.fullmatch(value) is None:
            raise bad("A header holds a control character.")
        headers.append((name, value))
    named = _named(headers)
    _check_host(named, host)
    _check_origin(named, host)
    if b"transfer-encoding" in named:
        raise bad("A body must come with its Content-Length.")
    length = _length(named)
    upgrade = b"upgrade" in named
    path = shaped.group(1)
    _check_path(path)
    _check_key_write(method, path)
    if upgrade:
        _check_upgrade(named, method, path, length)
    return Request(method, target, tuple(headers), length, upgrade)


def _named(headers: Sequence[tuple[bytes, bytes]]) -> dict[bytes, list[bytes]]:
    named: dict[bytes, list[bytes]] = {}
    for name, value in headers:
        named.setdefault(name.lower(), []).append(value)
    return named


def _check_host(named: dict[bytes, list[bytes]], host: str) -> None:
    hosts = named.get(b"host", [])
    if len(hosts) != 1:
        raise bad("A request needs one Host.")
    if hosts[0].decode(errors="replace").lower() != host.lower():
        raise Refused(421, "Misdirected Request", f"This editor answers only at {host}.")


def _check_origin(named: dict[bytes, list[bytes]], host: str) -> None:
    origins = named.get(b"origin")
    if origins is None:
        return
    if len(origins) != 1:
        raise bad("A request may have one Origin.")
    if origins[0].decode(errors="replace").lower() != f"http://{host}".lower():
        raise Refused(403, "Forbidden", "This editor takes requests from its own pages only.")


def _length(named: dict[bytes, list[bytes]]) -> int:
    lengths = set(named.get(b"content-length", []))
    if not lengths:
        return 0
    if len(lengths) != 1:
        raise bad("The request gives two lengths.")
    [text] = lengths
    if not text.isdigit() or len(text) > 12:
        raise bad("The request's length isn't a number.")
    if int(text) > BODY_LIMIT:
        raise Refused(413, "Content Too Large", "The request's body is too large.")
    return int(text)


def _check_path(path: str) -> None:
    """Refuses a path that could read one way here and another way to n8n, then any whose first
    part the editor doesn't need."""
    parts = path.split("/")
    if (
        "//" in path
        or any(part in (".", "..") for part in parts)
        or ENCODED_DOT_OR_SLASH.search(path)
        or "%" in parts[1]
    ):
        raise bad("The path holds a part this editor doesn't take.")
    if parts[1].lower() not in EDITOR_PATHS:
        raise Refused(404, "Not Found", "The sandbox n8n's editor doesn't serve this.")


def _check_key_write(method: str, path: str) -> None:
    parts = {part.lower() for part in unquote(path).split("/")}
    if method in WRITES and parts & KEY_PARTS:
        raise Refused(
            403, "Forbidden", "The sandbox holds practice keys only, so no key can be added here."
        )


def _check_upgrade(named: dict[bytes, list[bytes]], method: str, path: str, length: int) -> None:
    connection = b",".join(named.get(b"connection", [])).lower()
    upgrades = named.get(b"upgrade", [])
    if (
        method != "GET"
        or path != PUSH_PATH
        or length
        or [u.lower() for u in upgrades] != [b"websocket"]
        or b"upgrade" not in [part.strip() for part in connection.split(b",")]
    ):
        raise bad("The one upgrade taken here is the editor's push connection.")


def head_bytes(request: Request) -> bytes:
    """The request's head as it goes to n8n: the same line and headers, but those that steer the
    connection, which this sets itself."""
    lines = [f"{request.method} {request.target} HTTP/1.1".encode()]
    lines += [
        name + b": " + value
        for name, value in request.headers
        if name.lower().decode() not in DROPPED
    ]
    if request.upgrade:
        lines += [b"Connection: Upgrade", b"Upgrade: websocket"]
    else:
        lines.append(b"Connection: close")
    return b"\r\n".join(lines) + b"\r\n\r\n"


def refusal(refused: Refused) -> bytes:
    body = f"{refused.words}\n".encode()
    return (
        f"HTTP/1.1 {refused.status} {refused.reason}\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode() + body


class Forward:
    """Each connection to `listen` carries one checked request to `target`."""

    def __init__(
        self,
        target: Address,
        host: str,
        *,
        limit: int = MAX_CONNECTIONS,
        idle: float = IDLE_SECONDS,
    ) -> None:
        self._target = target
        self._host = host
        self._limit = limit
        self._idle = idle
        self._open = 0

    async def serve(self, listen: Address) -> asyncio.Server:
        """Listens at the listen host's own address, never on every address."""
        bound = socket.gethostbyname(listen.host)
        return await asyncio.start_server(self.handle, bound, listen.port, limit=HEAD_LIMIT)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._open >= self._limit:
            log.warning("closed a connection: %d already open", self._open)
            await _close(writer)
            return
        self._open += 1
        try:
            request = await self._read(reader, writer)
            if request is not None:
                await self._pass(request, reader, writer)
        finally:
            self._open -= 1
            await _close(writer)

    async def _read(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> Request | None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), self._idle)
            return read_request(head, self._host)
        except asyncio.LimitOverrunError:
            refused = Refused(431, "Request Header Fields Too Large", "The headers are too long.")
        except asyncio.IncompleteReadError, TimeoutError, OSError:
            return None
        except Refused as error:
            refused = error
        log.info("refused a request: %d %s", refused.status, refused.reason)
        with contextlib.suppress(OSError):
            writer.write(refusal(refused))
            await writer.drain()
        return None

    async def _pass(
        self, request: Request, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_connection(self._target.host, self._target.port), CONNECT_SECONDS
            )
        except OSError, TimeoutError:
            log.warning("the editor did not answer")
            with contextlib.suppress(OSError):
                writer.write(refusal(Refused(502, "Bad Gateway", "n8n's editor didn't answer.")))
                await writer.drain()
            return
        try:
            up_writer.write(head_bytes(request))
            if request.upgrade:
                await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))
            else:
                await asyncio.gather(
                    self._body(reader, up_writer, request.length), self._pipe(up_reader, writer)
                )
        finally:
            await _close(up_writer)

    async def _body(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, length: int
    ) -> None:
        """Passes exactly the body's length, and reads nothing after it."""
        left = length
        try:
            while left:
                data = await asyncio.wait_for(reader.read(min(CHUNK, left)), self._idle)
                if not data:
                    return
                left -= len(data)
                writer.write(data)
                await writer.drain()
        except OSError, TimeoutError:
            writer.close()

    async def _pipe(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Copies one direction until it ends, then ends it on the other side too."""
        try:
            while data := await asyncio.wait_for(reader.read(CHUNK), self._idle):
                writer.write(data)
                await writer.drain()
        except OSError, TimeoutError:
            writer.close()
            return
        with contextlib.suppress(OSError):
            if writer.can_write_eof():
                writer.write_eof()
            else:
                writer.close()


async def _close(writer: asyncio.StreamWriter) -> None:
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()


async def _run(listen: Address, target: Address, host: str) -> None:
    server = await Forward(target, host).serve(listen)
    where = ", ".join(str(s.getsockname()) for s in server.sockets)
    log.info("passing %s to %s:%d for %s", where, target.host, target.port, host)
    async with server:
        await server.serve_forever()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -I -m platform_api.orchestration.sandbox_editor",
        description="Passes checked requests for the sandbox n8n's editor, and nothing else.",
    )
    parser.add_argument("--listen", type=address, required=True, help="host:port to listen at")
    parser.add_argument("--to", type=address, required=True, help="n8n's editor, host:port")
    parser.add_argument(
        "--host",
        type=address,
        required=True,
        help="the editor's own host:port, as a browser sends it in Host",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    host = f"{args.host.host}:{args.host.port}"
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run(args.listen, args.to, host))
    return 0


if __name__ == "__main__":
    sys.exit(main())
