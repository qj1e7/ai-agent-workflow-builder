"""Spike P10's stand-in for every outside system, run inside the p10 compose project.

It answers over HTTP on 8080 and over TLS on 443 (a certificate authority it makes at start, written
to /ca/ca.pem for n8n to trust). A request passes the stand-in's auth when its auth material holds
"p10good" and fails with 401 otherwise, so a made-up good key tests ok and a made-up bad key does not.

It also stands in for an OAuth2 sign-in server (/oauth/authorize, /oauth/token), an API that takes
that token (/api/echo), a chat model (/v1/chat/completions), and platform-api's calls from our
blocks (/internal/v1/n8n/*). It records each request with a short digest of its auth material, never
the material itself. /p10/record reads the record, /p10/reset clears it.
"""

import base64
import hashlib
import json
import os
import ssl
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
AUTH_HEADERS = ("authorization", "private-token", "dd-api-key", "dd-application-key", "x-api-key")
CONTROL = "/p10/"


def fresh():
    return {"hits": [], "codes": 0, "token": None, "refresh": None, "issued": 0, "refreshed": 0,
            "stale": [], "identity": "p10-signin@example.com", "record_answer": "go", "model_calls": 0}


STATE = fresh()


def b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")


def id_token(name):
    return f"{b64({'alg': 'none'})}.{b64({'preferred_username': name, 'sub': 'p10'})}.x"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, status, body, ctype="application/json", headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("content-length") or 0)
        return self.rfile.read(n) if n else b""

    def _material(self, url):
        parts = [self.headers.get(h, "") for h in AUTH_HEADERS] + [url.path, url.query]
        auth = self.headers.get("authorization", "")
        if auth.lower().startswith("basic "):
            parts.append(base64.b64decode(auth[6:].strip() + "==").decode(errors="replace"))
        return "|".join(p for p in parts if p)

    def _hit(self, url, body, good):
        host = (self.headers.get("host") or "").split(":")[0]
        material = self._material(url)
        with LOCK:
            STATE["hits"].append({
                "n": len(STATE["hits"]) + 1, "at": round(time.time(), 3), "host": host,
                "method": self.command, "path": url.path, "good": good,
                "auth": hashlib.sha256(material.encode()).hexdigest()[:8] if material else None,
                "body_bytes": len(body), "tls": isinstance(self.connection, ssl.SSLSocket)})

    def _route(self):
        url = urllib.parse.urlsplit(self.path)
        body = self._body()
        if url.path.startswith(CONTROL):
            return self._control(url, body)
        host = (self.headers.get("host") or "").split(":")[0]
        if url.path.startswith("/oauth/"):
            self._hit(url, b"", None)
            return self._oauth(url, body)
        if url.path.endswith("/chat/completions"):
            self._hit(url, body, None)
            return self._model(json.loads(body or b"{}"))
        if url.path.startswith("/internal/v1/n8n/"):
            self._hit(url, body, None)
            return self._platform(url)
        if url.path == "/api/echo":
            bearer = (self.headers.get("authorization") or "").removeprefix("Bearer ").strip()
            with LOCK:
                ok = bool(bearer) and bearer == STATE["token"] and bearer not in STATE["stale"]
            self._hit(url, body, ok)
            return self._send(200, {"echo": "ok"}) if ok else self._send(401, {"error": "token expired"})
        if url.path == "/redirect":
            self._hit(url, body, None)
            to = urllib.parse.parse_qs(url.query).get("to", [""])[0]
            return self._send(302, {}, headers={"location": to})
        if url.path.startswith(("/write/", "/open/")):
            self._hit(url, body, "p10good" in self._material(url))
            return self._send(200, {"p10": "written" if url.path.startswith("/write/") else "open", "path": url.path})
        good = "p10good" in self._material(url)
        self._hit(url, body, good)
        if host == "slack.com":
            return self._send(200, {"ok": True, "profile": {}} if good else {"ok": False, "error": "invalid_auth"})
        if not good:
            return self._send(401, {"message": "p10 stand-in: the key is wrong", "errors": ["unauthorized"]})
        if url.path.endswith("/issuetype"):
            return self._send(200, [{"id": "10001", "name": "Task", "subtask": False}])
        if self.command == "PUT" and "/rest/api/2/issue/" in url.path:
            return self._send(204, b"")
        if host == "api.linear.app":
            return self._send(200, {"data": {"viewer": {"id": "p10", "name": "p10"}}})
        return self._send(200, {"p10": "ok", "host": host, "path": url.path})

    def _control(self, url, body):
        q = urllib.parse.parse_qs(url.query)
        with LOCK:
            if url.path == "/p10/health":
                return self._send(200 if os.path.exists("/ca/ca.pem") else 503, {})
            if url.path == "/p10/record":
                return self._send(200, {k: v for k, v in STATE.items() if k not in ("token", "refresh", "stale")})
            if url.path == "/p10/reset":
                keep = STATE["identity"]
                STATE.clear()
                STATE.update(fresh(), identity=keep)
                return self._send(200, {"reset": True})
            if url.path == "/p10/rotate":
                if STATE["token"]:
                    STATE["stale"].append(STATE["token"])
                return self._send(200, {"rotated": True})
            if url.path == "/p10/identity":
                STATE["identity"] = q.get("name", ["p10-signin@example.com"])[0]
                return self._send(200, {"identity": STATE["identity"]})
            if url.path == "/p10/record-answer":
                STATE["record_answer"] = q.get("mode", ["go"])[0]
                return self._send(200, {"record_answer": STATE["record_answer"]})
        return self._send(404, {})

    def _oauth(self, url, body):
        if url.path == "/oauth/authorize":
            q = urllib.parse.parse_qs(url.query)
            with LOCK:
                STATE["codes"] += 1
                code = f"p10code{STATE['codes']}"
            back = q["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": code, "state": q.get("state", [""])[0]})
            return self._send(302, {}, headers={"location": back})
        if url.path == "/oauth/token":
            form = urllib.parse.parse_qs(body.decode())
            grant = form.get("grant_type", [""])[0]
            with LOCK:
                STATE["issued"] += 1
                if grant == "refresh_token":
                    if form.get("refresh_token", [""])[0] != STATE["refresh"]:
                        return self._send(400, {"error": "invalid_grant"})
                    STATE["refreshed"] += 1
                token = f"p10good-at-{STATE['issued']}"
                STATE["token"] = token
                STATE["refresh"] = STATE["refresh"] or "p10good-rt"
                out = {"access_token": token, "refresh_token": STATE["refresh"], "token_type": "Bearer",
                       "expires_in": 3600, "id_token": id_token(STATE["identity"])}
            return self._send(200, out)
        return self._send(404, {})

    def _platform(self, url):
        if url.path.endswith("/calls/record"):
            with LOCK:
                mode = STATE["record_answer"]
            if mode == "go":
                return self._send(200, {"goes_on": True})
            if mode == "stop":
                return self._send(200, {"goes_on": False})
            if mode == "403":
                return self._send(403, {"detail": "This version failed the check."})
            if mode == "409":
                return self._send(409, {"detail": "The run has stopped, or another execution carries it"})
        return self._send(200, {"items": [], "replayed": False, "cut_off": False})

    def _model(self, req):
        """Calls every tool it is offered once, then answers 'done'."""
        with LOCK:
            STATE["model_calls"] += 1
        answered = any(m.get("role") == "tool" for m in req.get("messages") or [])
        tools = [t["function"]["name"] for t in req.get("tools") or [] if t.get("type") == "function"]
        if answered or not tools:
            message, finish = {"role": "assistant", "content": "done"}, "stop"
        else:
            calls = [{"id": f"call_p10_{i}", "type": "function",
                      "function": {"name": n, "arguments": json.dumps({"input": "write it"})}} for i, n in enumerate(tools)]
            message, finish = {"role": "assistant", "content": None, "tool_calls": calls}, "tool_calls"
        base = {"id": "p10", "created": int(time.time()), "model": req.get("model") or "p10-fake"}
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        if not req.get("stream"):
            return self._send(200, {**base, "object": "chat.completion", "usage": usage,
                                    "choices": [{"index": 0, "message": message, "finish_reason": finish}]})
        delta = dict(message)
        if "tool_calls" in delta:
            delta["tool_calls"] = [dict(c, index=i) for i, c in enumerate(delta["tool_calls"])]
        chunks = [{**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                  {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": finish}], "usage": usage}]
        data = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return self._send(200, data.encode(), "text/event-stream")

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _route

    def log_message(self, *args):
        pass


def certificates(names):
    os.makedirs("/certs", exist_ok=True)
    run = lambda *a: subprocess.run(a, check=True, capture_output=True)
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=p10 stand-in CA",
        "-keyout", "/certs/ca.key", "-out", "/certs/ca.pem")
    with open("/certs/ext.cnf", "w") as f:
        f.write("subjectAltName=" + ",".join(f"DNS:{n}" for n in names) + "\n")
    run("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=p10 stand-in", "-keyout", "/certs/leaf.key",
        "-out", "/certs/leaf.csr")
    run("openssl", "x509", "-req", "-in", "/certs/leaf.csr", "-CA", "/certs/ca.pem", "-CAkey", "/certs/ca.key",
        "-CAcreateserial", "-days", "2", "-extfile", "/certs/ext.cnf", "-out", "/certs/leaf.pem")
    with open("/certs/ca.pem") as src, open("/ca/ca.pem.part", "w") as dst:
        dst.write(src.read())
    os.replace("/ca/ca.pem.part", "/ca/ca.pem")


def main():
    if not (os.path.exists("/ca/ca.pem") and os.path.exists("/certs/leaf.pem")):
        certificates(os.environ["P10_TLS_NAMES"].split(","))
    plain = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    tls = ThreadingHTTPServer(("0.0.0.0", 443), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain("/certs/leaf.pem", "/certs/leaf.key")
    tls.socket = ctx.wrap_socket(tls.socket, server_side=True)
    threading.Thread(target=tls.serve_forever, daemon=True).start()
    plain.serve_forever()


if __name__ == "__main__":
    main()
