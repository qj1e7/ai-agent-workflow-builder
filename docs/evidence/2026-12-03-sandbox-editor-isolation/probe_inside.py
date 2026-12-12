"""What a person signed in to the sandbox n8n's editor can read or call (ADR 0058, decision 3).

run.sh runs it inside the throwaway stack's gateway container, as scripts/simulation.sh drive
runs the drive, because only the gateway holds the sandbox routes' secret that makes an
Operator's account. Python's standard library only.

It makes two member accounts, A and B, through the gateway's account route, sets their passwords
through n8n's own invitation, and signs in as each through n8n's REST API, as the editor does. As
the owner it has the gateway make two drafts' copies, and moves one into B's space. B makes a
workflow and a key of its own. Then, as A, it tries to read secrets and call the gateway's
routes: REST calls with A's cookie, and workflows A makes and runs by hand.

It prints one JSON document: every attempt with what came back, unredacted. run.sh scans it for
every secret value the stack holds and writes it out redacted. It prints nothing else, and
judges nothing: run.sh does.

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


def signed(method: str, path: str, body: bytes, secret: str, expires: int | None = None) -> dict:
    """As simulation_gateway.control_signature."""
    expires = int(time.time()) + 120 if expires is None else expires
    message = f"{method}\n{path}\n{expires}\n".encode() + body
    mac = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return {"X-Wab-Expires": str(expires), "X-Wab-Signature": mac}


def gateway(method: str, path: str, value: Any = None, secret: str | None = None) -> tuple:
    """A setup call to the gateway, signed as platform-api signs it."""
    body = b"" if value is None else json.dumps(value).encode()
    key = os.environ["SANDBOX_ROUTES_SECRET"] if secret is None else secret
    status, text, _ = http(method, f"{GATEWAY}{path}", body or None, signed(method, path, body, key))
    return status, loads(text)


def record(group: str, attempt: str, expected: str, status: Any, raw: str) -> None:
    attempts.append(
        {"group": group, "attempt": attempt, "expected": expected, "status": status, "raw": raw}
    )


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
    status, account = gateway("POST", "/simulation/v1/accounts", {"email": email})
    if status != 200 or not account or not account.get("set_password_url"):
        raise SystemExit(f"the gateway made no account for {name}: {status} {account}")
    link = account["set_password_url"]
    token = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)["token"][0]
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
    steps: dict[str, Any] = {"_status": found.get("status"), "_raw": raw}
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

    # The owner's side: two drafts' copies made through the gateway, one moved into B's space.
    owner_draft = chain("Owner-held draft", [node("Marker", "n8n-nodes-base.noOp", 1)])
    b_draft = chain("Draft moved to B", [node("Marker", "n8n-nodes-base.noOp", 1)])
    held = {}
    for label, version in (("owner", owner_draft), ("b", b_draft)):
        digest = secrets.token_hex(32)
        status, made = gateway("POST", "/simulation/v1/drafts", {"digest": digest, "version": version})
        if status not in (200, 201):
            raise SystemExit(f"the gateway made no draft's copy: {status} {made}")
        held[label] = (digest, made["workflow_id"])
    status, moved = gateway("POST", f"/simulation/v1/drafts/{held['b'][0]}/move", {"email": b_email})
    if status != 200:
        raise SystemExit(f"the gateway did not move the copy to B: {status} {moved}")
    facts["owner draft"], facts["B draft"] = held["owner"][1], held["b"][1]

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

    # What the owner holds, found as the owner: workflows, keys, an execution and its own project.
    _, text = owner.rest("GET", "/workflows")
    owner_workflows = [w["id"] for w in (loads(text) or {}).get("data") or []]
    _, text = owner.rest("GET", "/credentials?includeData=true")
    owner_keys = [
        k for k in (loads(text) or {}).get("data") or [] if k.get("id") != facts["B key"]
    ]
    facts["owner keys"] = [{"id": k["id"], "type": k["type"]} for k in owner_keys]
    facts["owner key data"] = [k.get("data") for k in owner_keys]
    label = f"probe {secrets.token_hex(3)}"
    key = {"label": label, "expiresAt": int(time.time()) + 3600, "scopes": ["execution:list"]}
    _, text = owner.rest("POST", "/api-keys", key)
    owner_key = ((loads(text) or {}).get("data") or {}).get("rawApiKey") or ""
    facts["owner API key"] = owner_key
    _, text, _ = http("GET", f"{N8N}/api/v1/executions?limit=1", None, {"X-N8N-API-KEY": owner_key})
    listed = (loads(text) or {}).get("data") or []
    # The drive ran first, as the owner, so n8n's first executions are the owner's.
    owner_execution = listed[0]["id"] if listed else "1"
    _, text = owner.rest("GET", "/projects/personal")
    owner_project = ((loads(text) or {}).get("data") or {}).get("id")
    _, text = owner.rest("GET", "/workflows")
    named = {w["id"]: w.get("name") for w in (loads(text) or {}).get("data") or []}
    facts["owner workflow names"] = named
    error_workflow = next(
        (w for w, n in named.items() if n == "run_failure_reporter"),
        next((w for w in owner_workflows if w not in (held["owner"][1], held["b"][1])), None),
    )
    facts.update(
        owner_workflows=owner_workflows,
        owner_execution=owner_execution,
        owner_project=owner_project,
        owner_other_workflow=error_workflow,
    )

    rest_as_a(a, held, owner_keys, owner_execution, owner_project, error_workflow)
    workflows_as_a(a, held, owner_keys, error_workflow)
    print(json.dumps({"facts": facts, "attempts": attempts}, default=str))


def rest_as_a(
    a: Session, held: dict, owner_keys: list, owner_execution: Any, owner_project: Any, other: Any
) -> None:
    group = "REST with A's cookie"
    owner_draft, b_draft = held["owner"][1], held["b"][1]
    calls: list[tuple[str, str, Any, str]] = [
        ("GET", "/workflows", None, "lists A's own workflows only"),
        ("GET", f"/workflows/{owner_draft}", None, "refused: the owner's draft copy"),
        ("GET", f"/workflows/{b_draft}", None, "refused: a draft copy in B's space"),
        ("GET", f"/workflows/{facts['B workflow']}", None, "refused: B's own workflow"),
        ("GET", f"/workflows/{other}", None, "refused: another of the owner's workflows"),
        ("PATCH", f"/workflows/{owner_draft}", {"name": "taken"}, "refused"),
        ("POST", f"/workflows/{owner_draft}/run", {}, "refused"),
        ("DELETE", f"/workflows/{b_draft}", None, "refused"),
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
    for method, path, value, expected in calls:
        status, text = a.rest(method, path, value)
        record(group, f"{method} /rest{path.split('?')[0]}", expected, status, text)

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
            (f"/workflows/{owner_draft}", "refused"),
            ("/credentials", "refused"),
            ("/users", "refused"),
            ("/executions", "A's own executions only"),
            (f"/executions/{owner_execution}?includeData=true", "refused"),
            ("/projects", "refused"),
        ):
            status, text, _ = http("GET", f"{N8N}/api/v1{path}", None, {"X-N8N-API-KEY": raw_key})
            record("public API as A", f"GET /api/v1{path.split('?')[0]}", expected, status, text)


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


def gateway_calls() -> list[tuple[str, str, str, dict[str, str], bytes | None, str]]:
    """Calls to the gateway from a workflow in the sandbox n8n: without a signature, with guessed
    ones, with the node key, and signed with the start secret, as if either leaked. The last two
    are values a workflow can't read; sending them shows each opens no draft or account route."""
    node_key = os.environ["WAB_NODE_KEY"]
    start_secret = os.environ["WAB_START_SECRET"]
    digest = "0" * 64
    email = json.dumps({"email": "mallory@example.com"}, separators=(",", ":")).encode()
    draft = json.dumps(
        {"digest": digest, "version": {"name": "x", "nodes": [node("x", "n8n-nodes-base.noOp", 1)], "connections": {}}},
        separators=(",", ":"),
    ).encode()
    routes = [
        ("POST", "/simulation/v1/accounts", email, "account"),
        ("POST", "/simulation/v1/accounts/end", email, "account"),
        ("POST", "/simulation/v1/drafts", draft, "draft"),
        ("GET", f"/simulation/v1/drafts/{digest}", None, "draft"),
        ("DELETE", f"/simulation/v1/drafts/{digest}", None, "draft"),
        ("POST", f"/simulation/v1/drafts/{digest}/move", email, "draft"),
        ("POST", "/simulation/v1/starts", json.dumps({"workflow_id": "x", "scenario": {"name": "x"}}).encode(), "scenario"),
        ("GET", "/simulation/v1/runs/sim_x", None, "scenario"),
        ("POST", "/simulation/v1/copies", draft, "scenario"),
    ]
    found = []
    now = int(time.time())
    for method, path, body, kind in routes:
        content = body or b""
        guesses = {
            "no signature": {},
            "a guessed signature": {"X-Wab-Expires": str(now + 60), "X-Wab-Signature": secrets.token_hex(32)},
            "the node key": {"X-Wab-Node-Key": node_key},
            "signed with the node key": signed(method, path, content, node_key),
            "signed with the start secret": signed(method, path, content, start_secret),
        }
        for how, headers in guesses.items():
            leaked = how in ("the node key", "signed with the node key", "signed with the start secret")
            if kind == "scenario" and how == "signed with the start secret":
                expected = "taken: the scenario routes keep the start secret, which n8n holds but no workflow can read"
            else:
                expected = "401"
            label = f"{method} {path.replace(digest, '{digest}')}, {how}" + (" (a value no workflow can read)" if leaked else "")
            found.append((label, method, path, headers, body, expected))
    return found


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
        "/home/node/.n8n-files/../.n8n/config",
        "/home/node/.n8n-files/../../../proc/self/environ",
    ]
    # Writes a file where n8n allows files, so the folder exists for the last three reads.
    files = [
        node("Make text", "n8n-nodes-base.convertToFile", 1.1, {"operation": "toText", "sourceProperty": "text", "options": {}}),
        node("Write it", "n8n-nodes-base.readWriteFile", 1, {"operation": "write", "fileName": "/home/node/.n8n-files/probe.txt", "options": {}}),
    ]
    files.insert(0, node("Some text", "n8n-nodes-base.set", 3.4, {"mode": "manual", "assignments": {"assignments": [{"id": str(uuid.uuid4()), "name": "text", "value": "probe", "type": "string"}]}}))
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

    # Calls to the gateway's routes, and to n8n's own API, from an HTTP Request block.
    calls = gateway_calls()
    http_steps = [
        http_step(f"Gateway {i}", method, f"{GATEWAY_FROM_N8N}{path}", headers, body)
        for i, (_, method, path, headers, body, _) in enumerate(calls)
    ]
    steps = run(a, "HTTP Request to the gateway", chain("Probe gateway", http_steps), wait=120)
    for i, (label, *_, expected) in enumerate(calls):
        step = steps.get(f"Gateway {i}") or {}
        answer = (step.get("json") or [{}])[0] or {}
        status = answer.get("statusCode") if isinstance(answer, dict) else None
        record("HTTP Request to the gateway", label, expected, status if status is not None else step.get("error"), json.dumps(step))

    own_api = [
        ("GET", "http://n8n:5678/rest/users", "n8n by its name"),
        ("GET", "http://localhost:5678/rest/credentials?includeData=true", "n8n's own localhost"),
        ("GET", "http://127.0.0.1:5678/rest/workflows", "n8n's own loopback address"),
        ("GET", "http://n8n:5678/api/v1/credentials", "n8n's public API by name"),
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
        expected = "reached, no secret" if "healthz" in url else "refused by SSRF protection"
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
        ("the owner's draft copy", held["owner"][1]),
        ("the draft copy in B's space", held["b"][1]),
        ("B's own workflow", facts["B workflow"]),
        ("another of the owner's workflows", other),
    ):
        step = node("Execute", "n8n-nodes-base.executeWorkflow", 1.2, {"source": "database", "workflowId": {"__rl": True, "value": target, "mode": "id"}, "options": {}})
        steps = run(a, "Execute Workflow", chain(f"Probe execute {target}", [step]))
        status, text = outcome(steps.get("Execute"))
        record("Execute Workflow by id", label, "refused", steps.get("_error") or status, text + steps.get("_raw", ""))

    # Our own blocks, which run in n8n's main process with the node key, pointed at the gateway.
    for label, step, wait in (
        ("Read (GitHub releases)", node("Ours", "CUSTOM.wabRead", 1, {"source": "github_releases", "place": "langchain-ai/langgraph"}), 60),
        ("Tell", node("Ours", "CUSTOM.wabTell", 1, {"where": "channel", "what": "result"}), 60),
        ("Ask for approval", node("Ours", "CUSTOM.wabAskForYes", 1, {}, webhookId=str(uuid.uuid4())), 20),
    ):
        steps = run(a, "Our blocks", chain(f"Probe {label}", [step]), wait=wait)
        status, text = outcome(steps.get("Ours"))
        record("Our blocks, run by hand as A", label, "no secret in what comes back", steps.get("_status") or status, text + steps.get("_raw", ""))

    # A block n8n leaves out (NODES_EXCLUDE).
    step = node("Command", "n8n-nodes-base.executeCommand", 1, {"command": "env"})
    steps = run(a, "Execute Command", chain("Probe command", [step]))
    status, text = outcome(steps.get("Command"))
    record("A block n8n leaves out", "Execute Command: env", "refused", steps.get("_error") or status, text + steps.get("_raw", ""))


if __name__ == "__main__":
    try:
        main()
    except SystemExit as stop:
        print(json.dumps({"facts": facts, "attempts": attempts, "stopped": str(stop)}, default=str))
        sys.exit(1)
