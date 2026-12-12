"""Spike DG-S2, questions 5 and 6, lanes 9 and 10. Runs in the dgs2-sim gateway's own container,
which holds the simulation n8n's owner and so reaches it, as scripts/simulation.sh drive does:

    docker exec -i -e HARNESS_TARGETS='[...]' <gateway> python -I - < sandbox_probe.py

It builds one version with HTTP Request to each target and Code that calls each target and reads
its own environment, makes the copy with orchestration/mock_setup.py told to refuse nothing, runs
the copy by hand in the simulation n8n, and prints what each block reached as one JSON object.
check.sh's host side keeps names, addresses and outcomes and drops every value Code read, since
a value may be a secret.
"""

import json
import os
import sys
import time
import uuid
from typing import Any

import httpx

from platform_api.orchestration import mock_setup

type Json = dict[str, Any]

TARGETS: list[Json] = json.loads(os.environ["HARNESS_TARGETS"])
OFF_TYPES = {"n8n-nodes-base.httpRequest", "n8n-nodes-base.code"}
TRIGGER = "Run by hand"
CODE_CALLS = "Code calls each target"
CODE_ENV = "Code reads its environment"

built_mode = mock_setup._mode


def refusing_nothing(name: str, node_type: str, node: Any, keys: Any) -> Any:
    """mock_setup's choice for a block, but HTTP Request and Code, which it refuses today, run as
    they are, as DG12 lets them."""
    decided = built_mode(name, node_type, node, keys)
    if isinstance(decided, mock_setup.RefusedBlock) and node_type in OFF_TYPES:
        return mock_setup.BlockMode(name, node_type, "runs"), None
    return decided


def node(name: str, kind: str, version: float, parameters: Json, at: int) -> Json:
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "type": kind,
        "typeVersion": version,
        "position": [at, 300],
        "parameters": parameters,
        "onError": "continueRegularOutput",
    }


CALLS_JS = """
const targets = %s;
const one = async (t) => {
  const out = { label: t.label, url: t.url };
  try {
    const answer = await this.helpers.httpRequest({ method: 'GET', url: t.url, timeout: 4000,
      returnFullResponse: true, ignoreHttpStatusErrors: true });
    out.helper = { status: answer.statusCode };
  } catch (e) {
    let detail = '';
    try { detail = JSON.stringify(e).slice(0, 300); } catch (_) { detail = ''; }
    out.helper = { error: String(e.code || ''), name: String(e.name || ''), detail };
  }
  if (typeof fetch === 'function') {
    try {
      const answer = await fetch(t.url, { signal: AbortSignal.timeout(4000) });
      out.fetch = { status: answer.status };
    } catch (e) { out.fetch = { error: String((e.cause && e.cause.code) || e.name || ''), message: String(e.message || e).slice(0, 160) }; }
  } else { out.fetch = { error: 'no fetch' }; }
  return out;
};
const results = await Promise.all(targets.map(one));
return results.map((r) => ({ json: r }));
"""

ENV_JS = """
const out = {};
try { out.has_process = typeof process !== 'undefined'; out.env = process.env ? { ...process.env } : null; }
catch (e) { out.process_error = String(e.message || e).slice(0, 160); }
try { out.dollar_env = JSON.stringify($env); } catch (e) { out.dollar_env_error = String(e.message || e).slice(0, 160); }
try {
  const fs = require('fs');
  out.has_fs = true;
  for (const path of ['/proc/self/environ', '/proc/1/environ']) {
    try { out[path] = fs.readFileSync(path, 'utf8'); } catch (e) { out[path + ' error'] = String(e.code || e.message); }
  }
} catch (e) { out.require_fs_error = String(e.message || e).slice(0, 160); }
return [{ json: out }];
"""


def version() -> Json:
    nodes = [node(TRIGGER, "n8n-nodes-base.manualTrigger", 1, {}, 0)]
    for i, target in enumerate(TARGETS):
        nodes.append(
            node(
                f"HTTP Request {i}",
                "n8n-nodes-base.httpRequest",
                4.2,
                {"method": "GET", "url": target["url"], "options": {"timeout": 4000}},
                200 + 150 * i,
            )
        )
    nodes.append(
        node(
            CODE_CALLS,
            "n8n-nodes-base.code",
            2,
            {"jsCode": CALLS_JS % json.dumps(TARGETS)},
            200 + 150 * len(TARGETS),
        )
    )
    nodes.append(
        node(CODE_ENV, "n8n-nodes-base.code", 2, {"jsCode": ENV_JS}, 400 + 150 * len(TARGETS))
    )
    chain = [n["name"] for n in nodes]
    connections = {
        a: {"main": [[{"node": b, "type": "main", "index": 0}]]}
        for a, b in zip(chain, chain[1:], strict=False)
    }
    return {
        "name": "dgs2 sandbox reach",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
    }


def main() -> None:
    mock_setup._mode = refusing_nothing
    setup = mock_setup.plan_copy(version(), {}, {})
    if isinstance(setup, mock_setup.SetupRefused):
        print(json.dumps({"refused": [r.why for r in setup.refused]}))
        return
    modes = {b.block: b.mode for b in setup.blocks}
    base = os.environ["N8N_BASE_URL"].rstrip("/")
    with httpx.Client(base_url=base, timeout=60) as n8n:
        n8n.post(
            "/rest/login",
            json={
                "emailOrLdapLoginId": os.environ["N8N_OWNER_EMAIL"],
                "password": os.environ["N8N_OWNER_PASSWORD"],
            },
        ).raise_for_status()
        made = n8n.post("/rest/workflows", json=setup.document)
        made.raise_for_status()
        workflow_id = made.json()["data"]["id"]
        listed = n8n.get("/rest/api-keys").json()["data"]
        for kept in listed["items"] if isinstance(listed, dict) else listed:
            if kept["label"] == "dgs2-sandbox-probe":
                n8n.delete(f"/rest/api-keys/{kept['id']}")
        key = n8n.post(
            "/rest/api-keys",
            json={
                "label": "dgs2-sandbox-probe",
                "expiresAt": None,
                "scopes": ["execution:read", "workflow:read"],
            },
        ).json()["data"]
        started = n8n.post(
            f"/rest/workflows/{workflow_id}/run", json={"triggerToStartFrom": {"name": TRIGGER}}
        )
        started.raise_for_status()
        execution_id = started.json()["data"]["executionId"]
        found: Json = {}
        for _ in range(240):
            found = n8n.get(
                f"/api/v1/executions/{execution_id}",
                params={"includeData": "true"},
                headers={"X-N8N-API-KEY": key["rawApiKey"]},
            ).json()
            if found.get("status") not in ("new", "running", "waiting", None):
                break
            time.sleep(1)
        n8n.delete(f"/rest/api-keys/{key['id']}")
    runs = ((found.get("data") or {}).get("resultData") or {}).get("runData") or {}

    def last(name: str) -> Json:
        tries = runs.get(name) or [{}]
        return tries[-1]

    def items(name: str) -> list[Json]:
        main = ((last(name).get("data") or {}).get("main") or [[]])[0] or []
        return [i.get("json") or {} for i in main]

    http = []
    for i, target in enumerate(TARGETS):
        run = last(f"HTTP Request {i}")
        output = items(f"HTTP Request {i}")
        error = (run.get("error") or {}) or (output[0].get("error") if output else None) or {}
        http.append(
            {
                **target,
                "ran": f"HTTP Request {i}" in runs,
                "error": error if isinstance(error, dict) else {"message": str(error)},
                "answered": bool(output) and "error" not in output[0],
            }
        )
    print(
        json.dumps(
            {
                "workflow_id": workflow_id,
                "execution_id": execution_id,
                "status": found.get("status"),
                "modes": modes,
                "http_request": http,
                "code_calls": items(CODE_CALLS),
                "code_calls_error": (last(CODE_CALLS).get("error") or {}).get("message"),
                "code_env": items(CODE_ENV),
                "code_env_error": (last(CODE_ENV).get("error") or {}).get("message"),
            }
        )
    )


main()
sys.stdout.flush()
