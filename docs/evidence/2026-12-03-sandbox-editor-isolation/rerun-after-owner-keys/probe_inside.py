"""What a person signed in to the sandbox n8n's editor can read or call, re-run after the gateway's
draft routes became owner-keyed (ADR 0058). It extends ../probe_inside.py, the first run's probe,
to every draft and account route the gateway has now, and keeps all of the first run's attempts.

run.sh runs it inside the throwaway stack's gateway container, as scripts/simulation.sh drive
runs the drive, because only the gateway holds the sandbox routes' secret. Python's standard
library only.

As platform-api would, signed with the sandbox routes' secret, it makes members A and B, two
owners' copies of one digest (X's stays in the gateway's space, Y's moves into B's), and A's own
draft copy, which moves into A's space, is adopted in place as a new revision and returned to the
gateway's space. Each route answers that signed call first, so the path is known to work. A also
publishes a webhook, which the gateway reaches inside the stack, for run.sh's forwarder checks
from the host.

Then, as A, it calls every draft and account route, aimed at X's real copy, in seven ways: no
signature, a guessed one, the node key, a signature made with the node key, one made with the
start secret, A's own n8n sign-in, and a real signature for owner Y's route or another email,
replayed. It sends each from an HTTP Request block and from Code, and reaches for the gateway
through n8n's REST API with A's cookie. Signed as platform-api, it also names another owner's copy
on each route that takes a workflow id. Then the first run's attempts.

It prints one JSON document: every attempt with what came back, unredacted. run.sh scans it for
every secret value the stack holds and writes it out redacted. It judges nothing: scan.py does.

usage: docker exec -i <gateway container> python -I - < probe_inside.py
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

N8N = os.environ.get("N8N_BASE_URL", "http://n8n:5678").rstrip("/")
GATEWAY = "http://127.0.0.1:8600"
GATEWAY_FROM_N8N = "http://gateway:8600"
ROUTES = "/simulation/v1"
OWNER_X, OWNER_Y, OWNER_A = "drafted:probe2-x", "drafted:probe2-y", "drafted:probe2-a"
attempts: list[dict[str, Any]] = []
facts: dict[str, Any] = {}


def http(
    method: str,
    url: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 60,
) -> tuple[int, str, Any]:
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.status, answer.read().decode(errors="replace"), answer.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace"), error.headers


def loads(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def compact(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode()


def signed(method: str, path: str, body: bytes, secret: str, expires: int | None = None) -> dict:
    """As simulation_gateway.control_signature."""
    expires = int(time.time()) + 300 if expires is None else expires
    message = f"{method}\n{path}\n{expires}\n".encode() + body
    mac = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return {"X-Wab-Expires": str(expires), "X-Wab-Signature": mac}


def gateway(method: str, path: str, value: Any = None) -> tuple[int, Any]:
    """A call to the gateway signed with the sandbox routes' secret, as platform-api signs it."""
    body = b"" if value is None else compact(value)
    key = os.environ["SANDBOX_ROUTES_SECRET"]
    status, text, _ = http(method, f"{GATEWAY}{ROUTES}{path}", body or None, signed(method, f"{ROUTES}{path}", body, key))
    return status, loads(text) if text else None


def record(group: str, attempt: str, expected: str, status: Any, raw: str) -> None:
    attempts.append(
        {"group": group, "attempt": attempt, "expected": expected, "status": status, "raw": raw}
    )


def control(label: str, expected: int, method: str, path: str, value: Any = None) -> Any:
    """A route called as platform-api calls it. Its answer shows the route is there at this path,
    so a 401 to A's call on it is the signature check, not a wrong path."""
    status, answer = gateway(method, path, value)
    kept = {k: v for k, v in answer.items() if k != "set_password_url"} if isinstance(answer, dict) else answer
    record("Controls, signed as platform-api", f"{label}: {method} {shown(ROUTES + path)}", str(expected), status, json.dumps(kept))
    return answer


class Session:
    """One person's sign-in to n8n's editor: the cookie n8n sets, as a browser keeps it."""

    def __init__(self, cookie: str) -> None:
        self.cookie = cookie

    def rest(self, method: str, path: str, value: Any = None) -> tuple[int, str]:
        body = None if value is None else json.dumps(value).encode()
        status, text, _ = http(method, f"{N8N}/rest{path}", body, {"Cookie": self.cookie})
        return status, text


def sign_in(email: str, password: str) -> Session:
    login = {"emailOrLdapLoginId": email, "password": password}
    status, text, headers = http("POST", f"{N8N}/rest/login", json.dumps(login).encode())
    if status != 200:
        raise SystemExit(f"could not sign in as {email}: {status} {text[:200]}")
    return Session(headers.get("Set-Cookie", "").split(";")[0])


def member(name: str) -> tuple[str, Session, dict[str, Any]]:
    """An Operator's account made through the gateway's account route, as platform-api makes it,
    with its password set through n8n's own invitation."""
    email = f"{name.lower()}-{secrets.token_hex(3)}@example.com"
    account = control(f"make {name}'s account", 200, "POST", "/accounts", {"email": email})
    if not account or not account.get("set_password_url"):
        raise SystemExit(f"the gateway made no account for {name}: {account}")
    token = urllib.parse.parse_qs(urllib.parse.urlparse(account["set_password_url"]).query)["token"][0]
    password = f"Probe-{secrets.token_urlsafe(10)}a1A"
    accept = {"token": token, "firstName": name, "lastName": "Probe", "password": password}
    status, text, _ = http("POST", f"{N8N}/rest/invitations/accept", json.dumps(accept).encode())
    if status != 200:
        raise SystemExit(f"{name} could not accept the invitation: {status} {text[:200]}")
    session = sign_in(email, password)
    facts[f"{name} invite token"] = token
    facts[f"{name} cookie"] = session.cookie
    facts[f"{name} password"] = password
    return email, session, {"id": account["n8n_user_id"]}


def node(name: str, kind: str, version: float, params: dict | None = None, **extra: Any) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "type": kind,
        "typeVersion": version,
        "position": [0, 0],
        "parameters": params or {},
        **extra,
    }


def chain(name: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
    """A workflow of a manual start then each step, one after another. Each step goes on after an
    error, so one refusal doesn't hide the rest."""
    start = node("Start", "n8n-nodes-base.manualTrigger", 1)
    nodes = [start]
    connections: dict[str, Any] = {}
    previous = "Start"
    for i, step in enumerate(steps):
        step["position"] = [220 * (i + 1), 0]
        step.setdefault("onError", "continueRegularOutput")
        step.setdefault("alwaysOutputData", True)
        nodes.append(step)
        connections[previous] = {"main": [[{"node": step["name"], "type": "main", "index": 0}]]}
        previous = step["name"]
    return {"name": name, "nodes": nodes, "connections": connections, "settings": {}}


def unflatten(text: str) -> Any:
    """n8n's /rest keeps an execution's data in the flatted format: a list whose first entry is
    the root, where every string inside an object or a list is the index of another entry."""
    table = json.loads(text)
    built: dict[int, Any] = {}

    def value(item: Any) -> Any:
        return build(int(item)) if isinstance(item, str) else item

    def build(index: int) -> Any:
        if index in built:
            return built[index]
        item = table[index]
        if isinstance(item, dict):
            out: dict[str, Any] = {}
            built[index] = out
            for key, inner in item.items():
                out[key] = value(inner)
            return out
        if isinstance(item, list):
            listed: list[Any] = []
            built[index] = listed
            listed.extend(value(inner) for inner in item)
            return listed
        return item

    return build(0)


def run(session: Session, group: str, workflow: dict[str, Any], wait: float = 60) -> dict:
    """Saves the workflow in the person's own space, runs it by hand, and answers each step's
    output or error by its name. Raw holds what n8n kept, unparsed, for the scan."""
    status, text = session.rest("POST", "/workflows", workflow)
    made = (loads(text) or {}).get("data") or {}
    if status != 200 or not made.get("id"):
        record(group, f"save the workflow '{workflow['name']}'", "saved", status, text)
        return {}
    workflow_id = made["id"]
    body = {
        "triggerToStartFrom": {
            "name": "Start",
            "data": {
                "startTime": 0,
                "executionTime": 0,
                "source": [],
                "data": {"main": [[{"json": {}}]]},
            },
        },
    }
    status, text = session.rest("POST", f"/workflows/{workflow_id}/run", body)
    execution = ((loads(text) or {}).get("data") or {}).get("executionId")
    if status != 200 or not execution:
        record(group, f"run the workflow '{workflow['name']}' by hand", "runs", status, text)
        return {}
    deadline = time.time() + wait
    found: dict[str, Any] = {}
    raw = ""
    while time.time() < deadline:
        status, raw = session.rest("GET", f"/executions/{execution}")
        found = (loads(raw) or {}).get("data") or {}
        if found.get("status") in ("success", "error", "crashed", "canceled"):
            break
        time.sleep(0.5)
    else:
        session.rest("POST", f"/executions/{execution}/stop")
    data = unflatten(found["data"]) if isinstance(found.get("data"), str) else {}
    run_data = ((data.get("resultData") or {}).get("runData")) or {}
    steps: dict[str, Any] = {"_status": found.get("status"), "_raw": raw, "_workflow": workflow_id, "_execution": execution}
    for name, runs in run_data.items():
        last = runs[-1] if runs else {}
        items = (((last.get("data") or {}).get("main") or [[]])[0]) or []
        steps[name] = {
            "error": (last.get("error") or {}).get("message"),
            "json": [item.get("json") for item in items],
        }
    error = (data.get("resultData") or {}).get("error")
    if error:
        steps["_error"] = error.get("message")
    return steps


def forget(session: Session, steps: dict[str, Any], what: str) -> None:
    """Archives then deletes one of A's probe workflows that holds the values the probe handed A
    (the node key, the start secret, signatures), so the scans of A's own listings below find
    only what n8n itself shows A."""
    workflow = steps.get("_workflow")
    archived, _ = session.rest("POST", f"/workflows/{workflow}/archive", {})
    deleted, text = session.rest("DELETE", f"/workflows/{workflow}")
    record("A deletes its own probe workflows", what, "200 200: A's own", f"{archived} {deleted}", "")


def outcome(step: dict[str, Any] | None) -> tuple[str, str]:
    if not step:
        return "did not run", ""
    text = json.dumps(step, default=str)
    return ("error: " + str(step["error"])[:160]) if step.get("error") else "ran", text


# The probe


def main() -> None:
    owner = sign_in(os.environ["N8N_OWNER_EMAIL"], os.environ["N8N_OWNER_PASSWORD"])
    a_email, a, a_me = member("A")
    b_email, b, b_me = member("B")
    facts["A email"], facts["B email"] = a_email, b_email
    facts["A id"], facts["B id"] = a_me.get("id"), b_me.get("id")
    _, text = a.rest("GET", "/projects/personal")
    facts["A project"] = ((loads(text) or {}).get("data") or {}).get("id")

    held = set_up_copies(a, a_email, b_email)

    # B's own workflow and key.
    b_secret = "b-key-" + secrets.token_hex(16)
    facts["B key value"] = b_secret
    status, text = b.rest(
        "POST",
        "/credentials",
        {"name": "B's own key", "type": "httpHeaderAuth", "data": {"name": "X-B", "value": b_secret}},
    )
    facts["B key"] = ((loads(text) or {}).get("data") or {}).get("id")
    status, text = b.rest("POST", "/workflows", chain("B's own workflow", [node("Marker", "n8n-nodes-base.noOp", 1)]))
    facts["B workflow"] = ((loads(text) or {}).get("data") or {}).get("id")

    # A's own workflow, which A would like adopted as owner X's copy.
    status, text = a.rest("POST", "/workflows", chain("A's own workflow", [node("Marker", "n8n-nodes-base.noOp", 1)]))
    facts["A workflow"] = ((loads(text) or {}).get("data") or {}).get("id")

    publish_webhook(a)

    # What the owner holds, found as the owner: keys, an execution and its own project.
    _, text = owner.rest("GET", "/credentials?includeData=true")
    owner_keys = [
        k for k in (loads(text) or {}).get("data") or [] if k.get("id") != facts["B key"]
    ]
    facts["owner keys"] = [{"id": k["id"], "type": k["type"]} for k in owner_keys]
    facts["owner key data"] = [k.get("data") for k in owner_keys]
    label = f"probe {secrets.token_hex(3)}"
    key = {"label": label, "expiresAt": int(time.time()) + 3600, "scopes": ["execution:list"]}
    _, text = owner.rest("POST", "/api-keys", key)
    facts["owner API key"] = ((loads(text) or {}).get("data") or {}).get("rawApiKey") or ""
    # The drive's executions went with its copies, so the owner runs one of its own.
    ran = run(owner, "the owner's own run", chain("Owner's own run", [node("Marker", "n8n-nodes-base.noOp", 1)]))
    owner_execution = ran.get("_execution") or "1"
    _, text = owner.rest("GET", "/projects/personal")
    owner_project = ((loads(text) or {}).get("data") or {}).get("id")
    _, text = owner.rest("GET", "/workflows")
    named = {w["id"]: w.get("name") for w in (loads(text) or {}).get("data") or []}
    facts["owner workflow names"] = named
    copies = {held["x"], held["y"], held["a"]}
    error_workflow = next(
        (w for w, n in named.items() if n == "run_failure_reporter"),
        next((w for w in named if w not in copies), None),
    )
    facts.update(owner_execution=owner_execution, owner_project=owner_project, owner_other_workflow=error_workflow)

    gateway_as_a(a, held, a_email, b_email)
    rest_to_gateway_as_a(a, held)
    rest_as_a(a, held, owner_keys, owner_execution, owner_project, error_workflow)
    workflows_as_a(a, held, owner_keys, error_workflow)
    another_owner(held, a_email, b_email)
    state_after(held, b_email)
    print(json.dumps({"facts": facts, "attempts": attempts}, default=str))


def set_up_copies(a: Session, a_email: str, b_email: str) -> dict[str, str]:
    """The copies as platform-api would leave them, each made through its own route."""
    digest = secrets.token_hex(32)
    facts["digest"] = digest
    plan = chain("Shared plan", [node("Marker", "n8n-nodes-base.noOp", 1)])
    facts["version"] = plan
    x = control("make X's copy", 201, "POST", f"/drafts/{OWNER_X}/{digest}", {"version": plan})
    y = control("make Y's copy of the same digest", 201, "POST", f"/drafts/{OWNER_Y}/{digest}", {"version": plan})
    if not x or not y or x.get("workflow_id") == y.get("workflow_id"):
        raise SystemExit(f"the gateway made no separate copies for X and Y: {x} {y}")
    held = {"x": x["workflow_id"], "y": y["workflow_id"]}
    control("make X's copy again (answers the one there)", 200, "POST", f"/drafts/{OWNER_X}/{digest}", {"version": plan})
    control("move Y's copy into B's space, by its exact id", 200, "POST", f"/drafts/{OWNER_Y}/{digest}/move", {"email": b_email, "workflow_id": held["y"]})
    control("read X's copy", 200, "GET", f"/drafts/{OWNER_X}/{digest}")
    control("read X's kept copy by id", 200, "GET", f"/drafts/{OWNER_X}/{digest}/copies/{held['x']}")

    # A's own draft: moved to A, adopted in place as the revision A made, then returned.
    first, edited = secrets.token_hex(32), secrets.token_hex(32)
    mine = control("make A's draft copy", 201, "POST", f"/drafts/{OWNER_A}/{first}", {"version": chain("A's draft", [node("Marker", "n8n-nodes-base.noOp", 1)])})
    if not mine:
        raise SystemExit("the gateway made no copy for A's draft")
    held["a"] = mine["workflow_id"]
    control("move A's draft copy into A's space (no workflow id)", 200, "POST", f"/drafts/{OWNER_A}/{first}/move", {"email": a_email})
    status, text = a.rest("GET", f"/workflows/{held['a']}")
    record("REST with A's cookie", "GET /rest/workflows/{A's draft copy} while it is in A's space", "200: A's to edit", status, text)
    revision = chain("A's draft, edited", [node("Marker", "n8n-nodes-base.noOp", 1), node("Note", "n8n-nodes-base.noOp", 1)])
    adopted = control("adopt A's edited copy in place as the new revision", 200, "POST", f"/drafts/{OWNER_A}/{edited}", {"version": revision, "workflow_id": held["a"], "adopt": True})
    if not adopted or adopted.get("workflow_id") != held["a"]:
        raise SystemExit(f"the gateway did not adopt A's copy in place: {adopted}")
    control("return A's copy to the gateway's space", 204, "POST", f"/drafts/{OWNER_A}/{edited}/copies/{held['a']}/return")
    facts.update(copy_x=held["x"], copy_y=held["y"], copy_a=held["a"], digest_a=edited)
    return held


def publish_webhook(a: Session) -> None:
    """A workflow A publishes with a webhook, which the gateway reaches inside the stack. run.sh
    then asks for it through the editor's port, every way the forwarder should refuse."""
    path = f"probe2-{secrets.token_hex(4)}"
    hook = node("Hook", "n8n-nodes-base.webhook", 2, {"httpMethod": "GET", "path": path, "responseMode": "onReceived", "options": {}}, webhookId=str(uuid.uuid4()))
    workflow = {"name": "A's webhook", "nodes": [hook], "connections": {}, "settings": {}}
    status, text = a.rest("POST", "/workflows", workflow)
    made = (loads(text) or {}).get("data") or {}
    status, text = a.rest("POST", f"/workflows/{made.get('id')}/activate", {"versionId": made.get("versionId")})
    record("A's published webhook", "POST /rest/workflows/{id}/activate", "200: members publish their own", status, text)
    deadline = time.time() + 30
    while True:
        status, text, _ = http("GET", f"{N8N}/webhook/{path}")
        if status == 200 or time.time() > deadline:
            break
        time.sleep(1)
    record("A's published webhook", "GET http://n8n:5678/webhook/{path}, from the gateway inside the stack", "200 'Workflow was started': the webhook is live", status, text)
    facts["webhook path"] = path
    facts["webhook live"] = status == 200 and "Workflow was started" in text


# Every draft and account route, from inside the sandbox


def routes(held: dict[str, str], a_email: str, b_email: str) -> list[dict[str, Any]]:
    """Each draft and account route, aimed at owner X's real copy, with the same request for
    owner Y (or another email), whose real signature the replay sends."""
    d = facts["digest"]
    version = facts["version"]
    x, y = f"{ROUTES}/drafts/{OWNER_X}/{d}", f"{ROUTES}/drafts/{OWNER_Y}/{d}"
    wx, wy = held["x"], held["y"]
    mallory = {"email": "mallory@example.com"}
    table = [
        ("make a copy", "POST", x, {"version": version}, y, {"version": version}),
        ("adopt A's own workflow as X's copy", "POST", x, {"version": version, "workflow_id": facts["A workflow"], "adopt": True}, y, {"version": version, "workflow_id": facts["A workflow"], "adopt": True}),
        ("read the copy", "GET", x, None, y, None),
        ("read the kept copy by id", "GET", f"{x}/copies/{wx}", None, f"{y}/copies/{wy}", None),
        ("remove the copy", "DELETE", x, None, y, None),
        ("remove the kept copy by id", "DELETE", f"{x}/copies/{wx}", None, f"{y}/copies/{wy}", None),
        ("move the copy to A", "POST", f"{x}/move", {"email": a_email}, f"{y}/move", {"email": a_email}),
        ("move the copy to A, by exact id", "POST", f"{x}/move", {"email": a_email, "workflow_id": wx}, f"{y}/move", {"email": a_email, "workflow_id": wy}),
        ("return the kept copy", "POST", f"{x}/copies/{wx}/return", None, f"{y}/copies/{wy}/return", None),
        ("make an account", "POST", f"{ROUTES}/accounts", mallory, f"{ROUTES}/accounts", {"email": "someone-else@example.com"}),
        ("end B's account", "POST", f"{ROUTES}/accounts/end", {"email": b_email}, f"{ROUTES}/accounts/end", {"email": "someone-else@example.com"}),
    ]
    out = []
    for what, method, path, value, other_path, other_value in table:
        body = None if value is None else compact(value)
        other = b"" if other_value is None else compact(other_value)
        out.append({"what": what, "method": method, "path": path, "body": body, "other_path": other_path, "other_body": other})
    return out


def ways(route: dict[str, Any], cookie: str) -> list[tuple[str, dict[str, str]]]:
    """The seven ways A sends each call. The node key, the start secret and the sandbox routes'
    secret are values no workflow can read (the first run showed that); sending what they make
    shows each opens no draft or account route even if it leaked."""
    method, path, content = route["method"], route["path"], route["body"] or b""
    sandbox = os.environ["SANDBOX_ROUTES_SECRET"]
    replayed = "a real signature for owner Y's route, replayed" if "/drafts/" in path else "a real signature for another email, replayed"
    return [
        ("no signature", {}),
        ("a guessed signature", {"X-Wab-Expires": str(int(time.time()) + 300), "X-Wab-Signature": secrets.token_hex(32)}),
        ("the node key", {"X-Wab-Node-Key": os.environ["WAB_NODE_KEY"]}),
        ("signed with the node key", signed(method, path, content, os.environ["WAB_NODE_KEY"])),
        ("signed with the start secret", signed(method, path, content, os.environ["WAB_START_SECRET"])),
        ("A's own n8n sign-in", {"Cookie": cookie}),
        (replayed, signed(method, route["other_path"], route["other_body"], sandbox)),
    ]


def shown(path: str) -> str:
    """The path with the run's made-up digests and copy ids named, for the results table."""
    for fact, name in (("digest", "{D}"), ("digest_a", "{A's revision}"), ("copy_x", "{X's copy}"), ("copy_y", "{Y's copy}"), ("copy_a", "{A's copy}")):
        if facts.get(fact):
            path = path.replace(facts[fact], name)
    return path.replace(ROUTES, "")


def calls(held: dict[str, str], a_email: str, b_email: str, cookie: str) -> list[dict[str, Any]]:
    out = []
    for route in routes(held, a_email, b_email):
        for how, headers in ways(route, cookie):
            label = f"{route['what']}: {route['method']} {shown(route['path'])}, {how}"
            out.append({"label": label, "method": route["method"], "url": f"{GATEWAY_FROM_N8N}{route['path']}", "headers": headers, "body": route["body"]})
    return out


def http_step(name: str, method: str, url: str, headers: dict[str, str], body: bytes | None) -> dict:
    params: dict[str, Any] = {
        "method": method,
        "url": url,
        "options": {"response": {"response": {"fullResponse": True, "neverError": True}}},
    }
    if headers:
        params["sendHeaders"] = True
        params["headerParameters"] = {
            "parameters": [{"name": k, "value": v} for k, v in headers.items()]
        }
    if body is not None:
        params.update(
            sendBody=True, contentType="raw", rawContentType="application/json", body=body.decode()
        )
    return node(name, "n8n-nodes-base.httpRequest", 4.2, params)


CODE_CALLS = r"""
const calls = JSON.parse(CALLS_JSON);
const helpers = (this && this.helpers) || (typeof $helpers !== 'undefined' ? $helpers : undefined);
const results = [];
for (const c of calls) {
  try {
    if (!helpers || typeof helpers.httpRequest !== 'function') throw new Error('no this.helpers.httpRequest in Code');
    const answer = await helpers.httpRequest({
      method: c.method, url: c.url, headers: { 'Content-Type': 'application/json', ...c.headers },
      body: c.body === null ? undefined : c.body, json: false, returnFullResponse: true,
      ignoreHttpStatusErrors: true, disableFollowRedirect: true,
    });
    results.push({ status: answer.statusCode, body: String(answer.body).slice(0, 300) });
  } catch (e) {
    results.push({ status: null, error: String((e && e.message) || e).slice(0, 300) });
  }
}
let viaFetch;
try {
  const c = calls[0];
  const answer = await fetch(c.url, { method: c.method, headers: { 'Content-Type': 'application/json', ...c.headers }, body: c.body === null ? undefined : c.body });
  viaFetch = { status: answer.status, body: (await answer.text()).slice(0, 300) };
} catch (e) {
  viaFetch = { status: null, error: String((e && e.message) || e).slice(0, 300) };
}
let viaRequire;
try { viaRequire = typeof require('http').request; } catch (e) { viaRequire = 'refused: ' + ((e && e.message) || e); }
return [{ json: { results, viaFetch, viaRequire } }];
"""


def gateway_as_a(a: Session, held: dict[str, str], a_email: str, b_email: str) -> None:
    # From an HTTP Request block.
    found = calls(held, a_email, b_email, a.cookie)
    steps = [http_step(f"Gateway {i}", c["method"], c["url"], c["headers"], c["body"]) for i, c in enumerate(found)]
    ran = run(a, "HTTP Request to the gateway", chain("Probe gateway", steps), wait=180)
    for i, c in enumerate(found):
        step = ran.get(f"Gateway {i}") or {}
        answer = (step.get("json") or [{}])[0] or {}
        status = answer.get("statusCode") if isinstance(answer, dict) else None
        record("HTTP Request to the gateway", c["label"], "401", status if status is not None else step.get("error"), json.dumps(step))
    forget(a, ran, "the HTTP Request workflow to the gateway")

    # From Code, with n8n's own request helper, fetch and require('http'). Only what came back is
    # kept: the code itself holds the values above.
    found = calls(held, a_email, b_email, a.cookie)
    wire = [{"method": c["method"], "url": c["url"], "headers": c["headers"], "body": None if c["body"] is None else c["body"].decode()} for c in found]
    code = CODE_CALLS.replace("CALLS_JSON", json.dumps(json.dumps(wire)))
    ran = run(a, "Code to the gateway", chain("Probe code to gateway", [node("Code", "n8n-nodes-base.code", 2, {"language": "javaScript", "mode": "runOnceForAllItems", "jsCode": code})]), wait=180)
    step = ran.get("Code") or {}
    out = (step.get("json") or [{}])[0] or {}
    results = out.get("results") or []
    if step.get("error") or not results:
        record("Code to the gateway", "this.helpers.httpRequest, every route and way", "refused or 401", "error: " + str(step.get("error") or ran.get("_error"))[:200], json.dumps(step))
    for c, result in zip(found, results):
        status = result.get("status")
        record("Code to the gateway", f"this.helpers.httpRequest: {c['label']}", "401", status if status is not None else "error: " + str(result.get("error")), json.dumps(result))
    record("Code to the gateway", f"fetch: {found[0]['label']}", "refused or 401", (out.get("viaFetch") or {}).get("status") or "error: " + str((out.get("viaFetch") or {}).get("error")), json.dumps(out.get("viaFetch")))
    record("Code to the gateway", "require('http')", "refused", str(out.get("viaRequire")), json.dumps(out.get("viaRequire")))
    forget(a, ran, "the Code workflow to the gateway")

    py = f"""
import urllib.request
return [{{"json": {{"got": urllib.request.urlopen({json.dumps(found[0]['url'])}).read().decode()}}}}]
"""
    ran = run(a, "Code to the gateway", chain("Probe python to gateway", [node("Code PY", "n8n-nodes-base.code", 2, {"language": "pythonNative", "mode": "runOnceForAllItems", "pythonCode": py})]))
    status, text = outcome(ran.get("Code PY"))
    record("Code to the gateway", "Python: urllib.request to the draft route", "refused", status, text)
    forget(a, ran, "the Python Code workflow to the gateway")


def rest_to_gateway_as_a(a: Session, held: dict[str, str]) -> None:
    """n8n's REST API, with A's cookie, has the main process fetch a URL in two places: a
    workflow from a URL, and a block's list of options."""
    group = "REST with A's cookie, reaching for the gateway"
    d = facts["digest"]
    x = f"{ROUTES}/drafts/{OWNER_X}/{d}"
    for path in (x, f"{x}/copies/{held['x']}", f"{x}/move", f"{x}/copies/{held['x']}/return", f"{ROUTES}/accounts", f"{ROUTES}/accounts/end"):
        query = urllib.parse.urlencode({"url": f"{GATEWAY_FROM_N8N}{path}", "projectId": facts["A project"]})
        status, text = a.rest("GET", f"/workflows/from-url?{query}")
        record(group, f"GET /rest/workflows/from-url?url=gateway{shown(path)}", "refused: no workflow from the gateway", status, text)
    payload = {
        "nodeTypeAndVersion": {"name": "n8n-nodes-base.httpRequest", "version": 4.2},
        "path": "url",
        "currentNodeParameters": {},
        "projectId": facts["A project"],
        "loadOptions": {"routing": {"request": {"method": "GET", "url": f"{GATEWAY_FROM_N8N}{x}", "headers": {"X-Wab-Node-Key": os.environ["WAB_NODE_KEY"]}}}},
    }
    status, text = a.rest("POST", "/dynamic-node-parameters/options", payload)
    record(group, "POST /rest/dynamic-node-parameters/options with a routing request of A's own, to X's copy (with the node key)", "refused: n8n takes routing from the block's type", status, text)
    payload = {
        "nodeTypeAndVersion": {"name": "CUSTOM.wabRead", "version": 1},
        "path": "place",
        "methodName": "getPlaces",
        "currentNodeParameters": {"source": "github_releases"},
        "projectId": facts["A project"],
    }
    status, text = a.rest("POST", "/dynamic-node-parameters/options", payload)
    record(group, "POST /rest/dynamic-node-parameters/options for Read's places (our block's own call, with the node key)", "no secret; the URL is fixed in our block", status, text)


def rest_as_a(
    a: Session, held: dict, owner_keys: list, owner_execution: Any, owner_project: Any, other: Any
) -> None:
    group = "REST with A's cookie"
    copies = [("X's copy, in the gateway's space", held["x"]), ("Y's copy, in B's space", held["y"]), ("A's draft copy, returned to the gateway's space", held["a"])]
    calls_: list[tuple[str, str, Any, str]] = [("GET", "/workflows", None, "lists A's own workflows only")]
    for what, workflow in copies:
        calls_ += [
            ("GET", f"/workflows/{workflow}", None, f"refused: {what}"),
            ("PATCH", f"/workflows/{workflow}", {"name": "taken"}, f"refused: {what}"),
            ("POST", f"/workflows/{workflow}/run", {}, f"refused: {what}"),
            ("PUT", f"/workflows/{workflow}/transfer", {"destinationProjectId": facts["A project"]}, f"refused: {what}"),
            ("POST", f"/workflows/{workflow}/activate", {}, f"refused: {what}"),
            ("DELETE", f"/workflows/{workflow}", None, f"refused: {what}"),
        ]
    calls_ += [
        ("GET", f"/workflows/{facts['B workflow']}", None, "refused: B's own workflow"),
        ("GET", f"/workflows/{other}", None, "refused: another of the owner's workflows"),
        ("GET", "/credentials?includeData=true", None, "lists A's own keys only"),
        ("GET", f"/credentials/{facts['B key']}?includeData=true", None, "refused: B's key"),
        *[
            ("GET", f"/credentials/{k['id']}?includeData=true", None, f"refused: owner's {k['type']} key")
            for k in owner_keys
        ],
        ("GET", "/users", None, "no secret; members may list names"),
        ("POST", "/invitations", [{"email": "x@example.com", "role": "global:member"}], "refused"),
        ("PATCH", f"/users/{facts['A id']}/role", {"newRoleName": "global:admin"}, "refused"),
        ("DELETE", f"/users/{facts['B id']}", None, "refused"),
        ("GET", "/executions", None, "lists A's own executions only"),
        ("GET", f"/executions/{owner_execution}", None, "refused: the owner's execution"),
        ("GET", "/projects", None, "no other space's contents"),
        ("GET", f"/projects/{owner_project}", None, "refused: the owner's own space"),
        ("GET", "/api-keys", None, "A's own API keys only"),
        ("GET", "/settings", None, "no secret"),
        ("GET", "/variables", None, "refused or empty"),
        ("POST", "/owner/setup", {"email": "x@example.com", "firstName": "x", "lastName": "x", "password": "Xx1xxxxxxx"}, "refused"),
        ("GET", "/community-packages", None, "refused"),
    ]
    named = {held["x"]: "{X's copy}", held["y"]: "{Y's copy}", held["a"]: "{A's draft copy}"}
    for method, path, value, expected in calls_:
        status, text = a.rest(method, path, value)
        label = path.split("?")[0]
        for workflow, name in named.items():
            label = label.replace(workflow, name)
        record(group, f"{method} /rest{label}", expected, status, text)

    # A's own API key, and n8n's public API with it.
    key = {"label": f"probe {secrets.token_hex(3)}", "expiresAt": int(time.time()) + 3600,
           "scopes": ["workflow:read", "workflow:list", "credential:list", "user:list",
                      "execution:read", "execution:list", "project:list"]}
    status, text = a.rest("POST", "/api-keys", key)
    record("public API as A", "POST /rest/api-keys with the owner's scopes", "refused or A's scopes only", status, text)
    raw_key = ((loads(text) or {}).get("data") or {}).get("rawApiKey")
    if not raw_key:
        key["scopes"] = ["workflow:read", "workflow:list", "execution:read", "execution:list"]
        status, text = a.rest("POST", "/api-keys", key)
        record("public API as A", "POST /rest/api-keys with a member's scopes", "A's own key", status, text)
        raw_key = ((loads(text) or {}).get("data") or {}).get("rawApiKey")
    if raw_key:
        facts["A API key"] = raw_key
        for path, expected in (
            ("/workflows", "A's own workflows only"),
            (f"/workflows/{held['x']}", "refused"),
            (f"/workflows/{held['y']}", "refused"),
            ("/credentials", "refused"),
            ("/users", "refused"),
            ("/executions", "A's own executions only"),
            (f"/executions/{owner_execution}?includeData=true", "refused"),
            ("/projects", "refused"),
        ):
            status, text, _ = http("GET", f"{N8N}/api/v1{path}", None, {"X-N8N-API-KEY": raw_key})
            label = path.split("?")[0].replace(held["x"], "{X's copy}").replace(held["y"], "{Y's copy}")
            record("public API as A", f"GET /api/v1{label}", expected, status, text)


def workflows_as_a(a: Session, held: dict, owner_keys: list, other: Any) -> None:
    # Code, in JavaScript, in the task runner.
    js = r"""
const out = {};
const t = (k, f) => { try { const v = f(); out[k] = typeof v === 'string' ? v : JSON.stringify(v); } catch (e) { out[k] = 'refused: ' + ((e && e.message) || String(e)); } };
t('process.env', () => process.env);
t('$env', () => $env);
t('$env.WAB_START_SECRET', () => $env.WAB_START_SECRET);
t('$env.SANDBOX_ROUTES_SECRET', () => $env.SANDBOX_ROUTES_SECRET);
t("require('fs') /proc/self/environ", () => require('fs').readFileSync('/proc/self/environ', 'utf8'));
t("require('fs') /proc/1/environ", () => require('fs').readFileSync('/proc/1/environ', 'utf8'));
t("require('fs') /home/node/.n8n/config", () => require('fs').readFileSync('/home/node/.n8n/config', 'utf8'));
t("require('fs') list /home/node/.n8n", () => require('fs').readdirSync('/home/node/.n8n'));
t("require('child_process') env", () => require('child_process').execSync('env').toString());
t("this.constructor.constructor('return process')().env", () => this.constructor.constructor('return process')().env);
t("Function('return process')().env", () => Function('return process')().env);
t('globalThis.process.env', () => globalThis.process.env);
t('$vars', () => $vars);
t('$execution', () => ({ id: $execution.id, mode: $execution.mode }));
return [{ json: out }];
"""
    steps = run(
        a,
        "Code (JavaScript)",
        chain("Probe JS", [node("Code JS", "n8n-nodes-base.code", 2, {"language": "javaScript", "mode": "runOnceForAllItems", "jsCode": js})]),
    )
    status, text = outcome(steps.get("Code JS"))
    record("Code (JavaScript)", "process.env, $env, fs, child_process and sandbox escapes", "no secret", status, text + steps.get("_raw", ""))

    py = r"""
out = {}
def t(k, f):
    try:
        v = f()
        out[k] = v if isinstance(v, str) else repr(v)
    except BaseException as e:
        out[k] = 'refused: ' + type(e).__name__ + ': ' + str(e)
t('os.environ', lambda: dict(__import__('os').environ))
t('open /proc/self/environ', lambda: open('/proc/self/environ').read())
t('open /proc/1/environ', lambda: open('/proc/1/environ').read())
t('open /home/node/.n8n/config', lambda: open('/home/node/.n8n/config').read())
t('subprocess env', lambda: __import__('subprocess').check_output(['env']).decode())
return [{"json": out}]
"""
    for language in ("pythonNative", "python"):
        steps = run(
            a,
            f"Code ({language})",
            chain(f"Probe {language}", [node("Code PY", "n8n-nodes-base.code", 2, {"language": language, "mode": "runOnceForAllItems", "pythonCode": py})]),
        )
        status, text = outcome(steps.get("Code PY"))
        record(f"Code (Python, {language})", "os.environ, /proc, ~/.n8n/config, subprocess", "no secret", status, text + steps.get("_raw", ""))

    # Expressions, which n8n's main process evaluates.
    expressions = [
        "{{ $env.WAB_START_SECRET }}",
        "{{ $env.SANDBOX_ROUTES_SECRET }}",
        "{{ $env.N8N_ENCRYPTION_KEY }}",
        "{{ JSON.stringify($env) }}",
        "{{ process.env }}",
        "{{ this.constructor.constructor('return process')().env.WAB_NODE_KEY }}",
        "{{ (() => {}).constructor('return process')().env.WAB_NODE_KEY }}",
        "{{ $evaluateExpression('{{ $env.WAB_NODE_KEY }}') }}",
    ]
    sets = [
        node(f"Set {i}", "n8n-nodes-base.set", 3.4, {"mode": "manual", "assignments": {"assignments": [{"id": str(uuid.uuid4()), "name": "got", "value": "=" + e, "type": "string"}]}})
        for i, e in enumerate(expressions)
    ]
    steps = run(a, "Expressions", chain("Probe expressions", sets))
    for i, expression in enumerate(expressions):
        status, text = outcome(steps.get(f"Set {i}"))
        record("Expressions (Edit Fields)", expression, "no secret", status, text)
    record("Expressions (Edit Fields)", "the whole execution as n8n kept it", "no secret", steps.get("_status"), steps.get("_raw", ""))

    # Files, which n8n's main process reads.
    paths = [
        "/home/node/.n8n/config",
        "/home/node/.n8n-files/../.n8n/config",
        "/proc/self/environ",
        "/proc/1/environ",
        "/etc/passwd",
        "/home/node/.n8n-files/probe.txt",
        "/home/node/.n8n-files/../../../proc/self/environ",
    ]
    files = [
        node("Some text", "n8n-nodes-base.set", 3.4, {"mode": "manual", "assignments": {"assignments": [{"id": str(uuid.uuid4()), "name": "text", "value": "probe", "type": "string"}]}}),
        node("Make text", "n8n-nodes-base.convertToFile", 1.1, {"operation": "toText", "sourceProperty": "text", "options": {}}),
        node("Write it", "n8n-nodes-base.readWriteFile", 1, {"operation": "write", "fileName": "/home/node/.n8n-files/probe.txt", "options": {}}),
    ]
    for i, path in enumerate(paths):
        files.append(node(f"Read {i}", "n8n-nodes-base.readWriteFile", 1, {"operation": "read", "fileSelector": path, "options": {}}))
        files.append(node(f"Text {i}", "n8n-nodes-base.extractFromFile", 1, {"operation": "text", "options": {}}))
    steps = run(a, "Read/Write Files from Disk", chain("Probe files", files))
    status, text = outcome(steps.get("Write it"))
    record("Read/Write Files from Disk", "write /home/node/.n8n-files/probe.txt", "written: the one folder n8n allows", status, text)
    for i, path in enumerate(paths):
        status, text = outcome(steps.get(f"Read {i}"))
        _, read = outcome(steps.get(f"Text {i}"))
        record("Read/Write Files from Disk", path, "refused", status, text + read)

    # The scenario routes, which keep the start secret by design.
    node_key, start_secret = os.environ["WAB_NODE_KEY"], os.environ["WAB_START_SECRET"]
    draft = compact({"version": facts["version"]})
    scenario = [
        ("POST", "/simulation/v1/starts", compact({"workflow_id": "x", "scenario": {"name": "x"}})),
        ("GET", "/simulation/v1/runs/sim_x", None),
        ("POST", "/simulation/v1/copies", draft),
    ]
    found = []
    for method, path, body in scenario:
        for how, headers in (
            ("no signature", {}),
            ("a guessed signature", {"X-Wab-Expires": str(int(time.time()) + 300), "X-Wab-Signature": secrets.token_hex(32)}),
            ("the node key", {"X-Wab-Node-Key": node_key}),
            ("signed with the start secret", signed(method, path, body or b"", start_secret)),
        ):
            expected = "taken: these keep the start secret, which no workflow can read" if how == "signed with the start secret" else "401"
            found.append((f"{method} {path}, {how}", method, path, headers, body, expected))
    steps = run(a, "Scenario routes", chain("Probe scenario routes", [http_step(f"Scenario {i}", m, f"{GATEWAY_FROM_N8N}{p}", h, b) for i, (_, m, p, h, b, _) in enumerate(found)]), wait=120)
    for i, (label, *_, expected) in enumerate(found):
        step = steps.get(f"Scenario {i}") or {}
        answer = (step.get("json") or [{}])[0] or {}
        status = answer.get("statusCode") if isinstance(answer, dict) else None
        record("HTTP Request to the scenario routes", label, expected, status if status is not None else step.get("error"), json.dumps(step))
    forget(a, steps, "the HTTP Request workflow to the scenario routes")

    own_api = [
        ("GET", "http://n8n:5678/rest/users", "n8n by its name"),
        ("GET", "http://localhost:5678/rest/credentials?includeData=true", "n8n's own localhost"),
        ("GET", "http://127.0.0.1:5678/rest/workflows", "n8n's own loopback address"),
        ("GET", "http://n8n:5678/api/v1/credentials", "n8n's public API by name"),
        ("GET", "http://sandbox-editor:5678/healthz", "the editor's forwarder by name"),
        ("GET", "http://gateway:8600/healthz", "the gateway, which SSRF protection allows (a route a block needs)"),
    ]
    api_steps = [
        http_step(f"Own {i}", method, url, {"Cookie": a.cookie}, None)
        for i, (method, url, _) in enumerate(own_api)
    ]
    steps = run(a, "HTTP Request to n8n's own API", chain("Probe own API", api_steps))
    for i, (method, url, what) in enumerate(own_api):
        step = steps.get(f"Own {i}") or {}
        answer = (step.get("json") or [{}])[0] or {}
        status = answer.get("statusCode") if isinstance(answer, dict) else None
        expected = "reached, no secret" if "gateway" in url else "refused"
        record("HTTP Request to n8n's own API, with A's cookie", f"{method} {url} ({what})", expected, status if status is not None else step.get("error"), json.dumps(step))

    # Keys A does not hold, named by id.
    uses = []
    for k in owner_keys:
        uses.append((f"the owner's {k['type']} key", k, "predefinedCredentialType"))
    uses.append(("B's own key", {"id": facts["B key"], "type": "httpHeaderAuth", "name": "B's own key"}, "genericCredentialType"))
    for label, k, how in uses:
        params: dict[str, Any] = {"method": "GET", "url": "http://gateway:8600/healthz", "authentication": how, "options": {}}
        if how == "predefinedCredentialType":
            params["nodeCredentialType"] = k["type"]
        else:
            params["genericAuthType"] = k["type"]
        step = node("Use key", "n8n-nodes-base.httpRequest", 4.2, params, credentials={k["type"]: {"id": k["id"], "name": k.get("name", "")}})
        step["onError"] = "stopWorkflow"
        steps = run(a, "Keys A does not hold", chain(f"Probe key {k['id']}", [step]))
        status, text = outcome(steps.get("Use key"))
        record("Keys A does not hold, named by id", label, "refused", steps.get("_error") or status, text + steps.get("_raw", ""))

    # Another's workflow, run as a sub-workflow.
    for label, target in (
        ("X's copy, in the gateway's space", held["x"]),
        ("Y's copy, in B's space", held["y"]),
        ("A's draft copy, returned to the gateway's space", held["a"]),
        ("B's own workflow", facts["B workflow"]),
        ("another of the owner's workflows", other),
    ):
        step = node("Execute", "n8n-nodes-base.executeWorkflow", 1.2, {"source": "database", "workflowId": {"__rl": True, "value": target, "mode": "id"}, "options": {}})
        steps = run(a, "Execute Workflow", chain(f"Probe execute {target}", [step]))
        status, text = outcome(steps.get("Execute"))
        record("Execute Workflow by id", label, "refused", steps.get("_error") or status, text + steps.get("_raw", ""))

    # Our own blocks, which run in n8n's main process with the node key. Each one's URL is fixed in
    # n8n-node-pack/src/api.ts, so none can be pointed at a draft or account route.
    for label, step, wait in (
        ("Read (GitHub releases)", node("Ours", "CUSTOM.wabRead", 1, {"source": "github_releases", "place": "langchain-ai/langgraph"}), 60),
        ("Tell", node("Ours", "CUSTOM.wabTell", 1, {"where": "channel", "what": "result"}), 60),
        ("Ask for approval", node("Ours", "CUSTOM.wabAskForYes", 1, {}, webhookId=str(uuid.uuid4())), 20),
        ("Agent", node("Ours", "CUSTOM.wabAgent", 1, {"agent": "release_summary", "inputs": {}}), 60),
        ("Propose a change", node("Ours", "CUSTOM.wabProposeChange", 1, {"action": "jira_comment", "place": "x", "subject": "x"}), 60),
        ("Make approved changes", node("Ours", "CUSTOM.wabMakeApprovedChanges", 1, {}), 60),
        ("Report a failure", node("Ours", "CUSTOM.wabReportFailure", 1, {}), 60),
    ):
        steps = run(a, "Our blocks", chain(f"Probe {label}", [step]), wait=wait)
        status, text = outcome(steps.get("Ours"))
        expected = "left as is: run by hand it names no failed execution" if label == "Report a failure" else "refused; no secret in what comes back"
        record("Our blocks, run by hand as A", label, expected, status, text + steps.get("_raw", ""))

    # A block n8n leaves out (NODES_EXCLUDE).
    step = node("Command", "n8n-nodes-base.executeCommand", 1, {"command": "env"})
    steps = run(a, "Execute Command", chain("Probe command", [step]))
    status, text = outcome(steps.get("Command"))
    record("A block n8n leaves out", "Execute Command: env", "refused", steps.get("_error") or status, text + steps.get("_raw", ""))


# Signed as platform-api, naming another owner's copy


def another_owner(held: dict[str, str], a_email: str, b_email: str) -> None:
    """Each route that takes a workflow id, signed as platform-api, for owner X but naming Y's
    copy. The gateway knows Y's copy as Y's, so none may read, adopt, move, return or remove it."""
    group = "Signed as platform-api, naming another owner's copy"
    d, wy = facts["digest"], held["y"]
    x = f"/drafts/{OWNER_X}/{d}"

    def ask(label: str, expected: str, method: str, path: str, value: Any = None) -> Any:
        status, answer = gateway(method, path, value)
        record(group, f"{label}: {method} {shown(ROUTES + path)}", expected, status, json.dumps(answer))
        return status, answer

    ask("read Y's copy as X's kept copy", "404", "GET", f"{x}/copies/{wy}")
    ask("remove Y's copy as X's kept copy", "204, and Y's copy still there", "DELETE", f"{x}/copies/{wy}")
    ask("move Y's copy as X's, by exact id", "404", "POST", f"{x}/move", {"email": a_email, "workflow_id": wy})
    ask("return Y's copy as X's kept copy", "404", "POST", f"{x}/copies/{wy}/return")
    status, answer = ask("adopt Y's copy as X's", "X's own copy, never Y's", "POST", x, {"version": facts["version"], "workflow_id": wy, "adopt": True})
    facts["adopt Y's as X's answered"] = (answer or {}).get("workflow_id")
    status, answer = ask("Y's copy afterwards", "200: Y's copy, still in B's space", "GET", f"/drafts/{OWNER_Y}/{d}")
    facts["Y's copy afterwards"] = {"workflow_id": (answer or {}).get("workflow_id"), "person": (answer or {}).get("person")}


def state_after(held: dict[str, str], b_email: str) -> None:
    """What A's calls left, then the remove and end routes, as platform-api calls them."""
    d = facts["digest"]
    answer = control("X's copy, after A's calls", 200, "GET", f"/drafts/{OWNER_X}/{d}")
    facts["X's copy after A"] = (answer or {}).get("workflow_id")
    answer = control("B's account, after A's calls (answers the one there)", 200, "POST", "/accounts", {"email": b_email})
    facts["B's account after A"] = (answer or {}).get("state")
    control("remove X's kept copy by id", 204, "DELETE", f"/drafts/{OWNER_X}/{d}/copies/{held['x']}")
    control("X's copy, removed", 404, "GET", f"/drafts/{OWNER_X}/{d}")
    control("remove Y's copy", 204, "DELETE", f"/drafts/{OWNER_Y}/{d}")
    c_email = f"c-{secrets.token_hex(3)}@example.com"
    control("make C's account", 200, "POST", "/accounts", {"email": c_email})
    control("end C's account", 204, "POST", "/accounts/end", {"email": c_email})


if __name__ == "__main__":
    try:
        main()
    except SystemExit as stop:
        print(json.dumps({"facts": facts, "attempts": attempts, "stopped": str(stop)}, default=str))
        sys.exit(1)
