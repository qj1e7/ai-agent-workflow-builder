"""Build it in the sandbox on the real stack (ADR 0058, point 6), in place of Made in n8n: Erin, an
Operator with n8n access, builds a workflow from nothing in her own space in the sandbox n8n. Done
reads it back as a draft and checks it again, Bob's yes sets it up in the platform's n8n, and its
test run writes nothing. Nobody builds in the platform's own n8n.

It needs a stack whose sandbox n8n has its editor linked (SANDBOX_EDITOR_URL). Neither the default
e2e stack nor E2E_SIMULATION=on links one, so it is skipped there. platform-api's own tests cover
the same flow against a fake sandbox (tests/test_drafted_sandbox.py)."""

import os
import uuid

import pytest
from harness import Api, Json
from test_drafted_workflow import (
    ANY_APPROVER,
    APPROVERS,
    answer,
    drafted_now,
    in_n8n,
    with_n8n_access,
)
from test_n8n_versions import Member

SANDBOX_EDITOR_URL = os.environ.get("SANDBOX_EDITOR_URL", "")

pytestmark = pytest.mark.skipif(
    not SANDBOX_EDITOR_URL,
    reason="needs a stack whose sandbox n8n editor is linked (SANDBOX_EDITOR_URL), which the e2e "
    "harness doesn't start",
)


def sandbox_member(api: Api, name: str) -> tuple[str, Member]:
    """A new Operator with n8n access, signed in to the sandbox n8n through the password link the
    platform shows only to them."""
    person, email = with_n8n_access(api, name)
    mine: Json = api.poll(
        f"the sandbox n8n to make {name}'s account",
        lambda: (m := api.get(person, "/api/v1/me/n8n"))["set_password_url"] and m,
    )
    member = Member(name, (email, mine["set_password_url"]), SANDBOX_EDITOR_URL)
    api.poll(
        f"the sandbox n8n to know {name} set a password",
        lambda: api.get(person, "/api/v1/me/n8n")["can_open"],
    )
    return person, member


def test_a_workflow_built_in_the_sandbox_is_read_back_approved_and_set_up(
    api: Api, mock_model: None
) -> None:
    erin, member = sandbox_member(api, "Erin")
    built = api.post(
        erin,
        "/api/v1/drafted-workflows/in-sandbox",
        expect=(201,),
        headers={"Idempotency-Key": str(uuid.uuid4())},
    ).json()
    drafted_id, copy_id = built["drafted_id"], built["sandbox"]["workflow_id"]
    assert built["in_n8n"]["editor_url"].endswith(f"/workflow/{copy_id}")
    assert member.can_open(copy_id), "it sits in her own space in the sandbox n8n"

    held = member.call("GET", f"/workflows/{copy_id}")
    trigger = next(n for n in held["nodes"] if n["type"] == "n8n-nodes-base.manualTrigger")
    nothing = {
        "id": str(uuid.uuid4()),
        "name": "Nothing to do",
        "type": "n8n-nodes-base.noOp",
        "typeVersion": 1,
        "position": [400, 0],
        "parameters": {},
    }
    to_nothing = {"main": [[{"node": "Nothing to do", "type": "main", "index": 0}]]}
    links = {**held["connections"], trigger["name"]: to_nothing}
    name = f"e2e built in the sandbox {uuid.uuid4().hex[:6]}"
    edited = {
        "name": name,
        "nodes": [*held["nodes"], nothing],
        "connections": links,
        "settings": held["settings"],
        "versionId": held["versionId"],
    }
    member.call("PATCH", f"/workflows/{copy_id}", edited)

    done = f"/api/v1/drafted-workflows/{drafted_id}/n8n/done"
    view = api.post(erin, done, expect=(200,)).json()
    assert (view["revision"], view["made_by"], view["in_n8n"]) == (2, "n8n", None)
    assert not member.can_open(copy_id), "Done took it out of her space, so no edit goes unseen"
    view = drafted_now(api, drafted_id, ("draft",))
    assert view["name"] == name
    if view["question"] == APPROVERS:
        view = answer(api, erin, view, APPROVERS, choice=ANY_APPROVER)
    assert view["can_send"] is True, view["why_not_send"]

    revision = {"revision": view["revision"]}
    sent = api.post(erin, f"/api/v1/drafted-workflows/{drafted_id}/send", revision, expect=(200,))
    approval_id = sent.json()["approval"]["approval_id"]
    page = api.get("bob", f"/api/v1/deploy-approvals/{approval_id}")
    api.post(
        "bob",
        f"/api/v1/deploy-approvals/{approval_id}/decisions",
        {"verdict": "approve", "digest": page["digest"]},
        expect=(201,),
    )
    set_up = drafted_now(api, drafted_id, ("set_up", "failed", "refused"))
    assert set_up["set_up"]["state"] == "set_up", set_up["set_up"]
    use_case_id = set_up["set_up"]["use_case_id"]
    assert in_n8n(use_case_id)["activeVersionId"] is None, "set up as a draft, not published"

    test_run = api.post(
        "carol",
        f"/api/v1/use-cases/{use_case_id}/runs",
        {"test": True},
        expect=(201,),
        headers={"Idempotency-Key": f"t-{use_case_id}"},
    ).json()
    finished = api.wait_for_state("carol", test_run["run_id"], {"succeeded", "failed"})
    assert (finished["state"], finished["written"]) == ("succeeded", []), finished
    api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200,))
