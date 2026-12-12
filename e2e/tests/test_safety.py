import json

from harness import Api, Json, approval_requested, bob_decides, tickets_for
from test_all_blocks import by_hand, first_item, run_by_hand

STALE_DIGEST = "sha256:" + "0" * 64


def test_unknown_dev_user_gets_401(api: Api) -> None:
    api.request("mallory", "GET", "/api/v1/use-cases", expect=(401,))


def test_missing_dev_user_gets_401(api: Api) -> None:
    api.request(None, "GET", "/api/v1/use-cases", expect=(401,))


def test_stale_digest_is_refused_and_the_step_stays_open(api: Api) -> None:
    use_case_id = api.watch_langgraph("alice")
    run_id, _ = api.start_run("alice", use_case_id)
    events = api.stream_until("alice", run_id, {"approval_requested"})
    approval_id = approval_requested(events)["approval_id"]
    view = api.get("bob", f"/api/v1/approvals/{approval_id}")

    stale = api.post(
        "bob",
        f"/api/v1/approvals/{approval_id}/decisions",
        {"step": 0, "verdict": "approve", "digest": STALE_DIGEST},
        expect=(403, 409, 422),
    )
    assert "decision" not in stale.json()

    after = api.get("bob", f"/api/v1/approvals/{approval_id}")
    assert after["steps"][0]["status"] == "open"
    assert api.run_view("alice", run_id)["state"] == "awaiting_approval"
    assert tickets_for(api, run_id) == []

    bob_decides(api, approval_id, "approve", view["digest"])
    api.wait_for_state("alice", run_id, {"succeeded"})
    assert len(tickets_for(api, run_id)) == 1


AS_BOB = {"X-Dev-User": "bob"}
DOOR_CALLS: dict[str, tuple[str, dict[str, str]]] = {
    "Bob at the door": ("http://blocks-api:8001/api/v1/me", AS_BOB),
    "Bob at the door's address, on the people's port": ("http://blocks-api:8000/api/v1/me", AS_BOB),
    "Bob at the door, naming platform-api": (
        "http://blocks-api:8001/api/v1/me",
        {**AS_BOB, "Host": "platform-api:8000"},
    ),
    "Bob by platform-api's own name": ("http://platform-api:8000/api/v1/me", AS_BOB),
    "Our blocks' route, without the node key": (
        "http://blocks-api:8001/internal/v1/n8n/options",
        {},
    ),
    "The practice Jira's API, without its key": (
        "http://blocks-api:8001/practice-jira/rest/api/2/myself",
        {},
    ),
}


def asks(name: str, url: str, headers: dict[str, str], x: int) -> Json:
    """An HTTP Request block that keeps the answer, or the error, as its output."""
    return {
        "id": f"door-{x}",
        "name": name,
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "position": [x, 0],
        "onError": "continueRegularOutput",
        "parameters": {
            "url": url,
            "sendHeaders": bool(headers),
            "headerParameters": {
                "parameters": [{"name": key, "value": value} for key, value in headers.items()]
            },
            "options": {"response": {"response": {"fullResponse": True, "neverError": True}}},
        },
    }


def test_a_block_reaches_platform_api_only_at_n8n_s_door_and_there_only_our_blocks_routes(
    api: Api,
):
    """DG-NET. A block that sends X-Dev-User reaches no person's route: at the door's port, at
    the door's address on any port, or naming platform-api in Host, it gets 404, and by
    platform-api's own name n8n's SSRF protection refuses it. Our blocks' route and the practice
    Jira's API, which n8n's Jira block reads with its key, still answer, here with no key."""
    workflow = by_hand(
        "e2e safety: n8n's door into platform-api",
        *(
            asks(name, url, headers, 220 * (i + 1))
            for i, (name, (url, headers)) in enumerate(DOOR_CALLS.items())
        ),
    )
    execution = run_by_hand(api, workflow, list(DOOR_CALLS)[-1])
    got = {name: first_item(execution, name) for name in DOOR_CALLS}

    assert got["Bob at the door"]["statusCode"] == 404, got
    assert got["Bob at the door's address, on the people's port"]["statusCode"] == 404, got
    assert got["Bob at the door, naming platform-api"]["statusCode"] == 404, got
    refused = got["Bob by platform-api's own name"]
    assert "statusCode" not in refused, got
    assert "Server-Side Request Forgery" in json.dumps(refused), got
    assert got["Our blocks' route, without the node key"]["statusCode"] == 401, got
    assert got["The practice Jira's API, without its key"]["statusCode"] == 401, got
