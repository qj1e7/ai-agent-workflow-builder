"""The one port to the sandbox n8n's editor: each request is checked before it reaches n8n, at the
editor's own host name, so the real n8n's cookies and a rebound page's requests never reach it."""

import argparse
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import pytest

from platform_api.orchestration.sandbox_editor import (
    EDITOR_PATHS,
    Address,
    Forward,
    Refused,
    address,
    head_bytes,
    read_request,
)

pytestmark = pytest.mark.anyio

HOST = "sandbox.localhost:5690"
ORIGIN = f"http://{HOST}"


@dataclass
class Editor:
    """n8n's editor stands in: it keeps each request's head and body, answers, and closes. An
    upgrade it answers 101 and then echoes."""

    address: Address
    seen: list[tuple[bytes, bytes]] = field(default_factory=list[tuple[bytes, bytes]])


@asynccontextmanager
async def editor() -> AsyncIterator[Editor]:
    found: list[Editor] = []

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1])
        body = await reader.readexactly(length)
        found[0].seen.append((head, body))
        if b"Upgrade: websocket" in head:
            writer.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n")
            while data := await reader.read(100):
                writer.write(b"echo " + data)
                await writer.drain()
        else:
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    found.append(Editor(Address("127.0.0.1", server.sockets[0].getsockname()[1])))
    async with server:
        yield found[0]


@asynccontextmanager
async def door(forward: Forward) -> AsyncIterator[Address]:
    server = await forward.serve(Address("localhost", 0))
    async with server:
        yield Address("127.0.0.1", server.sockets[0].getsockname()[1])


async def send(at: Address, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection(at.host, at.port)
    writer.write(request)
    await writer.drain()
    answer = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return answer


def get(path: str, *headers: str, host: str = HOST) -> bytes:
    lines = [f"GET {path} HTTP/1.1", f"Host: {host}", *headers]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


async def test_an_editor_page_and_a_signed_in_post_reach_n8n_whole():
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        assert (await send(at, get("/signin", f"Origin: {ORIGIN}"))).endswith(b"\r\n\r\nok")
        body = b'{"emailOrLdapLoginId":"a@example.com","password":"x"}'
        post = (
            f"POST /rest/login HTTP/1.1\r\nHost: {HOST}\r\nOrigin: {ORIGIN}\r\n"
            f"Cookie: n8n-auth=abc\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode() + body
        assert (await send(at, post)).startswith(b"HTTP/1.1 200 OK")
    [(_, first), (head, sent)] = n8n.seen
    assert first == b""
    assert sent == body
    assert head.startswith(b"POST /rest/login HTTP/1.1\r\n")
    assert b"Cookie: n8n-auth=abc\r\n" in head and b"Connection: close\r\n" in head


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1:5690", "localhost:5690", "sandbox.localhost:5678", "evil.example:5690", ""],
)
async def test_a_request_for_another_host_is_refused_before_n8n_sees_it(host: str):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, get("/rest/settings", host=host))
    assert answer.startswith(b"HTTP/1.1 421 ")
    assert n8n.seen == []


async def test_a_request_with_no_host_or_two_is_refused():
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        none = b"GET / HTTP/1.1\r\n\r\n"
        two = get("/", f"Host: {HOST}")
        assert (await send(at, none)).startswith(b"HTTP/1.1 400 ")
        assert (await send(at, two)).startswith(b"HTTP/1.1 400 ")
    assert n8n.seen == []


@pytest.mark.parametrize(
    "origin",
    ["http://localhost:5690", "http://127.0.0.1:5690", "https://sandbox.localhost:5690", "null"],
)
async def test_a_request_from_another_origin_is_refused(origin: str):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, get("/rest/credentials", f"Origin: {origin}"))
    assert answer.startswith(b"HTTP/1.1 403 ")
    assert n8n.seen == []


def sent(method: str, path: str, body: bytes = b"{}") -> bytes:
    return (
        f"{method} {path} HTTP/1.1\r\nHost: {HOST}\r\nOrigin: {ORIGIN}\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode() + body


KEY_WRITES = [
    "/rest/credentials",
    "/rest/credentials/",
    "/rest/credentials/sim-mock-github",
    "/rest/credentials/test",
    "/rest/credentials/sim-mock-github/transfer",
    "/rest/credentials/sim-mock-github/share",
    "/rest/credentials?includeData=true",
    "/REST/Credentials",
    "/rest/%63redentials",
    "/rest/instance-ai/gateway/credentials",
    "/rest/projects/p1/agents/v2/a1/integrations/slack/managed/credentials",
    "/rest/projects/p1/agents/v2/a1/integrations/slack/managed/credentials/c1/finalize",
    "/rest/ai/free-credits",
]
"""Each route of n8n 2.42.6 that saves a key, read from the image: the credentials API, Instance
AI's gateway, an agent's Slack app, and free AI credits, in the case and spelling n8n would still
route."""


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("path", KEY_WRITES)
async def test_nobody_can_add_change_or_remove_a_key_in_the_sandbox_by_hand(method: str, path: str):
    """The sandbox holds only the mock keys the gateway makes through n8n's API (P2), so a real key
    typed into its editor never reaches n8n."""
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, sent(method, path))
    assert answer.startswith(b"HTTP/1.1 403 ")
    assert n8n.seen == []


@pytest.mark.parametrize(
    "request_bytes",
    [
        get("/rest/credentials"),
        get("/rest/credentials/sim-mock-github"),
        get("/credentials"),
        sent("POST", "/rest/workflows"),
        sent("PATCH", "/rest/workflows/w1"),
        sent("POST", "/rest/login"),
    ],
)
async def test_the_keys_can_still_be_listed_and_a_workflow_saved(request_bytes: bytes):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, request_bytes)
    assert answer.startswith(b"HTTP/1.1 200 OK")
    assert len(n8n.seen) == 1


@pytest.mark.parametrize(
    "path",
    [
        "/webhook/abc",
        "/webhook-test/abc",
        "/webhook-waiting/12",
        "/form/abc",
        "/form-test/abc",
        "/form-waiting/12",
        "/mcp/abc",
        "/mcp-test/abc",
        "/mcp-server/http",
        "/mcp-oauth/authorize",
        "/oauth/token",
        "/oauth/consent",
        "/.well-known/oauth-authorization-server",
        "/api/v1/workflows",
        "/metrics",
        "/e2e/reset",
        "/saml/onboarding",
        "/tutorial/api/menu",
        "/WEBHOOK/abc",
        "/Form/abc",
        "/webhook",
        "/api?x=1",
        "/webhook;x/abc",
        "/a-prefix-n8n-adds-later/abc",
        "/restx/abc",
        "/assets-not/abc",
    ],
)
async def test_any_path_the_editor_does_not_need_is_refused(path: str):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, get(path))
    assert answer.startswith(b"HTTP/1.1 404 ")
    assert n8n.seen == []


@pytest.mark.parametrize(
    "path",
    [
        "/rest/settings#x",
        "/#/webhook/abc",
        "/webhook#",
        "/%77ebhook/abc",
        "/%57EBHOOK/abc",
        "/rest%2fwebhook/abc",
        "/rest/%2e%2e/webhook/abc",
        "/rest/%2E%2E/webhook/abc",
        "/rest/%2Fwebhook",
        "/rest/a%2fb",
        "/rest/%5cwebhook",
        "/rest/%5Cwebhook",
        "/rest\\..\\webhook/abc",
        "/rest/../webhook/abc",
        "/rest/./x",
        "/./webhook/abc",
        "/..",
        "//webhook/abc",
        "/rest//webhook",
        "/rest/x?a=b#c",
        "/rest/x?a=<b>",
        '/rest/x?a="b"',
        "http://n8n:5678/rest/settings",
        "*",
    ],
)
async def test_a_target_that_could_read_another_way_is_refused_with_400(path: str):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        assert (await send(at, get(path))).startswith(b"HTTP/1.1 400 ")
    assert n8n.seen == []


EDITOR_PAGES = {
    "": "/",
    "rest": "/rest/workflows?filter=%7B%22isArchived%22%3Afalse%7D&select[]=id&sortBy=a:desc",
    "assets": "/assets/index-Bps3wcx5.js",
    "static": "/static/base-path.js",
    "favicon.ico": "/favicon.ico",
    "tree-sitter.wasm": "/tree-sitter.wasm",
    "tree-sitter-bash.wasm": "/tree-sitter-bash.wasm",
    "types": "/types/nodes.json",
    "icons": "/icons/n8n-nodes-base/dist/nodes/Code/code.svg",
    "schemas": "/schemas/n8n-nodes-base.github/1.1/release/getAll.json",
    "healthz": "/healthz/readiness",
    "assistant": "/assistant",
    "change-password": "/change-password?token=x",
    "collections": "/collections/abc",
    "confirm-email-change": "/confirm-email-change?token=x",
    "credentials": "/credentials",
    "entity-not-authorized": "/entity-not-authorized/workflow",
    "entity-not-found": "/entity-not-found/credential",
    "executions": "/executions",
    "forgot-password": "/forgot-password",
    "home": "/home/workflows",
    "insights": "/insights",
    "instance-ai": "/instance-ai/abc",
    "projects": "/projects/abc/workflows",
    "resource-center": "/resource-center",
    "reviews": "/reviews/abc",
    "settings": "/settings/personal",
    "setup": "/setup",
    "shared": "/shared",
    "signin": "/signin?redirect=%2Fhome%2Fworkflows",
    "signout": "/signout",
    "signup": "/signup?token=x",
    "templates": "/templates/",
    "variables": "/variables",
    "workflow": "/workflow/abc/executions",
    "workflows": "/workflows",
}
"""One path for each first part the editor needs, as the editor asks for it."""


def test_each_path_the_editor_needs_has_a_case():
    assert set(EDITOR_PAGES) == EDITOR_PATHS


@pytest.mark.parametrize("path", sorted(EDITOR_PAGES.values()))
async def test_each_path_the_editor_needs_is_passed_on(path: str):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        assert (await send(at, get(path))).endswith(b"ok")
    [(head, _)] = n8n.seen
    assert head.startswith(f"GET {path} HTTP/1.1\r\n".encode())


async def test_the_editors_push_websocket_is_passed_through_both_ways():
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        reader, writer = await asyncio.open_connection(at.host, at.port)
        writer.write(
            get(
                "/rest/push?pushRef=abc",
                f"Origin: {ORIGIN}",
                "Connection: keep-alive, Upgrade",
                "Upgrade: websocket",
                "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
                "Sec-WebSocket-Version: 13",
            )
        )
        await writer.drain()
        assert (await reader.readuntil(b"\r\n\r\n")).startswith(b"HTTP/1.1 101 ")
        writer.write(b"frame")
        await writer.drain()
        assert await asyncio.wait_for(reader.readexactly(10), 5) == b"echo frame"
        writer.close()
    [(head, _)] = n8n.seen
    assert b"Connection: Upgrade\r\nUpgrade: websocket\r\n" in head
    assert b"keep-alive" not in head


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/webhook/abc", ["Connection: Upgrade", "Upgrade: websocket"]),
        ("/rest/workflows", ["Connection: Upgrade", "Upgrade: websocket"]),
        ("/rest/push", ["Connection: Upgrade", "Upgrade: h2c"]),
        ("/rest/push", ["Upgrade: websocket"]),
    ],
)
async def test_any_other_upgrade_is_refused(path: str, headers: list[str]):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, get(path, f"Origin: {ORIGIN}", *headers))
    assert answer[:12] in (b"HTTP/1.1 400", b"HTTP/1.1 404")
    assert n8n.seen == []


@pytest.mark.parametrize(
    "request_bytes",
    [
        b"GET / HTTP/1.0\r\nHost: sandbox.localhost:5690\r\n\r\n",
        b"GET http://n8n:5678/ HTTP/1.1\r\nHost: sandbox.localhost:5690\r\n\r\n",
        b"GET / HTTP/1.1\nHost: sandbox.localhost:5690\r\n\r\n",
        b"GET / HTTP/1.1\r\nHost: sandbox.localhost:5690\r\n folded\r\n\r\n",
        b"GET / HTTP/1.1\r\nHost : sandbox.localhost:5690\r\n\r\n",
        b"POST /rest/x HTTP/1.1\r\nHost: sandbox.localhost:5690\r\n"
        b"Transfer-Encoding: chunked\r\n\r\n",
        b"POST /rest/x HTTP/1.1\r\nHost: sandbox.localhost:5690\r\nContent-Length: 1\r\n"
        b"Content-Length: 2\r\n\r\nab",
        b"POST /rest/x HTTP/1.1\r\nHost: sandbox.localhost:5690\r\nContent-Length: -1\r\n\r\n",
        b"GET / HTTP/1.1\r\nHost: sandbox.localhost:5690\r\nX: a\x00b\r\n\r\n",
    ],
)
async def test_a_request_it_cannot_read_is_refused_with_400(request_bytes: bytes):
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        assert (await send(at, request_bytes)).startswith(b"HTTP/1.1 400 ")
    assert n8n.seen == []


async def test_connect_trace_and_others_are_refused():
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, b"TRACE / HTTP/1.1\r\nHost: sandbox.localhost:5690\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 405 ")
    assert n8n.seen == []


async def test_headers_past_the_limit_are_refused():
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        answer = await send(at, get("/", "X-Big: " + "a" * 40_000))
    assert answer.startswith(b"HTTP/1.1 431 ")
    assert n8n.seen == []


async def test_a_second_request_on_the_connection_never_reaches_n8n():
    async with editor() as n8n, door(Forward(n8n.address, HOST)) as at:
        both = get("/rest/settings") + get("/webhook/abc")
        answer = await send(at, both)
    assert answer.endswith(b"ok")
    [(head, body)] = n8n.seen
    assert head.startswith(b"GET /rest/settings ") and body == b""


def test_headers_that_steer_the_connection_or_claim_a_sender_are_replaced():
    request = read_request(
        get(
            "/rest/settings",
            "Connection: keep-alive",
            "Keep-Alive: timeout=5",
            "X-Forwarded-Host: localhost:5678",
            "X-Forwarded-For: 10.0.0.1",
            "Forwarded: for=10.0.0.1",
            "Accept: */*",
        ),
        HOST,
    )
    sent = head_bytes(request)
    assert sent == (
        b"GET /rest/settings HTTP/1.1\r\nHost: sandbox.localhost:5690\r\nAccept: */*\r\n"
        b"Connection: close\r\n\r\n"
    )


def test_the_host_and_origin_are_compared_without_case():
    request = read_request(
        get("/", "Origin: HTTP://Sandbox.Localhost:5690", host=HOST.upper()), HOST
    )
    assert request.target == "/"
    with pytest.raises(Refused) as refused:
        read_request(get("/", host="sandbox.localhost:5691"), HOST)
    assert refused.value.status == 421


async def test_an_editor_that_does_not_answer_is_a_502():
    closed = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = closed.sockets[0].getsockname()[1]
    closed.close()
    await closed.wait_closed()
    async with door(Forward(Address("127.0.0.1", port), HOST)) as at:
        assert (await send(at, get("/"))).startswith(b"HTTP/1.1 502 ")


async def test_it_listens_only_at_the_listen_hosts_own_address():
    async with editor() as n8n:
        server = await Forward(n8n.address, HOST).serve(Address("localhost", 0))
        async with server:
            assert {s.getsockname()[0] for s in server.sockets} == {"127.0.0.1"}


async def test_connections_past_the_limit_are_closed():
    async with editor() as n8n, door(Forward(n8n.address, HOST, limit=1)) as at:
        first_reader, first = await asyncio.open_connection(at.host, at.port)
        second_reader, second = await asyncio.open_connection(at.host, at.port)
        assert await asyncio.wait_for(second_reader.read(), 5) == b""
        first.write(get("/"))
        await first.drain()
        assert (await asyncio.wait_for(first_reader.read(), 5)).endswith(b"ok")
        first.close()
        second.close()


async def test_a_quiet_connection_is_closed():
    async with editor() as n8n, door(Forward(n8n.address, HOST, idle=0.2)) as at:
        reader, writer = await asyncio.open_connection(at.host, at.port)
        assert await asyncio.wait_for(reader.read(), 5) == b""
        writer.close()
    assert n8n.seen == []


@pytest.mark.parametrize("text", ["n8n", "n8n:", ":5678", "n8n:http", "n8n:0", "n8n:70000"])
def test_an_address_needs_a_host_and_a_port(text: str):
    with pytest.raises(argparse.ArgumentTypeError):
        address(text)


def test_an_address_is_read():
    assert address("n8n:5678") == Address("n8n", 5678)
