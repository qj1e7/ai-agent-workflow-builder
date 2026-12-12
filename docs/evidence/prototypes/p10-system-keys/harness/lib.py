"""Helpers for spike P10. Made-up values live in p10.env and the owner login in p10-secrets.json, both
git ignored. Every raw line goes through Raw, which refuses a line holding the owner's password or the
API key, and writes each made-up key value as <the key>, noting where n8n said one back."""

import http.cookiejar
import json
import os
import re
import secrets as rnd
import subprocess
import time
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("P10_OUT") or os.path.join(os.path.dirname(HERE), "raw")
N8N = "http://127.0.0.1:15800"
STAND_IN = "http://127.0.0.1:15811"
ENV = os.path.join(HERE, "p10.env")
SECRETS = os.path.join(HERE, "p10-secrets.json")
MADE_UP = re.compile(r"p10(good|bad)-[A-Za-z0-9-]+")


def make_env() -> None:
    if os.path.exists(ENV):
        return
    with open(ENV, "w") as f:
        for key in ("P10_ENCRYPTION_KEY", "P10_DB_PASSWORD", "P10_NODE_KEY", "P10_START_SECRET"):
            f.write(f"{key}=p10-made-up-{rnd.token_hex(8)}\n")
        f.write(f"P10_PG_READER_PASSWORD=p10good-pg-{rnd.token_hex(4)}\n")


def env() -> dict:
    out = {}
    for line in open(ENV):
        k, _, v = line.strip().partition("=")
        if k:
            out[k] = v
    return out


def compose(*args, check=True, extra_env=None):
    e = dict(os.environ, **env(), **(extra_env or {}))
    cmd = ["docker", "compose", "-f", os.path.join(HERE, "compose.yaml"), "--project-name", "p10", *args]
    return subprocess.run(cmd, env=e, check=check, capture_output=True, text=True, cwd=HERE)


def secrets() -> dict:
    return json.load(open(SECRETS)) if os.path.exists(SECRETS) else {}


def _forbidden() -> list[str]:
    s = secrets()
    return [v for v in (s.get("password"), s.get("apikey")) if v] + [v for k, v in env().items() if k != "P10_PG_READER_PASSWORD"]


class SecretInOutput(RuntimeError):
    pass


def said_back(text: str) -> bool:
    return bool(MADE_UP.search(text or ""))


class Raw:
    """Writes OUT/<name>.txt, one numbered line a step, and OUT/<name>.json."""

    def __init__(self, name: str):
        os.makedirs(OUT, exist_ok=True)
        self.name = name
        self.path = os.path.join(OUT, f"{name}.txt")
        self.txt = open(self.path, "w")
        self.data: dict = {}
        self.n = 0

    @staticmethod
    def clean(text: str) -> str:
        for v in _forbidden():
            if v and v in text:
                raise SecretInOutput("a raw line would hold the owner's login or a stack secret; nothing was written")
        return MADE_UP.sub("<the key>", text)

    def __call__(self, label: str, value=None) -> None:
        self.n += 1
        text = label if value is None else f"{label}: {json.dumps(value, default=str, sort_keys=True)}"
        line = self.clean(f"{self.n:03d} {text}")
        print(line)
        self.txt.write(line + "\n")
        self.txt.flush()

    def put(self, key: str, value) -> None:
        self.data[key] = json.loads(self.clean(json.dumps(value, default=str)))

    def save(self) -> None:
        with open(os.path.join(OUT, f"{self.name}.json"), "w") as f:
            f.write(self.clean(json.dumps(self.data, indent=1, sort_keys=True, default=str)) + "\n")
        self.txt.close()


def _send(opener, method, url, body=None, headers=None, timeout=120):
    h = {"content-type": "application/json"}
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with opener.open(req, timeout=timeout) as r:
            t = r.read().decode(errors="replace")
            try:
                return r.status, (json.loads(t) if t else {})
            except ValueError:
                return r.status, t[:2000]
    except urllib.error.HTTPError as e:
        t = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(t)
        except ValueError:
            return e.code, t[:2000]
    except (TimeoutError, urllib.error.URLError, ConnectionError) as e:
        return 599, f"no answer: {type(e).__name__}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Rest:
    """n8n's internal /rest API, signed in as the owner with a cookie, as platform-api is."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def call(self, method, path, body=None, timeout=120):
        return _send(self.op, method, N8N + "/rest" + path, body, timeout=timeout)

    def get_url(self, url):
        return _send(self.op, "GET", url)

    def login(self, email, password):
        s, r = self.call("POST", "/login", {"emailOrLdapLoginId": email, "password": password})
        assert s == 200, (s, "login failed")


RESTARTS: list[str] = []
"""When the harness had to start n8n again, for the lane files to say so."""


def alive() -> bool:
    return _send(urllib.request.build_opener(), "GET", N8N + "/healthz/readiness", timeout=5)[0] == 200


def ensure_n8n(why: str = "") -> None:
    """The Docker VM this ran on was short of memory, and its kernel killed n8n more than once. A lane
    that finds n8n gone starts it again and says so; it never retries silently."""
    if alive():
        return
    state = subprocess.run(["docker", "inspect", "-f", "oom={{.State.OOMKilled}} exit={{.State.ExitCode}}", "p10-n8n-1"],
                           capture_output=True, text=True).stdout.strip()
    compose("up", "-d", "--wait", "n8n", check=False)
    wait_for(alive, 120)
    RESTARTS.append(f"{time.strftime('%H:%M:%S')} n8n was down ({state}) {why}".strip())


def public(method, path, body=None, timeout=120):
    return _send(urllib.request.build_opener(), method, N8N + "/api/v1" + path, body,
                 {"X-N8N-API-KEY": secrets()["apikey"]}, timeout)


def stand_in(method, path):
    return _send(urllib.request.build_opener(), method, STAND_IN + path)[1]


def setup_owner() -> Rest:
    s = secrets()
    owner = Rest()
    if not s:
        s = {"email": "p10-owner@example.com", "password": "P10-" + rnd.token_urlsafe(12) + "a1A"}
        json.dump(s, open(SECRETS, "w"))
        st, _ = owner.call("POST", "/owner/setup", {"email": s["email"], "firstName": "P10", "lastName": "Owner", "password": s["password"]})
        assert st == 200, (st, "owner setup failed")
    owner.login(s["email"], s["password"])
    if "apikey" not in s:
        st, r = owner.call("GET", "/api-keys/scopes")
        st, r = owner.call("POST", "/api-keys", {"label": "p10", "expiresAt": None, "scopes": r["data"]})
        assert st == 200, (st, "api key failed")
        s["apikey"] = r["data"]["rawApiKey"]
        json.dump(s, open(SECRETS, "w"))
    return owner


def home(owner: Rest) -> str:
    st, r = wait_for(lambda: (lambda a: a if a[0] == 200 else None)(owner.call("GET", "/projects/personal")), 60) or (503, None)
    assert st == 200, (st, "no personal project")
    return r["data"]["id"]


def listed(cred_id):
    st, page = public("GET", "/credentials?limit=250")
    for c in (page or {}).get("data", []) if isinstance(page, dict) else []:
        if c["id"] == cred_id:
            return c
    return None


def node(name, type_, params=None, pos=(0, 0), tv=1, **kw):
    n = {"id": str(uuid.uuid4()), "name": name, "type": type_, "typeVersion": tv, "position": list(pos), "parameters": params or {}}
    n.update(kw)
    return n


def link(*pairs, kind="main"):
    c: dict = {}
    for src, dst in pairs:
        c.setdefault(src, {}).setdefault(kind, [[]])[0].append({"node": dst, "type": kind, "index": 0})
    return c


def merge_links(*parts):
    out: dict = {}
    for part in parts:
        for src, kinds in part.items():
            for kind, outs in kinds.items():
                out.setdefault(src, {}).setdefault(kind, [[]])[0].extend(outs[0])
    return out


SETTINGS = {"timezone": "Asia/Singapore", "saveManualExecutions": True, "saveExecutionProgress": False, "executionOrder": "v1"}
TRIGGER = node("Run by hand", "n8n-nodes-base.manualTrigger", {}, (0, 0))


def wait_for(fn, timeout=120, step=0.4):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


def finished(eid, timeout=180):
    def done():
        s, e = public("GET", f"/executions/{eid}?includeData=true")
        return e if s == 200 and e.get("status") not in ("new", "running", "waiting") else None
    return wait_for(done, timeout)


def make_workflow(name, nodes, connections, pins=None):
    body = {"name": name, "nodes": nodes, "connections": connections, "settings": SETTINGS}
    if pins:
        body["pinData"] = pins
    return public("POST", "/workflows", body)


def run_by_hand(owner: Rest, workflow_id, start=None, item=None):
    """Runs the stored workflow by hand. With start, from that trigger with item as its output, as
    platform-api's run_draft starts a test run (orchestration/n8n.py run_draft)."""
    body: dict = {"triggerToStartFrom": {"name": TRIGGER["name"]}}
    if start:
        body = {"triggerToStartFrom": {"name": start, "data": {"startTime": 0, "executionTime": 0, "source": [],
                                                              "data": {"main": [[{"json": item or {}}]]}}}}
    st, r = owner.call("POST", f"/workflows/{workflow_id}/run", body)
    eid = ((r or {}).get("data") or {}).get("executionId") if isinstance(r, dict) else None
    if not eid:
        return None, {"run_failed": st, "why": (r or {}).get("message") if isinstance(r, dict) else str(r)[:300]}
    return finished(eid), None


def node_result(ex, name):
    runs = ((((ex or {}).get("data") or {}).get("resultData") or {}).get("runData") or {}).get(name) or []
    if not runs:
        return {"ran": False}
    first = runs[0]
    if first.get("error"):
        return {"ran": True, "error": first["error"].get("message") or "", "description": first["error"].get("description") or ""}
    items = [it.get("json") for outs in (first.get("data") or {}).values() for items in (outs or []) for it in (items or [])]
    return {"ran": True, "items": len(items), "first": items[0] if items else None}


def ran_nodes(ex):
    return sorted(((((ex or {}).get("data") or {}).get("resultData") or {}).get("runData") or {}).keys())
