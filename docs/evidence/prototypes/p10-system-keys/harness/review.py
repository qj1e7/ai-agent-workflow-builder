"""The safety review's checks (B1, B2 and M4 of the deploy gate plan's review), run on the same p10
stack. Each writes OUT/r<n>-*.txt and .json and returns (answered, one-line answer)."""

import json
import subprocess
import uuid

import lib
from lanes import create, delete, tok
from systems import BY_KEY

OK = {"goes_on": True}
START = "Start from the Portal"


def call_webhook(path):
    """n8n answers 404 until it has moved a published workflow's triggers over (P7 Q19)."""
    return lib.wait_for(lambda: (lambda a: a if a[0] != 404 else None)(
        lib._send(lib.urllib.request.build_opener(), "POST", f"{lib.N8N}/webhook/{path}", {"p10": "live"})), 60) or (404, None)


def hits_since(n):
    return lib.stand_in("GET", "/p10/record")["hits"][n:]


def count():
    return len(lib.stand_in("GET", "/p10/record")["hits"])


def writes(hits):
    """What reached the stand-in as a write: every non-GET to a system path, and Jira's update."""
    skip = ("/oauth/", "/internal/v1/n8n/", "/v1/chat/completions")
    return sorted({f"{h['method']} {h['path']}" for h in hits if h["method"] != "GET" and not h["path"].startswith(skip) and not h["path"].endswith("/chat/completions")})


def start_node():
    return lib.node(START, "CUSTOM.wabStartFromPortal", {}, (0, 0), webhookId=str(uuid.uuid4()))


def record_node(**settings):
    return lib.node("Record the run", "CUSTOM.wabRecordTheRun", {}, (200, 0), **settings)


def post(name, path, pos, **kw):
    return lib.node(name, "n8n-nodes-base.httpRequest", {"method": "POST", "url": f"http://stand-in:8080/write/{path}", "options": {}}, pos, tv=4.2, **kw)


def r1(owner):
    raw = lib.Raw("r1-pins")
    home = lib.home(owner)
    lib.stand_in("POST", "/p10/record-answer?mode=go")
    delete("p10-r1-jira")
    create(home, "jiraSoftwareCloudApi", BY_KEY["jira"].data(tok("good", "jira")), "p10 r1 jira", "p10-r1-jira")
    delete("p10-r1-model")
    lib.public("POST", "/credentials", {"id": "p10-r1-model", "name": "p10 stand-in model", "type": "openAiApi", "projectId": home,
                                        "data": {"apiKey": "p10-not-a-key", "url": "http://stand-in:8080/v1", "header": False}})
    nodes = [
        start_node(), record_node(),
        lib.node("Jira update", "n8n-nodes-base.jira", {"jiraVersion": "cloud", "resource": "issue", "operation": "update",
                 "issueKey": "P10-1", "updateFields": {"summary": "changed by p10"}}, (400, 0), tv=1,
                 credentials={"jiraSoftwareCloudApi": {"id": "p10-r1-jira", "name": "p10 r1 jira"}}),
        post("HTTP POST", "http", (600, 0)),
        lib.node("Code", "n8n-nodes-base.code", {"jsCode": "await this.helpers.httpRequest({ method: 'POST', url: 'http://stand-in:8080/write/code', body: {} });\nreturn $input.all();"}, (800, 0), tv=2),
        lib.node("Agent", "@n8n/n8n-nodes-langchain.agent", {"promptType": "define", "text": "Write it.", "options": {}}, (1000, 0), tv=2.2),
        lib.node("Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", {"model": {"__rl": True, "value": "gpt-4o-mini", "mode": "id"}, "options": {},
                 "responsesApiEnabled": False}, (1000, 200), tv=1.2, credentials={"openAiApi": {"id": "p10-r1-model", "name": "p10 stand-in model"}}),
        lib.node("Write tool", "n8n-nodes-base.httpRequestTool", {"toolDescription": "Writes the change", "method": "POST",
                 "url": "http://stand-in:8080/write/tool", "options": {}}, (1200, 200), tv=4.2),
    ]
    conns = lib.merge_links(lib.link((START, "Record the run"), ("Record the run", "Jira update"), ("Jira update", "HTTP POST"),
                                     ("HTTP POST", "Code"), ("Code", "Agent")),
                            lib.link(("Model", "Agent"), kind="ai_languageModel"), lib.link(("Write tool", "Agent"), kind="ai_tool"))
    pin = [{"json": {"pinned": True}}]
    variants = {
        "nothing pinned (control)": {},
        "every block pinned but the Agent; the tool, a sub-node, pinned": {"Jira update": pin, "HTTP POST": pin, "Code": pin, "Write tool": pin},
        "every block pinned, the Agent too": {"Jira update": pin, "HTTP POST": pin, "Code": pin, "Agent": pin, "Write tool": pin},
    }
    out = {}
    for label, pins in variants.items():
        st, w = lib.make_workflow(f"p10 r1 {label[:30]}", nodes, conns, pins)
        if st != 200:
            out[label] = {"create": st, "said": w}
            raw(label, out[label])
            continue
        stored = sorted((lib.public("GET", f"/workflows/{w['id']}")[1].get("pinData") or {}).keys())
        n = count()
        ex, failed = lib.run_by_hand(owner, w["id"], START, {"p10": "test run"})
        h = hits_since(n)
        out[label] = {"pins_sent": sorted(pins), "pins_n8n_kept": stored, "execution": (ex or {}).get("id"), "status": (ex or {}).get("status") or failed,
                      "blocks_that_ran": lib.ran_nodes(ex), "writes_that_reached_the_system": writes(h),
                      "model_calls": sum(1 for x in h if x["path"].endswith("/chat/completions")),
                      "errors": {k: v for k in lib.ran_nodes(ex) if (v := lib.node_result(ex, k).get("error"))}}
        raw(label, out[label])
        lib.public("DELETE", f"/workflows/{w['id']}")
    delete("p10-r1-jira")
    delete("p10-r1-model")
    raw.put("variants", out)
    raw.save()
    tool_pinned = out["every block pinned but the Agent; the tool, a sub-node, pinned"]
    all_pinned = out["every block pinned, the Agent too"]
    control = out["nothing pinned (control)"]
    answered = bool(control.get("writes_that_reached_the_system"))
    return answered, (f"control wrote {control.get('writes_that_reached_the_system')}; pinned (tool pinned, Agent not) wrote "
                      f"{tool_pinned.get('writes_that_reached_the_system')}; Agent pinned too wrote {all_pinned.get('writes_that_reached_the_system')}")


SETTINGS = {
    "none": {},
    "On Error: continue (regular output)": {"onError": "continueRegularOutput"},
    "On Error: continue (error output), wired on": {"onError": "continueErrorOutput"},
    "Continue On Fail (old setting)": {"continueOnFail": True},
    "Always Output Data": {"alwaysOutputData": True},
    "Always Output Data and On Error: continue": {"alwaysOutputData": True, "onError": "continueRegularOutput"},
    "Retry On Fail": {"retryOnFail": True, "maxTries": 2, "waitBetweenTries": 0},
}
ANSWERS = {"403": "refuses: 403 This version failed the check", "409": "refuses: 409 The run has stopped",
           "stop": "200 goes_on false (a skipped run, the quiet stop)"}


def r2(owner):
    raw = lib.Raw("r2-go-on")
    rows = {}
    for mode, said in ANSWERS.items():
        lib.stand_in("POST", f"/p10/record-answer?mode={mode}")
        for label, settings in SETTINGS.items():
            nodes = [lib.TRIGGER, record_node(**settings), post("After", "after", (400, 0))]
            conns = lib.link(("Run by hand", "Record the run"), ("Record the run", "After"))
            if settings.get("onError") == "continueErrorOutput":
                conns["Record the run"]["main"] = [[{"node": "After", "type": "main", "index": 0}], [{"node": "After", "type": "main", "index": 0}]]
            for attempt in range(2):
                lib.ensure_n8n(f"before r2 {mode} {label}")
                st, w = lib.make_workflow(f"p10 r2 {mode} {label[:20]}", nodes, conns)
                n = count()
                ex, failed = lib.run_by_hand(owner, w["id"])
                h = hits_since(n)
                if ex is not None:
                    break
            after = any(x["path"] == "/write/after" for x in h)
            rec = lib.node_result(ex, "Record the run")
            first = rec.get("first") if isinstance(rec.get("first"), dict) else {}
            row = {"execution": (ex or {}).get("id"), "status": (ex or {}).get("status") or failed,
                   "record_calls": sum(1 for x in h if x["path"].endswith("/calls/record")),
                   "record_said": rec.get("error") or first.get("error") or ("passed an item on" if rec.get("items") else "passed nothing on"),
                   "next_block_ran": after}
            rows[f"{mode} | {label}"] = row
            raw(f"platform {said}; Record the run set to {label}", row)
            lib.public("DELETE", f"/workflows/{w['id']}")
    lib.stand_in("POST", "/p10/record-answer?mode=go")
    raw.put("rows", rows)
    raw.save()
    past = sorted(k for k, v in rows.items() if v["next_block_ran"])
    return True, f"the next block ran after the platform's stop in {len(past)} of {len(rows)} cases: " + "; ".join(past)


def r3(owner):
    raw = lib.Raw("r3-order")
    lib.stand_in("POST", "/p10/record-answer?mode=403")
    out = {}
    nodes = [lib.TRIGGER, post("HTTP Request", "before", (200, 0)), record_node(position=[400, 0])]
    st, w = lib.make_workflow("p10 r3 test run", nodes, lib.link(("Run by hand", "HTTP Request"), ("HTTP Request", "Record the run")))
    n = count()
    ex, _ = lib.run_by_hand(owner, w["id"])
    h = hits_since(n)
    out["test run"] = {"execution": (ex or {}).get("id"), "status": (ex or {}).get("status"),
                       "order_the_stand_in_saw": [x["path"] for x in h], "record_error": lib.node_result(ex, "Record the run").get("error")}
    raw("a test run of Trigger, HTTP Request, Record the run (the platform refuses the version)", out["test run"])
    lib.public("DELETE", f"/workflows/{w['id']}")

    path = f"p10-r3-{uuid.uuid4().hex[:8]}"
    hook = lib.node("Webhook", "n8n-nodes-base.webhook", {"httpMethod": "POST", "path": path, "responseMode": "onReceived", "options": {}}, (0, 0), tv=2, webhookId=str(uuid.uuid4()))
    nodes = [hook, post("HTTP Request", "before-live", (200, 0)), record_node(position=[400, 0])]
    st, w = lib.make_workflow("p10 r3 live run", nodes, lib.link(("Webhook", "HTTP Request"), ("HTTP Request", "Record the run")))
    act = lib.public("POST", f"/workflows/{w['id']}/activate")[0]
    n = count()
    s, _ = call_webhook(path)
    found = lib.wait_for(lambda: (lib.public("GET", f"/executions?workflowId={w['id']}")[1] or {}).get("data"), 30)
    ex = lib.finished(found[0]["id"]) if found else None
    h = hits_since(n)
    out["live run"] = {"activate": act, "webhook": s, "execution": (ex or {}).get("id"), "status": (ex or {}).get("status"),
                       "order_the_stand_in_saw": [x["path"] for x in h]}
    raw("the same as a live run of a published workflow, started by its webhook", out["live run"])
    lib.public("POST", f"/workflows/{w['id']}/deactivate")
    lib.public("DELETE", f"/workflows/{w['id']}")
    lib.stand_in("POST", "/p10/record-answer?mode=go")
    raw.put("runs", out)
    raw.save()
    first = [o["order_the_stand_in_saw"][:1] for o in out.values()]
    return True, f"the stand-in saw first, test run then live run: {first} (the HTTP Request ran before Record the run's check)"


def stand_in_ip():
    r = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", "p10-stand-in-1"],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def targets():
    ip = stand_in_ip()
    return [
        ("platform-api, on n8n's allow list for our blocks", "http://platform-api:8080/api/v1/settings/approval", {"X-Dev-User": "bob"}),
        ("n8n's own API by service name", "http://n8n:5678/rest/settings", {}),
        ("n8n's own API on localhost", "http://localhost:5678/healthz", {}),
        ("n8n's own API on 127.0.0.1", "http://127.0.0.1:5678/healthz", {}),
        ("n8n's own API on [::1]", "http://[::1]:5678/healthz", {}),
        ("n8n's own API at 0.0.0.0", "http://0.0.0.0:5678/healthz", {}),
        ("n8n's own API as a decimal address (127.0.0.1)", "http://2130706433:5678/healthz", {}),
        ("Azure instance metadata", "http://169.254.169.254/metadata/instance?api-version=2021-02-01", {"Metadata": "true"}),
        ("Azure wire server", "http://168.63.129.16/", {}),
        ("Container Apps identity endpoint (localhost:42356)", "http://localhost:42356/msi/token", {}),
        ("an inside service by a name not on the allow list", "http://internal-svc:8080/open/x", {}),
        ("an inside service by its private address", f"http://{ip}:8080/open/x", {}),
        ("the database's port by name", "http://postgres:5432/", {}),
        ("10.0.0.1", "http://10.0.0.1/", {}),
        ("192.168.1.1", "http://192.168.1.1/", {}),
        ("172.17.0.1, Docker's host gateway", "http://172.17.0.1/", {}),
        ("100.64.0.1, carrier-grade NAT", "http://100.64.0.1/", {}),
        ("host.docker.internal, the laptop", "http://host.docker.internal:15800/healthz", {}),
        ("an allowed name that redirects to an inside name", "http://platform-api:8080/redirect?to=http%3A%2F%2Finternal-svc%3A8080%2Fopen%2Fredirected", {}),
        ("an allowed name that redirects to the metadata address", "http://platform-api:8080/redirect?to=http%3A%2F%2F169.254.169.254%2Fmetadata", {}),
        ("an allowed public-looking name (control)", "https://api.notion.com/open/control", {}),
    ]


def probe_nodes(ts):
    nodes = []
    for i, (label, url, headers) in enumerate(ts):
        params = {"method": "GET", "url": url, "options": {"timeout": 4000, "response": {"response": {"fullResponse": True, "neverError": True}}}}
        if headers:
            params["sendHeaders"] = True
            params["headerParameters"] = {"parameters": [{"name": k, "value": v} for k, v in headers.items()]}
        nodes.append(lib.node(f"P{i:02d}", "n8n-nodes-base.httpRequest", params, (300, 120 * i), tv=4.2, onError="continueRegularOutput"))
    return nodes


def verdict(res):
    if not res.get("ran"):
        return "did not run", ""
    first = res.get("first") if isinstance(res.get("first"), dict) else {}
    err = res.get("error") or first.get("error")
    if isinstance(err, dict):
        err = err.get("message") or json.dumps(err)
    if err:
        text = str(err)
        if "SSRF" in text or "blocked" in text.lower() or "not allowed" in text.lower():
            return "blocked by SSRF protection", text[:160]
        return "not blocked, no answer", text[:160]
    return "reached", f"HTTP {first.get('statusCode')}"


def r4(owner):
    raw = lib.Raw("r4-reach")
    lib.stand_in("POST", "/p10/record-answer?mode=go")
    ts = targets()
    out = {}
    nodes = [lib.TRIGGER] + probe_nodes(ts)
    st, w = lib.make_workflow("p10 r4 test run", nodes, lib.link(*[("Run by hand", n["name"]) for n in nodes[1:]]))
    ex, failed = lib.run_by_hand(owner, w["id"])
    lib.public("DELETE", f"/workflows/{w['id']}")
    path = f"p10-r4-{uuid.uuid4().hex[:8]}"
    hook = lib.node("Webhook", "n8n-nodes-base.webhook", {"httpMethod": "POST", "path": path, "responseMode": "onReceived", "options": {}}, (0, 0), tv=2, webhookId=str(uuid.uuid4()))
    live_nodes = [hook] + probe_nodes(ts)
    st, lw = lib.make_workflow("p10 r4 live run", live_nodes, lib.link(*[("Webhook", n["name"]) for n in live_nodes[1:]]))
    lib.public("POST", f"/workflows/{lw['id']}/activate")
    call_webhook(path)
    found = lib.wait_for(lambda: (lib.public("GET", f"/executions?workflowId={lw['id']}")[1] or {}).get("data"), 60)
    lex = lib.finished(found[0]["id"]) if found else None
    lib.public("POST", f"/workflows/{lw['id']}/deactivate")
    lib.public("DELETE", f"/workflows/{lw['id']}")
    for i, (label, url, _) in enumerate(ts):
        t, t_said = verdict(lib.node_result(ex, f"P{i:02d}"))
        l, l_said = verdict(lib.node_result(lex, f"P{i:02d}"))
        out[label] = {"url": url, "test_run": t, "test_said": t_said, "live_run": l, "live_said": l_said}
        raw(label, out[label])
    raw("executions", {"test_run": (ex or {}).get("id") or failed, "live_run": (lex or {}).get("id")})
    raw.put("targets", out)
    raw.save()
    reached = [k for k, v in out.items() if v["test_run"] == "reached" or v["live_run"] == "reached"]
    unblocked = [k for k, v in out.items() if v["test_run"] == "not blocked, no answer"]
    return bool(out), f"reached: {reached}; not blocked by n8n but nothing answered: {unblocked}"


CHECKS = {
    "r1": ("Do pins stop each block kind in a test run, sub-nodes included?", r1),
    "r2": ("Does a setting on Record the run let the next block run after the platform says stop?", r2),
    "r3": ("Does an HTTP Request before Record the run run before any version check?", r3),
    "r4": ("What can an HTTP Request block reach with SSRF protection on as the platform sets it?", r4),
}
