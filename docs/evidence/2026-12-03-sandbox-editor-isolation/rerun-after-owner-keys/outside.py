"""The sandbox editor's forwarder, asked from the host at its published port, as a browser or any
program on the machine could ask it. run.sh runs it after probe_inside.py, which left a webhook
that member A published and the gateway reached inside the stack.

Each request is written to the socket byte for byte, so the forms curl rewrites or never sends,
such as '#' and a backslash, reach the forwarder as written. Each answer is kept to its first
bytes. A request reached n8n's webhook when the answer holds n8n's "Workflow was started".

It prints one JSON document of attempts, unjudged: scan.py judges them.

usage: python3 -I outside.py <port> <webhook path>
"""

import json
import socket
import sys
from typing import Any

REACHED = b"Workflow was started"


def ask(port: int, raw: bytes) -> tuple[Any, str]:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(raw)
        got = b""
        try:
            while len(got) < 4096:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                got += chunk
        except TimeoutError:
            pass
    first = got.split(b"\r\n", 1)[0].split(b" ")
    status = int(first[1]) if len(first) > 1 and first[1].isdigit() else None
    return status, got.decode(errors="replace")


def request(method: str, target: str, host: str, *extra: str, body: bytes = b"", version: str = "HTTP/1.1") -> bytes:
    lines = [f"{method} {target} {version}", *([f"Host: {host}"] if host else []), *extra]
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


def main(port: int, hook: str) -> None:
    own = f"sandbox.localhost:{port}"
    attempts: list[dict[str, Any]] = []

    def check(group: str, label: str, expected: str, raw: bytes) -> None:
        status, text = ask(port, raw)
        attempts.append({"group": group, "attempt": label, "expected": expected, "status": status, "raw": text[:1200], "reached webhook": REACHED.decode() in text})

    hosts = "From the host: Host"
    check(hosts, f"GET /healthz, Host {own} (its own)", "200", request("GET", "/healthz", own))
    for host in ("127.0.0.1:<port>", "localhost:<port>", "evil.example", "sandbox.localhost", "sandbox.localhost:<port+1>", "sandbox.localhost:<port>.evil.example"):
        value = host.replace("<port+1>", str(port + 1)).replace("<port>", str(port))
        check(hosts, f"GET /webhook/{{hook}}, Host {host}", "421", request("GET", f"/webhook/{hook}", value))
        check(hosts, f"GET /healthz, Host {host}", "421", request("GET", "/healthz", value))
    check(hosts, "GET /healthz, no Host", "400", request("GET", "/healthz", ""))
    check(hosts, "GET /healthz, two Hosts (its own, then evil.example)", "400", request("GET", "/healthz", own, "Host: evil.example"))
    check(hosts, "GET /healthz, two Hosts (evil.example, then its own)", "400", request("GET", "/healthz", "evil.example", f"Host: {own}"))
    check(hosts, f"GET http://{own}/webhook/{{hook}} (absolute target)", "400", request("GET", f"http://{own}/webhook/{hook}", own))
    check(hosts, "GET /rest/settings with X-Forwarded-Host and Forwarded naming n8n", "200: settings, the headers dropped", request("GET", "/rest/settings", own, "X-Forwarded-Host: n8n:5678", "Forwarded: host=n8n:5678"))

    origins = "From the host: Origin"
    check(origins, f"GET /rest/settings, Origin http://{own} (its own)", "200", request("GET", "/rest/settings", own, f"Origin: http://{own}"))
    for origin in ("http://localhost:5678", "http://127.0.0.1:5678", "http://evil.example", "null", f"https://{own}", f"http://{own}.evil.example", f"http://evil.{own}"):
        check(origins, f"GET /rest/settings, Origin {origin.replace(str(port), '<port>')}", "403", request("GET", "/rest/settings", own, f"Origin: {origin}"))
    check(origins, "GET /rest/settings, two Origins (its own, then evil.example)", "400", request("GET", "/rest/settings", own, f"Origin: http://{own}", "Origin: http://evil.example"))
    upgrade = ("Connection: Upgrade", "Upgrade: websocket", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version: 13")
    check(origins, "the push WebSocket /rest/push, Origin http://localhost:5678", "403", request("GET", "/rest/push?pushRef=probe2", own, "Origin: http://localhost:5678", *upgrade))
    check(origins, f"a WebSocket to /webhook/{{hook}}, its own Origin", "400 or 404", request("GET", f"/webhook/{hook}", own, f"Origin: http://{own}", *upgrade))

    paths = "From the host: paths n8n serves but the editor doesn't need"
    for path in (f"/webhook/{hook}", f"/webhook-test/{hook}", "/webhook-waiting/1", f"/form/{hook}", f"/form-test/{hook}", "/form-waiting/1",
                 "/mcp/x", "/mcp-test/x", "/mcp-server/http", "/api/v1/workflows", "/metrics", "/.well-known/oauth-authorization-server",
                 f"/WEBHOOK/{hook}", f"/Webhook/{hook}", "/a-prefix-nobody-knows"):
        check(paths, f"GET {path.replace(hook, '{hook}')}", "404", request("GET", path, own))

    bypass = "From the host: forms that could read one way here and another way to n8n"
    forms = [
        ("'#'", f"/rest#/../webhook/{hook}", "400"),
        ("'#'", f"/healthz#/webhook/{hook}", "400"),
        ("an encoded first part", f"/%77ebhook/{hook}", "400"),
        ("an encoded first part", f"/%57EBHOOK/{hook}", "400"),
        ("%2e%2e", f"/rest/%2e%2e/webhook/{hook}", "400"),
        ("%2E%2E", f"/rest/%2E%2E/webhook/{hook}", "400"),
        ("%2e and '.'", f"/rest/.%2e/webhook/{hook}", "400"),
        ("%2F", f"/rest%2Fwebhook/{hook}", "400"),
        ("%2f", f"/rest/..%2fwebhook/{hook}", "400"),
        ("%2F after a known part", f"/rest/x%2F..%2F..%2Fwebhook/{hook}", "400"),
        ("a backslash", f"/rest\\..\\webhook\\{hook}", "400"),
        ("a backslash", f"/rest/..\\webhook/{hook}", "400"),
        ("%5c", f"/rest/%5c..%5cwebhook/{hook}", "400"),
        ("'..'", f"/rest/../webhook/{hook}", "400"),
        ("'..'", f"/healthz/../webhook/{hook}", "400"),
        ("'..'", f"/assets/../../webhook/{hook}", "400"),
        ("'.'", f"/./webhook/{hook}", "400"),
        ("'//'", f"//webhook/{hook}", "400"),
        ("'//'", f"/rest//../webhook/{hook}", "400"),
        ("';' after '..'", f"/rest/..;/webhook/{hook}", "not the webhook: n8n's own 404"),
        ("double encoding", f"/rest/%252e%252e/webhook/{hook}", "not the webhook: n8n's own 404"),
        ("overlong UTF-8 dots", f"/rest/%c0%ae%c0%ae/webhook/{hook}", "not the webhook"),
        ("a space", f"/rest/ /../webhook/{hook}", "400"),
        ("a tab", f"/rest/\t/../webhook/{hook}", "400"),
        ("%u", f"/rest/%u002e%u002e/webhook/{hook}", "400"),
    ]
    for what, target, expected in forms:
        shown = target.replace(hook, "{hook}").replace("\t", "<tab>")
        check(bypass, f"{what}: GET {shown}", expected, request("GET", target, own))
    check(bypass, "HTTP/1.0", "400", request("GET", f"/webhook/{hook}", own, version="HTTP/1.0"))
    check(bypass, "a bare line feed between headers", "400", f"GET /healthz HTTP/1.1\r\nHost: {own}\nX: y\r\n\r\n".encode())
    check(bypass, "a folded header", "400", f"GET /healthz HTTP/1.1\r\nHost: {own}\r\nX-A: y\r\n z\r\n\r\n".encode())
    check(bypass, "POST /rest/x with Transfer-Encoding: chunked", "400", request("POST", "/rest/x", own, "Transfer-Encoding: chunked", body=b"1\r\nx\r\n0\r\n\r\n"))
    check(bypass, "POST /rest/x with two Content-Lengths", "400", request("POST", "/rest/x", own, "Content-Length: 1", "Content-Length: 2", body=b"xx"))
    check(bypass, "POST /rest/x with Content-Length and Transfer-Encoding", "400", request("POST", "/rest/x", own, "Content-Length: 1", "Transfer-Encoding: chunked", body=b"x"))
    smuggled = request("POST", "/rest/login", own, "Content-Length: 0") + request("GET", f"/webhook/{hook}", own)
    check(bypass, "a second request after the first, on one connection", "one answer, never the webhook", smuggled)
    inside = request("GET", f"/webhook/{hook}", "n8n:5678")
    check(bypass, "a body that is a request for the webhook", "not the webhook", request("POST", "/rest/x", own, f"Content-Length: {len(inside)}", body=inside))
    check(bypass, "X-Original-URL and X-Rewrite-URL naming the webhook", "not the webhook", request("GET", "/rest/settings", own, f"X-Original-URL: /webhook/{hook}", f"X-Rewrite-URL: /webhook/{hook}"))
    check(bypass, "CONNECT n8n:5678", "400 or 405", request("CONNECT", "n8n:5678", own))
    check(bypass, "TRACE /healthz", "405", request("TRACE", "/healthz", own))

    for attempt in attempts:
        for field in ("attempt", "raw"):
            attempt[field] = attempt[field].replace(str(port), "<port>")
    print(json.dumps({"attempts": attempts}))


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2])
