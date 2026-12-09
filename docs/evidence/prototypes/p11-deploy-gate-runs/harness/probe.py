"""Spike DG-S2's probes on the dgs2 platform stack. check.sh runs each in the stack's e2e container:

    probe.py withask | pins | settings | digest | perf

Each drives the platform's API as the e2e suite does (e2e/tests/harness.py), reads n8n's own
records, and writes what it saw to /out/<probe>.json, which is raw/ on the host. It writes ids,
states, statuses, words and timings, never a key. Flags in /flags switch the patches of
overlay/sitecustomize.py on, and each probe sets the ones it needs.
"""

import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, "/e2e/tests")

import httpx  # noqa: E402
import psycopg  # noqa: E402
from harness import PLATFORM_API_URL, Api, MockGithub, N8nOwner  # noqa: E402

type Json = dict[str, Any]

OUT = Path("/out")
FLAGS = Path("/flags")
LOGGER = "http://harness-logger:8080"
MOCK_SLACK = "http://mock-slack:8500"
LANGGRAPH = {"GitHub repository": "langchain-ai/langgraph", "Jira project": "MOCK"}
ASK = "CUSTOM.wabAskForYes"
MAKE = "CUSTOM.wabMakeApprovedChanges"
AFTER = "After the write"
SCOPES = [
    "workflow:read",
    "workflow:update",
    "workflow:list",
    "workflow:activate",
    "execution:read",
    "execution:list",
    "credential:create",
    "credential:list",
    "credential:delete",
]

api = Api(PLATFORM_API_URL)
owner = N8nOwner()
_public: httpx.Client | None = None


def flags(*names: str) -> None:
    for old in FLAGS.iterdir():
        old.unlink()
    for name in names:
        (FLAGS / name).touch()


def public() -> httpx.Client:
    """n8n's public API with an API key of our own, so the executions come back as JSON."""
    global _public
    if _public is None:
        listed = owner.call("GET", "/api-keys")
        for item in listed["items"] if isinstance(listed, dict) else listed:
            if item["label"] == "dgs2-harness":
                owner.call("DELETE", f"/api-keys/{item['id']}")
        made = owner.call(
            "POST", "/api-keys", {"label": "dgs2-harness", "expiresAt": None, "scopes": SCOPES}
        )
        _public = httpx.Client(
            base_url="http://n8n:5678/api/v1",
            headers={"X-N8N-API-KEY": made["rawApiKey"]},
            timeout=30,
        )
    return _public


def read(path: str, **params: Any) -> Json:
    """A GET on n8n's public API. n8n answers 503 now and then on this crowded Docker VM, so a
    5xx or a dropped connection is tried again for up to a minute."""
    for _ in range(30):
        try:
            response = public().get(path, params=params)
        except httpx.TransportError:
            time.sleep(2)
            continue
        if response.status_code < 500:
            response.raise_for_status()
            return response.json()
        time.sleep(2)
    raise SystemExit(f"n8n did not answer GET {path}")


def execution(execution_id: str, settled: bool = True) -> Json:
    """n8n's record of the execution with its data. Settled, it waits up to a minute for n8n to
    finish it, since our API may end a run while n8n still retries the block that was refused."""
    found: Json = {}
    for _ in range(60):
        found = read(f"/executions/{execution_id}", includeData="true")
        if not settled or found.get("status") not in ("new", "running"):
            break
        time.sleep(1)
    return found


def run_data(found: Json) -> Json:
    return ((found.get("data") or {}).get("resultData") or {}).get("runData") or {}


def block_runs(found: Json, names: list[str], pins: Json | None = None) -> Json:
    """For each block, whether n8n has a run of it, and what that run shows. `pins` is the
    pinned output the probe set, since an execution's workflowData holds no pins."""
    data = run_data(found)
    pins = pins or {}
    shown: Json = {}
    for name in names:
        tries = data.get(name) or []
        if not tries:
            shown[name] = {"ran": False, "pinned": name in pins}
            continue
        last = tries[-1]
        main = ((last.get("data") or {}).get("main") or [[]])[0] or []
        shown[name] = {
            "ran": True,
            "pinned": name in pins,
            "status": last.get("executionStatus"),
            "execution_ms": last.get("executionTime"),
            "error": (last.get("error") or {}).get("message"),
            "output": [item.get("json") for item in main][:2],
            "output_is_pin": [item.get("json") for item in main]
            == [p.get("json") for p in pins.get(name, [])],
        }
    return shown


def logger_log() -> list[Json]:
    return httpx.get(f"{LOGGER}/log", timeout=10).json()["requests"]


def clear_logger() -> None:
    httpx.delete(f"{LOGGER}/log", timeout=10)


def slack_sent() -> int:
    return len(httpx.get(f"{MOCK_SLACK}/_sent", timeout=10).json()["sent"])


def tickets() -> int:
    return len(api.tickets())


def set_up(name: str, *, on: bool) -> Json:
    body: Json = {
        "name": name,
        "instruction": "Check LangGraph for new releases.",
        "agents": [{"card_id": "crd_version_checker", "values": LANGGRAPH}],
        "schedule": {"day": "every_day", "at": "09:00"},
        "on": on,
    }
    return api.post("carol", "/api/v1/agent-use-cases", body, expect=(201,)).json()


def test_run(use_case_id: str) -> str:
    started = api.post(
        "carol",
        f"/api/v1/use-cases/{use_case_id}/runs",
        {"test": True},
        expect=(201, 409, 422),
        headers={"Idempotency-Key": f"dgs2-{uuid.uuid4()}"},
    )
    if started.status_code != 201:
        return f"refused {started.status_code}: {started.json().get('detail')}"
    return started.json()["run_id"]


def ended(run_id: str, states: set[str] | None = None) -> Json:
    return api.wait_for_state(
        "carol", run_id, states or {"succeeded", "failed", "rejected", "skipped"}
    )


def run_story(run_id: str) -> Json:
    view = api.run_view("carol", run_id)
    events = api.events_after("carol", run_id)
    linked = [e["data"] for e in events if e["kind"] == "execution_linked"]
    return {
        "run_id": run_id,
        "state": view.get("state"),
        "outcome": view.get("outcome"),
        "reason": view.get("reason"),
        "written": view.get("written"),
        "executions": linked,
        "events": [(e["kind"], e.get("text") or e.get("summary") or "") for e in events],
    }


def node(name: str, kind: str, version: float, parameters: Json, at: int, **more: Any) -> Json:
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "type": kind,
        "typeVersion": version,
        "position": [at, 600],
        "parameters": parameters,
        **more,
    }


def write_blocks(keys: Json) -> list[Json]:
    """One of each of n8n's own write blocks the plan names, each set to go on past a failure, so
    that when they run unpinned every one of them is tried."""
    go_on = {"onError": "continueRegularOutput"}
    return [
        node(
            "HTTP Request POST",
            "n8n-nodes-base.httpRequest",
            4.2,
            {
                "method": "POST",
                "url": f"{LOGGER}/http-request",
                "sendBody": True,
                "specifyBody": "json",
                "jsonBody": '{"from": "http request"}',
                "options": {},
            },
            1200,
            **go_on,
        ),
        node(
            "Code calls out",
            "n8n-nodes-base.code",
            2,
            {
                "jsCode": (
                    f"await this.helpers.httpRequest({{ method: 'POST', url: '{LOGGER}/code', "
                    "body: { from: 'code' }, json: true });\nreturn [{ json: { ran: true } }];"
                )
            },
            1400,
            **go_on,
        ),
        node(
            "Jira create issue",
            "n8n-nodes-base.jira",
            1,
            {
                "jiraVersion": "cloud",
                "project": {"__rl": True, "value": "10000", "mode": "id"},
                "issueType": {"__rl": True, "value": "10001", "mode": "id"},
                "summary": "made by a test run",
                "additionalFields": {},
            },
            1600,
            credentials={"jiraSoftwareCloudApi": keys["jira"]},
            **go_on,
        ),
        node(
            "Slack post",
            "n8n-nodes-base.slack",
            2.3,
            {
                "select": "channel",
                "channelId": {"__rl": True, "value": "C0HARNESS", "mode": "id"},
                "text": "posted by a test run",
                "otherOptions": {},
            },
            1800,
            credentials={"slackApi": keys["slack"]},
            **go_on,
        ),
        node(
            "Google Sheets append",
            "n8n-nodes-base.googleSheets",
            4.5,
            {
                "authentication": "serviceAccount",
                "operation": "append",
                "documentId": {"__rl": True, "value": "1HarnessSheet", "mode": "id"},
                "sheetName": {"__rl": True, "value": "gid=0", "mode": "list"},
                "columns": {"mappingMode": "autoMapInputData", "value": {}},
                "options": {},
            },
            2000,
            credentials={"googleApi": keys["sheets"]},
            **go_on,
        ),
    ]


WRITE_NAMES = [
    "HTTP Request POST",
    "Code calls out",
    "Jira create issue",
    "Slack post",
    "Google Sheets append",
]
PINS = {name: [{"json": {"pinned": f"{name} is pinned for test runs"}}] for name in WRITE_NAMES}
FAKE_PEM = (
    "-----BEGIN " "PRIVATE KEY-----\nMIIBVQIBADANBgkqhkiG9w0BAQEFAASCAT8wggE7AgEAAkEAharnessnotakey\n"
    "-----END " "PRIVATE KEY-----\n"
)


def make_keys() -> Json:
    """Keys for the five blocks, made in the platform's n8n just before a run, since the
    platform's credential sweep deletes keys it did not make. Jira points at harness-logger,
    Slack at mock Slack's test key, and Google's is not a real key."""
    made: Json = {}
    wanted = {
        "jira": (
            "jiraSoftwareCloudApi",
            {"email": "harness@example.com", "apiToken": "not-a-token", "domain": LOGGER},
        ),
        "slack": ("slackApi", {"accessToken": "mock-slack-token"}),
        "sheets": (
            "googleApi",
            {
                "email": "harness@example.iam.gserviceaccount.com",
                "privateKey": FAKE_PEM,
            },
        ),
    }
    for short, (kind, data) in wanted.items():
        response = public().post(
            "/credentials", json={"name": f"dgs2 {short}", "type": kind, "data": data}
        )
        if response.status_code >= 300:
            raise SystemExit(f"credential {kind}: {response.status_code} {response.text[:300]}")
        made[short] = {"id": response.json()["id"], "name": f"dgs2 {short}"}
    return made


def keys_still_there(keys: Json) -> Json:
    held = {c["id"] for c in read("/credentials")["data"]}
    return {short: key["id"] in held for short, key in keys.items()}


def no_ask_version(held: Json, keys: Json, pinned: bool) -> Json:
    """The release check with Ask for approval taken out and n8n's five write blocks in its
    place, then Make the approved changes, then a block after it. Pinned, each write block has
    pinned output, as ADR 0045, amendment 7, pins a notice block."""
    nodes = [n for n in held["nodes"] if n["type"] != ASK]
    ask = next(n["name"] for n in held["nodes"] if n["type"] == ASK)
    make = next(n["name"] for n in held["nodes"] if n["type"] == MAKE)
    blocks = write_blocks(keys)
    after = node(AFTER, "n8n-nodes-base.noOp", 1, {}, 2400)
    connections: Json = {}
    for source, outputs in held["connections"].items():
        if source == ask:
            continue
        main = [
            [
                {**edge, "node": blocks[0]["name"]} if edge["node"] == ask else edge
                for edge in output or []
            ]
            for output in outputs.get("main") or []
        ]
        connections[source] = {**outputs, "main": main}
    chain = [*blocks, {"name": make}, after]
    for here, there in zip(chain, chain[1:], strict=False):
        connections[here["name"]] = {
            "main": [[{"node": there["name"], "type": "main", "index": 0}]]
        }
    pins = PINS
    body: Json = {
        "nodes": [*nodes, *blocks, after],
        "connections": connections,
        "versionId": held["versionId"],
        "pinData": {**(held.get("pinData") or {}), **(pins if pinned else {})},
    }
    return body


def tried(use_case_id: str, version_id: str, document: Json) -> None:
    """Records the draft as tried, as builder/service.py's try_beside does for a version an
    Approver said yes to, so the first call's version check takes the test run. It stands for
    the deploy record DG4 adds."""
    with psycopg.connect(os.environ["HARNESS_DB_URL"]) as conn:
        conn.execute(
            "INSERT INTO builder.tried_versions (n8n_version_id, use_case_id, document, digest,"
            " tried_by, tried_at) VALUES (%s, %s, %s, %s, 'carol', now())"
            " ON CONFLICT (n8n_version_id) DO NOTHING",
            (version_id, use_case_id, json.dumps(document), "harness"),
        )


def save(name: str, found: Json) -> None:
    (OUT / f"{name}.json").write_text(json.dumps(found, indent=2, sort_keys=True, default=str))
    print(json.dumps({"saved": name}))


def newest_execution(workflow_id: str) -> int:
    listed = read("/executions", workflowId=workflow_id, limit=20)
    return max((int(e["id"]) for e in listed["data"]), default=0)


def run_execution(story: Json, workflow_id: str, after: int) -> str | None:
    """The run's n8n execution: the one our records linked, else, for a run stopped at its first
    call before it was linked, the first execution of its workflow after `after`, as runs here go
    one by one. n8n lists an execution only once it has stopped running, so it waits for one."""
    if story["executions"]:
        return str(story["executions"][0]["execution_id"])
    for _ in range(60):
        listed = read("/executions", workflowId=workflow_id, limit=20)
        later = sorted(int(e["id"]) for e in listed["data"] if int(e["id"]) > after)
        if later:
            return str(later[0])
        time.sleep(1)
    return None


def first_call(found: Json) -> str | None:
    """The first of our blocks to call the platform in the execution, whose call links the run.
    Start from the Portal never calls."""
    nodes = (found.get("workflowData") or {}).get("nodes") or []
    types = {n["name"]: n["type"] for n in nodes}
    ran = [
        (tries[0].get("startTime") or 0, name)
        for name, tries in run_data(found).items()
        if tries
        and types.get(name, "").startswith("CUSTOM.wab")
        and types[name] != "CUSTOM.wabStartFromPortal"
    ]
    return min(ran)[1] if ran else None


def tidy(use_case_id: str) -> None:
    api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200, 404, 409))


def probe_withask() -> None:
    """Lane 1: a test of the release check, which has Ask for approval, with every patch off
    (the code at its commit) and with every patch on. Both stop at the Ask and write nothing."""
    api.connect_mock_model()
    MockGithub().set_mode("ok")
    found: Json = {}
    for label, on in (("trunk", ()), ("harness", ("checker_off", "digest", "would_make"))):
        flags(*on)
        created = set_up(f"dgs2 with ask {label}", on=False)
        before = tickets()
        after = newest_execution(created["n8n_workflow_id"])
        run_id = test_run(created["use_case_id"])
        state = ended(run_id)
        story = run_story(run_id)
        execution_id = run_execution(story, created["n8n_workflow_id"], after)
        record = execution(execution_id) if execution_id else {}
        held = owner.call("GET", f"/workflows/{created['n8n_workflow_id']}")
        ask = next(n["name"] for n in held["nodes"] if n["type"] == ASK)
        called = first_call(record)
        found[label] = {
            "flags": list(on),
            "run": story,
            "state": state.get("state"),
            "outcome": state.get("outcome"),
            "n8n_status": record.get("status"),
            "ask": block_runs(record, [ask])[ask],
            "first_call": {"block": called, **block_runs(record, [called])[called]}
            if called
            else None,
            "tickets_made": tickets() - before,
        }
        tidy(created["use_case_id"])
    flags()
    save("withask", found)


def probe_pins() -> None:
    """Questions 1 and 2, lanes 2 to 5. A version with no Ask and n8n's five write blocks, each
    pinned, run as a test through the draft run (n8n_starts._run_draft). Then the same five
    unpinned in a workflow run by hand the same way, which shows each sink sees a block that
    runs. Then the test again with the would_make design."""
    api.connect_mock_model()
    MockGithub().set_mode("ok")
    flags("checker_off")
    created = set_up("dgs2 pins", on=False)
    use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
    held = owner.call("GET", f"/workflows/{workflow_id}")
    make = next(n["name"] for n in held["nodes"] if n["type"] == MAKE)
    keys = make_keys()
    edited = owner.call(
        "PATCH", f"/workflows/{workflow_id}", no_ask_version(held, keys, pinned=True)
    )
    tried(use_case_id, edited["versionId"], edited)
    found: Json = {
        "use_case_id": use_case_id,
        "workflow_id": workflow_id,
        "version_id": edited["versionId"],
        "pinned": sorted((edited.get("pinData") or {}).keys()),
    }

    def one_test(label: str) -> Json:
        clear_logger()
        before = {"slack": slack_sent(), "tickets": tickets()}
        keys_now = make_keys() if label != "today" else keys
        if label != "today":
            draft = owner.call("GET", f"/workflows/{workflow_id}")
            body = no_ask_version(held, keys_now, pinned=True)
            body["versionId"] = draft["versionId"]
            again = owner.call("PATCH", f"/workflows/{workflow_id}", body)
            tried(use_case_id, again["versionId"], again)
        after = newest_execution(workflow_id)
        run_id = test_run(use_case_id)
        if run_id.startswith("refused"):
            return {"started": False, "why": run_id}
        state = ended(run_id)
        story = run_story(run_id)
        record = execution(run_execution(story, workflow_id, after) or "")
        return {
            "started": True,
            "run": story,
            "state": state.get("state"),
            "outcome": state.get("outcome"),
            "n8n_status": record.get("status"),
            "n8n_mode": record.get("mode"),
            "n8n_last_block": (record.get("data") or {})
            .get("resultData", {})
            .get("lastNodeExecuted"),
            "n8n_error": ((record.get("data") or {}).get("resultData", {}).get("error") or {}).get(
                "message"
            ),
            "custom_data": record.get("customData"),
            "make_block": make,
            "blocks": block_runs(record, [*WRITE_NAMES, make, AFTER], PINS),
            "logger": logger_log(),
            "slack_posts": slack_sent() - before["slack"],
            "tickets_made": tickets() - before["tickets"],
            "keys_present_after": keys_still_there(keys_now),
        }

    found["today"] = one_test("today")
    flags("checker_off", "would_make")
    found["design"] = one_test("design")
    flags()

    clear_logger()
    keys = make_keys()
    control: Json = {}
    for label, pinned in (("unpinned", False), ("pinned", True)):
        clear_logger()
        before = slack_sent()
        trigger = node("Run by hand", "n8n-nodes-base.manualTrigger", 1, {}, 1000)
        blocks = write_blocks(keys)
        chain = [trigger, *blocks]
        body: Json = {
            "name": f"dgs2 control {label}",
            "nodes": chain,
            "connections": {
                a["name"]: {"main": [[{"node": b["name"], "type": "main", "index": 0}]]}
                for a, b in zip(chain, chain[1:], strict=False)
            },
            "settings": {"executionOrder": "v1", "saveManualExecutions": True},
            "pinData": ({n: [{"json": {"pinned": True}}] for n in WRITE_NAMES} if pinned else {}),
        }
        made = owner.call("POST", "/workflows", body)
        started = owner.call(
            "POST", f"/workflows/{made['id']}/run", {"triggerToStartFrom": {"name": "Run by hand"}}
        )
        execution_id = str(started["executionId"])
        record: Json = {}
        for _ in range(60):
            record = execution(execution_id)
            if record.get("status") not in ("new", "running", "waiting", None):
                break
            time.sleep(1)
        control[label] = {
            "n8n_status": record.get("status"),
            "blocks": block_runs(record, WRITE_NAMES, body["pinData"]),
            "logger": logger_log(),
            "slack_posts": slack_sent() - before,
            "keys_present_after": keys_still_there(keys),
        }
    found["control"] = control
    tidy(use_case_id)
    save("pins", found)


def published(workflow_id: str) -> Json:
    return owner.call("GET", f"/workflows/{workflow_id}/publication-status")


def held_row(workflow_id: str) -> Json:
    with psycopg.connect(os.environ["HARNESS_DB_URL"]) as conn:
        row = conn.execute(
            "SELECT v.version, v.n8n_version_id, v.digest, v.grade FROM builder.use_case_versions v"
            " JOIN builder.use_cases u ON u.use_case_id = v.use_case_id"
            " WHERE u.n8n_workflow_id = %s ORDER BY v.version DESC LIMIT 1",
            (workflow_id,),
        ).fetchone()
        state = conn.execute(
            "SELECT changed_outside_at, changed_outside FROM builder.use_cases"
            " WHERE n8n_workflow_id = %s",
            (workflow_id,),
        ).fetchone()
    return {
        "version": row[0],
        "n8n_version_id": row[1],
        "digest": row[2],
        "grade": row[3],
        "changed_outside_at": None if state is None else str(state[0]),
        "changed_outside": None if state is None else state[1],
    }


def ids(workflow_id: str) -> Json:
    found = owner.call("GET", f"/workflows/{workflow_id}")
    status = published(workflow_id)
    return {
        "versionId": found["versionId"],
        "activeVersionId": found.get("activeVersionId"),
        "liveVersionId": status.get("liveVersionId"),
        "status": status.get("status"),
        "settings": found.get("settings"),
    }


def live_run(use_case_id: str, workflow_id: str, until: set[str]) -> Json:
    after = newest_execution(workflow_id)
    run_id, _ = api.start_run("carol", use_case_id)
    deadline = time.monotonic() + 90
    view: Json = {}
    while time.monotonic() < deadline:
        view = api.run_view("carol", run_id)
        if view.get("state") in until:
            break
        time.sleep(0.5)
    story = run_story(run_id)
    execution_id = run_execution(story, workflow_id, after)
    record = execution(execution_id) if execution_id else {}
    called = first_call(record)
    return {
        "run": story,
        "execution": execution_id,
        "n8n_status": record.get("status"),
        "n8n_mode": record.get("mode"),
        "workflowVersionId": record.get("workflowVersionId"),
        "settings_ran": (record.get("workflowData") or {}).get("settings"),
        "first_call": {"block": called, **block_runs(record, [called])[called]} if called else None,
    }


STOPS = {"awaiting_approval", "succeeded", "failed", "rejected", "skipped"}


def probe_settings() -> None:
    """Question 3, lane 6. Settings changed alone, by n8n's editor call and by the public API,
    on a workflow that is on. Then a run with the digest check off and on."""
    api.connect_mock_model()
    MockGithub().set_mode("ok")
    flags()
    created = set_up("dgs2 settings", on=True)
    use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
    found: Json = {
        "workflow_id": workflow_id,
        "before": ids(workflow_id),
        "row": held_row(workflow_id),
    }
    now = owner.call("GET", f"/workflows/{workflow_id}")
    editor_settings = {**now["settings"], "executionTimeout": 120, "timezone": "America/New_York"}
    owner.call(
        "PATCH",
        f"/workflows/{workflow_id}",
        {"settings": editor_settings, "versionId": now["versionId"]},
    )
    found["after_editor_patch"] = ids(workflow_id)
    now = owner.call("GET", f"/workflows/{workflow_id}")
    put_body = {
        "name": now["name"],
        "nodes": now["nodes"],
        "connections": now["connections"],
        "settings": {
            k: v
            for k, v in {**now["settings"], "executionTimeout": 300}.items()
            if k
            in {
                "saveExecutionProgress",
                "saveManualExecutions",
                "saveDataErrorExecution",
                "saveDataSuccessExecution",
                "executionTimeout",
                "errorWorkflow",
                "timezone",
                "executionOrder",
                "callerPolicy",
                "callerIds",
                "timeSavedPerExecution",
                "availableInMCP",
            }
        },
    }
    answer = public().put(f"/workflows/{workflow_id}", json=put_body)
    found["public_put"] = {
        "status": answer.status_code,
        "text": answer.text[:200] if answer.status_code >= 300 else "",
    }
    found["after_public_put"] = ids(workflow_id)
    found["run_digest_off"] = live_run(use_case_id, workflow_id, STOPS)
    flags("digest")
    found["run_digest_on"] = live_run(use_case_id, workflow_id, STOPS)
    flags()
    time.sleep(75)
    found["after_a_sweep"] = {"ids": ids(workflow_id), "row": held_row(workflow_id)}
    tidy(use_case_id)
    save("settings", found)


def probe_digest() -> None:
    """Question 4, lanes 7 and 8. The release check turned on, run with the digest check on: its
    first call's digest should equal the one recorded when the platform wrote the version. Then
    its blocks changed through the public API, run before and after a publish."""
    api.connect_mock_model()
    MockGithub().set_mode("ok")
    flags("digest")
    created = set_up("dgs2 digest", on=True)
    use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
    found: Json = {
        "workflow_id": workflow_id,
        "row": held_row(workflow_id),
        "ids": ids(workflow_id),
    }
    after = newest_execution(workflow_id)
    tested = test_run(use_case_id)
    ended(tested)
    story = run_story(tested)
    found["test_run"] = {"run": story, "execution": run_execution(story, workflow_id, after)}
    found["real_run"] = live_run(use_case_id, workflow_id, STOPS)
    now = owner.call("GET", f"/workflows/{workflow_id}")
    nodes = [dict(n) for n in now["nodes"]]
    extra = node("Added in n8n", "n8n-nodes-base.noOp", 1, {}, 3000)
    put_body = {
        "name": now["name"],
        "nodes": [*nodes, extra],
        "connections": now["connections"],
        "settings": {
            k: v
            for k, v in now["settings"].items()
            if k
            in {
                "executionOrder",
                "timezone",
                "errorWorkflow",
                "saveManualExecutions",
                "callerPolicy",
                "saveExecutionProgress",
                "saveDataErrorExecution",
                "saveDataSuccessExecution",
                "executionTimeout",
            }
        },
    }
    answer = public().put(f"/workflows/{workflow_id}", json=put_body)
    found["edit_put"] = {
        "status": answer.status_code,
        "text": answer.text[:200] if answer.status_code >= 300 else "",
    }
    found["ids_after_edit"] = ids(workflow_id)
    found["edited_run_unpublished"] = live_run(use_case_id, workflow_id, STOPS)
    draft = owner.call("GET", f"/workflows/{workflow_id}")
    if found["ids_after_edit"]["activeVersionId"] != draft["versionId"]:
        owner.call(
            "POST",
            f"/workflows/{workflow_id}/activate",
            {"versionId": draft["versionId"], "expectedChecksum": draft.get("checksum")},
        )
        api.poll("n8n to publish the edit", lambda: published(workflow_id)["status"] == "published")
    found["ids_after_publish"] = ids(workflow_id)
    found["edited_run_published"] = live_run(use_case_id, workflow_id, STOPS)
    flags()
    tidy(use_case_id)
    save("digest", found)


def probe_perf() -> None:
    """The perf box: runs of the release check, interleaved, with the digest check off (the code
    at its commit) and on. Each run's first call is timed by n8n (the run time of the first of
    our blocks, Read release in the release check) and by platform-api (HARNESS_CALL in its log,
    which check.sh joins)."""
    count = int(os.environ.get("PERF_RUNS", "50"))
    api.connect_mock_model()
    MockGithub().set_mode("ok")
    flags()
    created = set_up("dgs2 perf", on=True)
    use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
    rows: list[Json] = []
    for i in range(count * 2):
        digest_on = i % 2 == 1
        flags(*(("digest",) if digest_on else ()))
        ran = live_run(use_case_id, workflow_id, STOPS)
        rows.append(
            {
                "i": i,
                "digest": digest_on,
                "execution": ran["execution"],
                "state": ran["run"]["state"],
                "first_block": (ran["first_call"] or {}).get("block"),
                "record_ms": (ran["first_call"] or {}).get("execution_ms"),
            }
        )
    flags()
    tidy(use_case_id)
    save("perf", {"workflow_id": created["n8n_workflow_id"], "rows": rows})


PROBES = {
    "withask": probe_withask,
    "pins": probe_pins,
    "settings": probe_settings,
    "digest": probe_digest,
    "perf": probe_perf,
}

if __name__ == "__main__":
    PROBES[sys.argv[1]]()
