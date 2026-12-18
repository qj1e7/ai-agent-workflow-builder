"""GitLab and Jira Data Center as a company would host them, for check.py. One server answers for
every name in /probe/hosts over TLS, each name with its own certificate. /log on port 8080 says what
it was asked, and 5678 passes on to n8n, which sits on a network with no way out."""

import json
import ssl
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, "/google")
from stand_in import pass_on

ISSUE = {"id": "10", "key": "OPS-7", "iid": 7, "title": "Patch n8n", "fields": {"summary": "Patch"}}
ANSWERS = {
    "/api/v4/personal_access_tokens/self": {"id": 1, "name": "workflows", "active": True},
    "/api/v4/projects/ops%2Finfra/issues": ISSUE,
    "/api/v4/projects/ops%2Finfra/issues/7": ISSUE,
    "/rest/api/2/myself": {"name": "wab", "displayName": "Workflows"},
    "/rest/api/2/issue/OPS-7": ISSUE,
}
asked: list[str] = []


class System(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        self.rfile.read(int(self.headers.get("content-length") or 0))
        path = self.path.split("?")[0]
        asked.append(f"{self.command} {self.headers['host']}{path}")
        found = ANSWERS.get(path)
        self._say(404 if found is None else 200, found or {"message": "404 Not Found"})

    def _say(self, status: int, body: object) -> None:
        text = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    do_GET = do_POST = _answer

    def log_message(self, format: str, *args: object) -> None:
        pass


class Log(System):
    def do_GET(self) -> None:
        self._say(200, asked)


def context(host: str) -> ssl.SSLContext:
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    made.load_cert_chain(f"/probe/{host}.pem")
    return made


def main() -> None:
    hosts = Path("/probe/hosts").read_text().split()
    contexts = {host: context(host) for host in hosts}

    def chosen(socket: ssl.SSLSocket, name: str | None, _: ssl.SSLContext) -> None:
        if name in contexts:
            socket.context = contexts[name]

    first = contexts[hosts[0]]
    first.sni_callback = chosen
    web = ThreadingHTTPServer(("0.0.0.0", 443), System)
    web.socket = first.wrap_socket(web.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    threading.Thread(target=pass_on, args=(5678, "n8n", 5678), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Log).serve_forever()


if __name__ == "__main__":
    main()
