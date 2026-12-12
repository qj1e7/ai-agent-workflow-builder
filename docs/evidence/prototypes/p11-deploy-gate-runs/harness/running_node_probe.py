"""Does n8n 2.42.6's public API show the running block mid-flight? Throwaway container only."""
import http.cookiejar
import json
import secrets
import subprocess
import time
import urllib.request

PORT = 5699
BASE = f"http://localhost:{PORT}"
NAME = "running-node-probe"

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with opener.open(req, timeout=60) as r:
            text = r.read().decode()
            return r.status, json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]


def main():
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    cid = subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", NAME, "-p", f"127.0.0.1:{PORT}:5678",
         "-e", "N8N_DIAGNOSTICS_ENABLED=false", "-e", "N8N_PERSONALIZATION_ENABLED=false",
         "-e", "N8N_RUNNERS_ENABLED=false", "-e", "N8N_SECURE_COOKIE=false", "n8nio/n8n:2.42.6"],
        capture_output=True, text=True, check=True).stdout.strip()
    print("started", cid[:12])
    try:
        for _ in range(90):
            try:
                with urllib.request.urlopen(BASE + "/healthz", timeout=3):
                    break
            except Exception:
                time.sleep(2)
        password = "Probe-" + secrets.token_urlsafe(10) + "a1A"
        for _ in range(60):
            st, _ = call("POST", "/rest/owner/setup", {"email": "probe@example.com", "firstName": "P",
                                                      "lastName": "O", "password": password})
            if st == 200:
                break
            time.sleep(2)
        print("owner setup", st)
        scopes = ["workflow:create", "workflow:read", "workflow:update", "workflow:activate",
                  "execution:read", "execution:list"]
        st, key = call("POST", "/rest/api-keys", {"label": "probe", "scopes": scopes, "expiresAt": None})
        assert st == 200, (st, key)
        api = {"X-N8N-API-KEY": key["data"]["rawApiKey"]}
        workflow = {
            "name": "running node probe",
            "nodes": [
                {"id": "a", "name": "Hook", "type": "n8n-nodes-base.webhook", "typeVersion": 2,
                 "position": [0, 0], "webhookId": "probe-hook",
                 "parameters": {"path": "probe", "httpMethod": "GET", "responseMode": "onReceived"}},
                {"id": "b", "name": "Wait", "type": "n8n-nodes-base.wait", "typeVersion": 1.1,
                 "position": [200, 0], "webhookId": "probe-wait",
                 "parameters": {"resume": "timeInterval", "amount": 12, "unit": "seconds"}},
                {"id": "c", "name": "After", "type": "n8n-nodes-base.noOp", "typeVersion": 1,
                 "position": [400, 0], "parameters": {}},
            ],
            "connections": {"Hook": {"main": [[{"node": "Wait", "type": "main", "index": 0}]]},
                            "Wait": {"main": [[{"node": "After", "type": "main", "index": 0}]]}},
            "settings": {"saveExecutionProgress": True, "saveDataSuccessExecution": "all",
                         "executionOrder": "v1"},
        }
        st, made = call("POST", "/api/v1/workflows", workflow, api)
        assert st == 200, (st, made)
        wid = made["id"]
        st, act = call("POST", f"/api/v1/workflows/{wid}/activate", None, api)
        print("activate", st)
        for _ in range(15):
            st, hook = call("GET", "/webhook/probe")
            if st == 200:
                break
            time.sleep(2)
        print("webhook", st, str(hook)[:200])
        seen = []
        deadline = time.time() + 20
        while time.time() < deadline:
            for exid in ("1", "2"):
                st2, one = call("GET", f"/api/v1/executions/{exid}?includeData=true", None, api)
                if st2 != 200 or not isinstance(one, dict):
                    continue
                stack = (((one.get("data") or {}).get("executionData") or {}).get("nodeExecutionStack") or [])
                head = stack[0]["node"]["name"] if stack else None
                seen.append((round(time.time() % 1000, 1), one.get("status"), one.get("finished"), head))
            time.sleep(1.5)
        for row in seen:
            print("t, status, finished, stack head:", row)
        mid = [r for r in seen if r[1] in ("running", "waiting") and r[3] == "Wait"]
        print("RESULT:", "stack head is the running block mid-flight" if mid else "no running stack head seen")
    finally:
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
        print("removed", NAME)


if __name__ == "__main__":
    main()
