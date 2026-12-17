"""Stands in for Google in check.py, inside a network with no way out.

It answers over TLS on 443 under Google's own names, and for one host that isn't Google's. It
gives a token only for a sign-in signed with the service account's key, and logs each request's
host, path and which token it carried. It never logs a token or a key. It also passes n8n's port
on to the machine check.py runs on, since n8n itself sits on the closed network alone."""

import base64
import contextlib
import json
import socket
import ssl
import subprocess
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SEEN: list[dict[str, object]] = []
TOKENS: dict[str, str] = {}
LOCK = threading.Lock()
SHEET = {
    "sheetId": 0,
    "title": "Accounts",
    "gridProperties": {"rowCount": 100, "columnCount": 5},
}


def unpadded(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def signed_by_the_account(assertion: str) -> dict[str, object] | None:
    """What the sign-in claims, or None when the service account's key didn't sign it."""
    head, claims, signature = assertion.split(".")
    with tempfile.NamedTemporaryFile() as held:
        held.write(unpadded(signature))
        held.flush()
        told = subprocess.run(
            [
                "openssl",
                "dgst",
                "-sha256",
                "-verify",
                "/probe/account.pub",
                "-signature",
            ]
            + [held.name],
            input=f"{head}.{claims}".encode(),
            capture_output=True,
        )
    return json.loads(unpadded(claims)) if told.returncode == 0 else None


class Google(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def answer(self) -> None:
        url = urllib.parse.urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
        host = (self.headers.get("host") or "").split(":")[0]
        carried = (self.headers.get("authorization") or "").removeprefix("Bearer ")
        line: dict[str, object] = {
            "host": host,
            "method": self.command,
            "path": url.path,
        }
        line["carried"] = TOKENS.get(carried, "something else") if carried else "no sign-in"
        if host == "oauth2.googleapis.com":
            form = urllib.parse.parse_qs(body)
            claims = signed_by_the_account(form["assertion"][0])
            if claims is None:
                line["refused"] = "the account's key did not sign it"
                status, said = 400, {"error": "invalid_grant"}
            else:
                with LOCK:
                    name = f"token {len(TOKENS) + 1}"
                    token = f"made-up-{len(TOKENS) + 1}"
                    TOKENS[token] = name
                line |= {
                    "gave": name,
                    "signs in as": claims["iss"],
                    "acts as": claims["sub"],
                }
                line["scopes"] = str(claims["scope"]).split()
                status, said = 200, {"access_token": token, "expires_in": 3600}
        elif host == "elsewhere.example.com":
            status, said = 200, {"took": "it"}
        elif not carried:
            status, said = 401, {"error": {"code": 401, "status": "UNAUTHENTICATED"}}
        else:
            status, said = 200, answer_of(host, url.path)
        with LOCK:
            SEEN.append(line)
        self.send(status, said)

    def send(self, status: int, said: object) -> None:
        data = json.dumps(said).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = answer

    def log_message(self, *args: object) -> None:
        pass


def answer_of(host: str, path: str) -> dict[str, object]:
    if host == "www.googleapis.com" and "/drive/" in path:
        return {"files": [{"id": "file-1", "name": "Not a sheet"}]}
    if host != "sheets.googleapis.com":
        return {}
    if "/values/" in path:
        return {
            "range": "Accounts!A1:B2",
            "values": [["Name", "Owner"], ["svc-bot", "Team A"]],
        }
    return {"sheets": [{"properties": SHEET}], "replies": [{}]}


class Log(Google):
    def answer(self) -> None:
        with LOCK:
            self.send(200, SEEN)

    do_GET = answer


def pass_on(port: int, host: str, there: int) -> None:
    def carry(a: socket.socket, b: socket.socket) -> None:
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        finally:
            for end in (a, b):
                with contextlib.suppress(OSError):
                    end.shutdown(socket.SHUT_RDWR)

    door = socket.create_server(("0.0.0.0", port))
    while True:
        near, _ = door.accept()
        try:
            far = socket.create_connection((host, there), timeout=5)
        except OSError:
            near.close()
            continue
        far.settimeout(None)
        threading.Thread(target=carry, args=(near, far), daemon=True).start()
        threading.Thread(target=carry, args=(far, near), daemon=True).start()


def main() -> None:
    web = ThreadingHTTPServer(("0.0.0.0", 443), Google)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("/probe/google.pem", "/probe/google.key")
    web.socket = context.wrap_socket(web.socket, server_side=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    threading.Thread(target=pass_on, args=(5678, "n8n", 5678), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Log).serve_forever()


if __name__ == "__main__":
    main()
