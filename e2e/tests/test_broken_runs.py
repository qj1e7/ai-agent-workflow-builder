"""How often Fix it for me gets a broken run going again (issue #516), over the fixed set in
broken_runs.py. Each case is drafted with the mock model, deployed to live with Bob's approval,
broken, and run. Where the run page offers Fix it for me, Carol presses it, Bob approves the fix,
and the workflow runs again while what broke it stays broken.

BROKEN_RUNS picks who plays the fix's agents:

- rehearsal: the mock model, which submits the fix the case holds. It is free, and it shows the
  most any model could reach: a case it can't get through is held up by the platform.
- real: the model the BROKEN_RUNS_MODEL_* settings name, called for the fix alone. It costs
  money, so it stops before a case that could pass BROKEN_RUNS_DOLLARS.

Each try prints one BROKEN_RUN line of JSON for docs/evidence/. A test fails only when its case
couldn't be set up or read, never because a fix didn't work: this measures. It takes a stack with
the practice systems and fixes on, as docs/evidence/fix-it-for-me/README.md says."""

import json
import os
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from broken_runs import BROKEN_RUNS, REPO, Broken
from harness import MOCK_GITHUB_URL, MOCK_MODEL_URL, Api, Json, fail
from test_drafted_workflow import ANY_APPROVER, APPROVERS, SETTLED, answer, drafted_now
from test_practice_systems import deployable

MODE = os.environ.get("BROKEN_RUNS", "")
TRIES = int(os.environ.get("BROKEN_RUNS_TRIES") or 1)
DOLLARS = float(os.environ.get("BROKEN_RUNS_DOLLARS") or 0)
MOST_A_FIX_SPENDS = 2.0
"""The platform's own cap on one fix (ADR 0055)."""
FIX_SECONDS = 20 * 60 + 60
PRICED = "claude-sonnet-5-5"
"""The mock model's name that a fix's cost count can price."""
DEPLOYED = ("on", "test_failed", "failed", "declined", "dropped")
spent_so_far = 0.0

pytestmark = pytest.mark.skipif(
    MODE not in ("rehearsal", "real"),
    reason="a measurement, run by hand: BROKEN_RUNS=rehearsal",
)


def tell(base: str, path: str, body: Any) -> Any:
    response = httpx.post(f"{base}/_admin/{path}", json=body, timeout=5)
    if response.status_code != 200:
        fail(f"{base}/_admin/{path} refused {body!r}: {response.text[:200]}")
    return response.json()


def until(what: str, seconds: float, probe: Callable[[], Json | None]) -> Json:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := probe():
            return found
        time.sleep(1)
    fail(f"timed out after {seconds:.0f}s waiting for {what}")


def put_everything_back(api: Api) -> None:
    tell(MOCK_GITHUB_URL, "mode", {"mode": "ok"})
    tell(MOCK_GITHUB_URL, "releases", {"releases": None})
    tell(MOCK_MODEL_URL, "plan", {"plan": None})
    tell(MOCK_MODEL_URL, "fix", {"changes": None})
    api.post("carol", "/api/v1/dev/practice-jira/fields", {"change": "reset"}, expect=(204,))


def bob_approves_the_deploy(api: Api, approval_id: str) -> Json:
    """The page he approved, as he read it."""
    path = f"/api/v1/deploy-approvals/{approval_id}"
    page = api.get("bob", path)
    said = {"verdict": "approve", "digest": page["digest"]}
    api.post("bob", f"{path}/decisions", said, expect=(201,))
    return page


def put_live(api: Api, case: Broken) -> Json:
    """The case's workflow, drafted and approved, and how its Deploy to live ended."""
    tell(MOCK_MODEL_URL, "plan", {"plan": case.plan})
    words = (
        f"Draft an n8n workflow that every Monday at 09:00 checks {REPO} for a new release and "
        f"raises a ticket in MOCK ({case.plan['name']})"
    )
    started = api.post("carol", "/api/v1/drafted-workflows", {"words": words}, expect=(202,))
    drafted_id = started.json()["drafted_id"]
    view = drafted_now(api, drafted_id, SETTLED)
    assert view["state"] == "draft", view.get("said")
    if view["needed"]:
        answer(api, "carol", view, APPROVERS, choice=ANY_APPROVER)
    view = deployable(api, drafted_id)
    path = f"/api/v1/drafted-workflows/{drafted_id}/deploy"
    sent = api.post("carol", path, {"revision": view["revision"]}, expect=(200,)).json()
    bob_approves_the_deploy(api, sent["approval"]["approval_id"])
    return drafted_now(api, drafted_id, DEPLOYED, seconds=180)["deploy"]


def break_it(api: Api, case: Broken) -> None:
    if case.github is not None:
        tell(MOCK_GITHUB_URL, "mode", dict(case.github))
    if case.release is not None:
        path = f"{MOCK_GITHUB_URL}/repos/{REPO}/releases"
        releases = httpx.get(path, params={"per_page": 5}, timeout=5).json()
        newest = {**releases[0], **case.release}
        releases[0] = {name: value for name, value in newest.items() if value is not None}
        tell(MOCK_GITHUB_URL, "releases", {"releases": releases})
    if case.jira is not None:
        path = "/api/v1/dev/practice-jira/fields"
        api.post("carol", path, dict(case.jira), expect=(204,))


def ran(api: Api, use_case_id: str) -> Json:
    """One run to its end, with Bob approving where it asks. The live check may refuse his
    approval (ADR 0067), and then the run still waits, with the words he got."""
    run_id, _ = api.start_run("alice", use_case_id)
    over = ("failed", "succeeded", "rejected", "expired")

    def probe(*states: str) -> Callable[[], Json | None]:
        def read() -> Json | None:
            view = api.run_view("alice", run_id)
            return view if view["state"] in states else None

        return read

    view = until(f"run {run_id}", 180, probe("awaiting_approval", *over))
    if view["state"] == "awaiting_approval":
        approval_id = view["approval"]["approval_id"]
        digest = api.get("bob", f"/api/v1/approvals/{approval_id}")["digest"]
        said = {"step": 0, "verdict": "approve", "digest": digest}
        path = f"/api/v1/approvals/{approval_id}/decisions"
        answered = api.post("bob", path, said, expect=(201, 409))
        if answered.status_code == 409:
            return {**view, "approval_refused": answered.json()["message"]}
        view = until(f"run {run_id} after the approval", 180, probe(*over))
    return view


def how_it_stopped(api: Api, run_id: str) -> Json:
    stops = [e["data"] for e in api.events_after("alice", run_id) if e["kind"] == "run_failed"]
    kept = ("stage", "reason", "message", "block", "own_error", "retryable")
    stop = {name: stops[-1].get(name) for name in kept} if stops else {}
    return {**stop, "live_check": bool(stops and stops[-1].get("live_check"))}


def connect_the_fixer(api: Api, case: Broken) -> None:
    if MODE == "rehearsal":
        tell(MOCK_MODEL_URL, "fix", {"changes": [dict(c) for c in case.fix] or None})
        return
    model = {
        "style": os.environ["BROKEN_RUNS_MODEL_STYLE"],
        "base_url": os.environ["BROKEN_RUNS_MODEL_URL"],
        "model": os.environ["BROKEN_RUNS_MODEL"],
        "api_key": os.environ["BROKEN_RUNS_MODEL_KEY"],
    }
    path = "/api/v1/settings/model"
    saved = api.request("alice", "PUT", path, expect=(200,), json_body=model).json()
    if saved["status"] == "awaiting_confirmation":
        digest = api.get("bob", path)["pending"]["digest"]
        said = {"verdict": "confirm", "digest": digest}
        api.post("bob", f"{path}/address-decision", said, expect=(200,))


def fixed(api: Api, run_id: str, use_case_id: str) -> Json:
    """Presses Fix it for me and follows it to the next run. Each step it reached."""
    global spent_so_far
    began = time.monotonic()
    fix_id = api.post("carol", f"/api/v1/runs/{run_id}/fixes", expect=(202,)).json()["fix_id"]
    path = f"/api/v1/fixes/{fix_id}"

    def reached(*waiting: str) -> Callable[[], Json | None]:
        def read() -> Json | None:
            view = api.get("carol", path)
            return None if view["state"] in waiting else view

        return read

    view = until(f"fix {fix_id}", FIX_SECONDS, reached("drafting"))
    events = [e for e in api.events_after("alice", run_id) if e["data"].get("fix_id") == fix_id]
    ended = next(e for e in events if e["kind"] in ("fix_proposed", "fix_handed_back"))["data"]
    spent = ended["spent"]
    spent_so_far += spent["dollars"]
    result: Json = {
        "fix": view["state"],
        "why": ended.get("why"),
        "told": view["why_handed_back"],
        "asks": question["words"] if (question := view["question"]) else None,
        "steps": [
            f"{e['data']['to']}: {e['data']['found']}" for e in events if e["kind"] == "fix_handoff"
        ],
        "changes": None,
        "calls": spent["calls"],
        "dollars": spent["dollars"],
        "seconds": round(time.monotonic() - began),
        "on": False,
        "next_run": None,
    }
    if view["state"] != "ready":
        return result
    view = api.post("carol", f"{path}/deploy", expect=(202,)).json()
    if view["approval_id"] is not None:
        result["changes"] = bob_approves_the_deploy(api, view["approval_id"])["fix"]["changes"]
    view = until(
        f"fix {fix_id} going live", 300, reached("ready", "waiting", "approved", "testing")
    )
    result |= {"fix": view["state"], "on": view["state"] == "on"}
    if result["on"]:
        again = ran(api, use_case_id)
        result["next_run"] = again["state"]
        if again["state"] == "failed":
            result["next_stop"] = how_it_stopped(api, again["run_id"])
    return result


@pytest.mark.parametrize("turn", range(1, TRIES + 1))
@pytest.mark.parametrize("case", BROKEN_RUNS, ids=lambda case: case.name)
def test_a_broken_run_is_measured(api: Api, case: Broken, turn: int) -> None:
    if MODE == "real" and spent_so_far + MOST_A_FIX_SPENDS > DOLLARS:
        pytest.skip(f"the next fix could pass the ${DOLLARS:g} limit: ${spent_so_far:.2f} spent")
    put_everything_back(api)
    api.connect_mock_model(PRICED)
    use_case_id = None
    try:
        result: Json = {"case": case.name, "group": case.group, "needs": case.needs, "try": turn}
        deploy = put_live(api, case)
        use_case_id = deploy["use_case_id"]
        result["live"] = deploy["state"] == "on"
        view: Json = {}
        if result["live"]:
            break_it(api, case)
            view = ran(api, use_case_id)
            result["run"] = view["state"]
            result["approval_refused"] = view.get("approval_refused")
        else:
            result["why_not_live"] = f"{deploy['state']}: {deploy['words']}"
        if view.get("state") == "failed":
            offer: Json = view["fix_offer"] or {}
            result["stop"] = how_it_stopped(api, view["run_id"])
            result["offered"] = bool(offer.get("can"))
            result["why_not"] = offer.get("why_not")
            result["instead"] = offer.get("instead")
            if result["offered"]:
                connect_the_fixer(api, case)
                result |= fixed(api, view["run_id"], use_case_id)
        print(f"\nBROKEN_RUN {json.dumps(result, ensure_ascii=False)}")
    finally:
        put_everything_back(api)
        if use_case_id is not None:
            api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200, 409))
        api.turn_model_off()
