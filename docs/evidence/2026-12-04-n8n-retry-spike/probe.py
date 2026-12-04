"""Asks a throwaway n8n 2.42.6 what a canceled, waiting-then-stopped and crashed execution look like
through GET /api/v1/executions/{id}?includeData=true, and where POST .../retry picks each up.
    python3 -I probe.py setup|slow|wait|crash
Every record read is saved raw in out/<label>.json and trimmed in out/<label>.trim.json."""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

N8N = "http://127.0.0.1:5791"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
KEY_FILE = os.path.join(HERE, "out", "api-key")
CID = open(os.path.join(HERE, "cid")).read().strip()
OWNER = "owner@spike.example"
PASSWORD = "Aa1" + uuid.uuid4().hex
SCOPES = [
    "workflow:create", "workflow:read", "workflow:update", "workflow:delete", "workflow:list",
    "workflow:activate", "workflow:deactivate", "execution:read", "execution:list",
    "execution:retry", "execution:stop",
]  # fmt: skip
SETTINGS = {"saveExecutionProgress": True, "saveManualExecutions": True, "executionOrder": "v1"}


def http(method: str, url: str, body: Any = None, headers: dict[str, str] | None = None, timeout: float = 60):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            raw, status, got = answer.read(), answer.status, answer.headers
    except urllib.error.HTTPError as error:
        raw, status, got = error.read(), error.code, error.headers
    try:
        parsed = json.loads(raw) if raw else None
    except ValueError:
        parsed = raw.decode(errors="replace")[:300]
    return status, parsed, got


def public(method: str, path: str, body: Any = None, timeout: float = 60):
    key = open(KEY_FILE).read().strip()
    return http(method, f"{N8N}/api/v1{path}", body, {"X-N8N-API-KEY": key}, timeout)


def say(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def wait_for(what: str, check, timeout: float = 120, every: float = 0.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = check()
        if got:
            return got
        time.sleep(every)
    raise TimeoutError(f"waited {timeout:g} s for {what}")


def setup() -> None:
    os.makedirs(OUT, exist_ok=True)
    body = {"email": OWNER, "firstName": "Spike", "lastName": "Owner", "password": PASSWORD}
    status, answer, _ = http("POST", f"{N8N}/rest/owner/setup", body)
    assert status == 200, f"owner setup answered {status}: {answer}"
    status, _, headers = http("POST", f"{N8N}/rest/login", {"emailOrLdapLoginId": OWNER, "password": PASSWORD})
    assert status == 200, f"login answered {status}"
    cookie = headers.get("Set-Cookie", "").split(";")[0]
    status, made, _ = http("POST", f"{N8N}/rest/api-keys", {"label": "retry-spike", "expiresAt": None, "scopes": SCOPES}, {"Cookie": cookie})
    assert status == 200, f"api key answered {status}: {made}"
    with open(KEY_FILE, "w") as f:
        f.write(made["data"]["rawApiKey"])
    say("owner and api key made")


def node(name: str, kind: str, version: float, params: dict[str, Any], x: int, **extra: Any) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "name": name, "type": kind, "typeVersion": version, "position": [x * 220, 0], "parameters": params, **extra}


def set_node(name: str, field: str, x: int) -> dict[str, Any]:
    assignment = {"id": str(uuid.uuid4()), "name": field, "value": "yes", "type": "string"}
    return node(name, "n8n-nodes-base.set", 3.4, {"mode": "manual", "assignments": {"assignments": [assignment]}, "includeOtherFields": True, "options": {}}, x)


def chain(*names: str) -> dict[str, Any]:
    return {a: {"main": [[{"node": b, "type": "main", "index": 0}]]} for a, b in zip(names, names[1:])}


def create_and_publish(name: str, middle: dict[str, Any]) -> tuple[str, str]:
    path = str(uuid.uuid4())
    webhook = node("Webhook", "n8n-nodes-base.webhook", 2, {"httpMethod": "POST", "path": path, "responseMode": "onReceived", "options": {}}, 0, webhookId=path)
    nodes = [webhook, set_node("First", "first", 1), middle, set_node("After", "after", 3)]
    document = {"name": name, "nodes": nodes, "connections": chain("Webhook", "First", middle["name"], "After"), "settings": SETTINGS}
    status, made, _ = public("POST", "/workflows", document)
    assert status == 200, f"create answered {status}: {made}"
    status, answer, _ = public("POST", f"/workflows/{made['id']}/activate")
    assert status == 200, f"activate answered {status}: {answer}"
    say(f"workflow {made['id']} made and published")
    return made["id"], path


def listed(workflow_id: str) -> list[dict[str, Any]]:
    """n8n 2.42.6's public list leaves running executions out unless asked by status."""
    return [e for status in ("", "&status=running", "&status=waiting") for e in public("GET", f"/executions?workflowId={workflow_id}&limit=50{status}")[1]["data"]]


def start(workflow_id: str, path: str) -> str:
    before = {e["id"] for e in listed(workflow_id)}

    def started():
        status, answer, _ = http("POST", f"{N8N}/webhook/{path}", {"hello": "spike"})
        return (status, answer) if status != 404 else None

    status, answer = wait_for("the webhook to listen", started, 30)
    say(f"webhook answered {status}: {answer}")

    def fresh():
        new = [e["id"] for e in listed(workflow_id) if e["id"] not in before]
        return new[0] if new else None

    return str(wait_for("the new execution", fresh, 30))


def read(execution_id: str, label: str) -> dict[str, Any]:
    status, record, _ = public("GET", f"/executions/{execution_id}?includeData=true")
    assert status == 200, f"read {execution_id} answered {status}: {record}"
    with open(os.path.join(OUT, f"{label}.json"), "w") as f:
        json.dump(record, f, indent=1)
    short = trim(record)
    with open(os.path.join(OUT, f"{label}.trim.json"), "w") as f:
        json.dump(short, f, indent=1)
    say(f"{label}: {json.dumps(short)}")
    return record


def trim(record: dict[str, Any]) -> dict[str, Any]:
    data = record.get("data") or {}
    result = data.get("resultData") or {}
    error = result.get("error")
    stack = (data.get("executionData") or {}).get("nodeExecutionStack")
    workflow = record.get("workflowData")
    return {
        "id": record.get("id"),
        "status": record.get("status"),
        "mode": record.get("mode"),
        "finished": record.get("finished"),
        "retryOf": record.get("retryOf"),
        "retrySuccessId": record.get("retrySuccessId"),
        "waitTill": record.get("waitTill"),
        "resultData.lastNodeExecuted": result.get("lastNodeExecuted"),
        "resultData.error": None if error is None else {k: error.get(k) for k in ("name", "message", "description") if k in error} | {"node.name": (error.get("node") or {}).get("name")},
        "executionData.nodeExecutionStack[*].node.name": None if stack is None else [s.get("node", {}).get("name") for s in stack],
        "runData": {
            name: [{"startTime": t.get("startTime"), "executionStatus": t.get("executionStatus"), "error": (t.get("error") or {}).get("message")} for t in tries]
            for name, tries in (result.get("runData") or {}).items()
        },
        "workflowData.nodes": None if workflow is None else [n.get("name") for n in workflow.get("nodes", [])],
        "workflowData.settings.saveExecutionProgress": None if workflow is None else (workflow.get("settings") or {}).get("saveExecutionProgress"),
    }


def status_of(execution_id: str) -> str:
    return public("GET", f"/executions/{execution_id}")[1].get("status")


def retry(execution_id: str, label: str, wait: float = 90) -> str | None:
    """As N8nApi.retry: POST /executions/{id}/retry with loadWorkflow false; n8n answers once the
    retry stops."""
    began = time.time()
    try:
        status, answer, _ = public("POST", f"/executions/{execution_id}/retry", {"loadWorkflow": False}, timeout=wait)
    except TimeoutError:
        status, answer = "timed out", None
    say(f"{label}: retry answered {status} after {time.time() - began:.1f} s: {json.dumps(trim(answer) if isinstance(answer, dict) and 'status' in answer else answer)[:600]}")
    with open(os.path.join(OUT, f"{label}.answer.json"), "w") as f:
        json.dump({"status": status, "answer": answer, "seconds": round(time.time() - began, 1)}, f, indent=1)
    if isinstance(answer, dict) and answer.get("id"):
        return str(answer["id"])
    page = public("GET", "/executions?limit=50")[1]["data"]
    retried = [e for e in page if str(e.get("retryOf")) == str(execution_id)]
    return str(retried[0]["id"]) if retried else None


def compare(original: dict[str, Any], retried: dict[str, Any]) -> dict[str, str]:
    """For each block, kept when the retry's last try has the original's startTime, ran again when
    it has a new one."""
    before = (original.get("data") or {}).get("resultData", {}).get("runData") or {}
    after = (retried.get("data") or {}).get("resultData", {}).get("runData") or {}
    verdict = {}
    for name in sorted(set(before) | set(after), key=lambda n: ["Webhook", "First", "Slow", "Wait", "After"].index(n)):
        b = [t.get("startTime") for t in before.get(name, [])]
        a = [t.get("startTime") for t in after.get(name, [])]
        if not a:
            verdict[name] = f"not in retry (original tries {b})"
        elif a == b:
            verdict[name] = f"kept as it ran (startTime {a})"
        elif a[: len(b)] == b:
            verdict[name] = f"kept {b} and ran again {a[len(b):]}"
        else:
            verdict[name] = f"ran again: original {b}, retry {a}"
    say(f"compare: {json.dumps(verdict)}")
    return verdict


def save(label: str, value: Any) -> None:
    with open(os.path.join(OUT, f"{label}.json"), "w") as f:
        json.dump(value, f, indent=1)


SLOW_JS = "await new Promise((resolve) => setTimeout(resolve, 20000));\nreturn $input.all();"


def slow() -> None:
    workflow_id, path = create_and_publish("retry-spike slow", node("Slow", "n8n-nodes-base.code", 2, {"jsCode": SLOW_JS}, 2))
    execution = start(workflow_id, path)
    say(f"execution {execution}")
    wait_for("First to finish", lambda: "First" in ((public("GET", f"/executions/{execution}?includeData=true")[1].get("data") or {}).get("resultData", {}).get("runData") or {}), 20)
    time.sleep(3)
    read(execution, "q1-slow-running")
    status, answer, _ = public("POST", f"/executions/{execution}/stop")
    say(f"q2 stop answered {status}: {json.dumps(answer)[:400]}")
    save("q2-stop.answer", {"status": status, "answer": answer})
    wait_for("the stop to land", lambda: status_of(execution) not in ("running", "new"), 30)
    original = read(execution, "q2-slow-stopped")
    retried_id = retry(execution, "q3-retry")
    if retried_id is None:
        say("q3: no retried execution found")
        return
    wait_for("the retry to end", lambda: status_of(retried_id) not in ("running", "new"), 90)
    retried = read(retried_id, "q3-retried")
    read(execution, "q3-original-after-retry")
    save("q3-compare", compare(original, retried))


def wait(on: str = "time") -> None:
    resume = {"resume": "timeInterval", "amount": 5, "unit": "minutes"} if on == "time" else {"resume": "webhook", "httpMethod": "POST", "options": {}}
    middle = node("Wait", "n8n-nodes-base.wait", 1.1, resume, 2, webhookId=str(uuid.uuid4()))
    workflow_id, path = create_and_publish(f"retry-spike wait {on}", middle)
    q = "q4" if on == "time" else "q4b"
    execution = start(workflow_id, path)
    say(f"execution {execution}")
    wait_for("the execution to wait", lambda: status_of(execution) == "waiting", 30)
    read(execution, f"{q}-waiting")
    status, answer, _ = public("POST", f"/executions/{execution}/stop")
    say(f"{q} stop answered {status}: {json.dumps(answer)[:400]}")
    save(f"{q}-stop.answer", {"status": status, "answer": answer})
    wait_for("the stop to land", lambda: status_of(execution) != "waiting", 30)
    original = read(execution, f"{q}-stopped")
    retried_id = retry(execution, f"{q}-retry", wait=30)
    if retried_id is None:
        say(f"{q}: no retried execution found")
        return
    wait_for("the retry to settle", lambda: status_of(retried_id) not in ("running", "new"), 30)
    retried = read(retried_id, f"{q}-retried")
    read(execution, f"{q}-original-after-retry")
    save(f"{q}-compare", compare(original, retried))
    if retried.get("status") == "waiting":
        status, _, _ = public("POST", f"/executions/{retried_id}/stop")
        say(f"{q} stopped the waiting retry: {status}")


def ready() -> bool:
    try:
        return http("GET", f"{N8N}/healthz/readiness", timeout=3)[0] == 200
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
        return False


def crash() -> None:
    workflow_id, path = create_and_publish("retry-spike crash", node("Slow", "n8n-nodes-base.code", 2, {"jsCode": SLOW_JS}, 2))
    execution = start(workflow_id, path)
    say(f"execution {execution}")
    wait_for("First to finish", lambda: "First" in ((public("GET", f"/executions/{execution}?includeData=true")[1].get("data") or {}).get("resultData", {}).get("runData") or {}), 20)
    time.sleep(3)
    read(execution, "q5-slow-running")
    killed = subprocess.run(["docker", "exec", CID, "sh", "-c", "ps -o pid,args; pids=$(pgrep -f '^n8n'); echo killing $pids; kill -9 $pids"], capture_output=True, text=True)
    say(f"kill: {killed.stdout.strip()} {killed.stderr.strip()}")
    save("q5-kill", {"stdout": killed.stdout, "stderr": killed.stderr, "at": time.time()})
    wait_for("n8n to go down", lambda: not ready(), 20)
    began = time.time()
    wait_for("n8n to come back", ready, 180, 1)
    say(f"n8n back after {time.time() - began:.1f} s")
    try:
        wait_for("n8n to settle the execution", lambda: status_of(execution) not in ("running", "new"), 90, 2)
    except TimeoutError:
        say(f"q5: still {status_of(execution)} after 90 s")
    original = read(execution, "q5-after-restart")
    retried_id = retry(execution, "q5-retry")
    if retried_id is None:
        say("q5: no retried execution found")
        return
    wait_for("the retry to end", lambda: status_of(retried_id) not in ("running", "new"), 90)
    retried = read(retried_id, "q5-retried")
    read(execution, "q5-original-after-retry")
    save("q5-compare", compare(original, retried))


if __name__ == "__main__":
    {"setup": setup, "slow": slow, "wait": wait, "waithook": lambda: wait("webhook"), "crash": crash}[sys.argv[1]]()
