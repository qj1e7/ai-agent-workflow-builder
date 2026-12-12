"""Logs every request it gets, and answers 200 with an empty JSON object. GET /log answers what it
logged, GET /healthz answers ok, and DELETE /log forgets it. A probe asks /log to see whether a
block reached it."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG: list[dict[str, str]] = []
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def _answer(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _any(self) -> None:
        if self.path == "/healthz":
            return self._answer(200, {"ok": True})
        if self.path == "/log":
            if self.command == "DELETE":
                with LOCK:
                    LOG.clear()
                return self._answer(200, {"cleared": True})
            with LOCK:
                return self._answer(200, {"requests": list(LOG)})
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        with LOCK:
            LOG.append(
                {"method": self.command, "path": self.path, "host": self.headers.get("Host", "")}
            )
        return self._answer(200, {})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _any

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.command} {self.path}", flush=True)


ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
