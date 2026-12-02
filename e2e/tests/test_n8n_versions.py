"""Versions on the real n8n (ENGINE-PLAN E6): a request waiting when its workflow is deleted ends
cancelled, with nothing written and the workflow gone from n8n. Member is shared with the other
n8n suites: a member signs in to an n8n with their own session."""

import secrets
import urllib.parse
from typing import Any

import httpx
from harness import (
    N8N_OWNER,
    N8N_URL,
    Api,
    approval_requested,
    n8n_answer,
)
from test_n8n_engine import set_up, ticket_count


class Member:
    """A member's n8n account, signed in to n8n's editor with their own session: invited by the
    platform n8n's owner by hand, or through the password link the platform made for them in the
    sandbox n8n (ADR 0058, point 7) at `base_url`. Each step reads back what it changed, because
    n8n's answer to a change is not proof of it."""

    def __init__(
        self, name: str, invited: tuple[str, str] | None = None, base_url: str = N8N_URL
    ) -> None:
        if invited is None:
            email = f"{name}-{secrets.token_hex(4)}@example.com"
            invite = [{"email": email, "role": "global:member"}]
            [made] = N8N_OWNER.call("POST", "/invitations", invite)
            invited = (email, str(made["user"]["inviteAcceptUrl"]))
        self.email, link = invited
        token = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)["token"][0]
        self.password = f"E6-{secrets.token_urlsafe(12)}a1A"
        self.client = httpx.Client(base_url=base_url, timeout=30)
        accept = {
            "token": token,
            "firstName": name,
            "lastName": "Tester",
            "password": self.password,
        }
        n8n_answer(self.client.post("/rest/invitations/accept", json=accept))
        login = {"emailOrLdapLoginId": self.email, "password": self.password}
        n8n_answer(self.client.post("/rest/login", json=login))
        personal = self.call("GET", "/projects/personal")
        assert personal["type"] == "personal", "signed in as the member, in their own space"
        self.project = str(personal["id"])

    def call(self, method: str, path: str, body: object = None) -> Any:
        return n8n_answer(self.client.request(method, f"/rest{path}", json=body))

    def can_open(self, workflow_id: str) -> bool:
        """A member opens only what sits in their own project (P7 Q4: 403 once taken back)."""
        return self.client.get(f"/rest/workflows/{workflow_id}").status_code == 200


def test_an_open_request_survives_a_deleted_workflow_as_cancelled(api: Api, mock_model: None):
    created = set_up(api, "e2e versions deleted while waiting", on=True)
    use_case_id, workflow_id = created["use_case_id"], created["n8n_workflow_id"]
    tickets = ticket_count(api)
    run_id, _ = api.start_run("carol", use_case_id)
    events = api.stream_until("carol", run_id, {"approval_requested"})
    approval_id = approval_requested(events)["approval_id"]
    digest = api.get("bob", f"/api/v1/approvals/{approval_id}")["digest"]

    api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200,))
    ended = api.wait_for_state("carol", run_id, {"expired"})
    assert ended["state"] == "expired"
    said = [e["summary"] for e in api.events_after("carol", run_id) if e["kind"] == "run_expired"]
    assert said == ["Deleted before an answer. Nothing was written."]
    request = api.get("bob", f"/api/v1/approvals/{approval_id}")
    assert "cancelled" in [step["status"] for step in request["steps"]]
    api.post(
        "bob",
        f"/api/v1/approvals/{approval_id}/decisions",
        {"step": 0, "verdict": "approve", "digest": digest},
        expect=(403, 409, 410),
    )
    assert ticket_count(api) == tickets, "nothing was written"
    assert api.poll("n8n to archive and delete the workflow", lambda: _gone(workflow_id))


def _gone(workflow_id: str) -> bool:
    try:
        N8N_OWNER.call("GET", f"/workflows/{workflow_id}")
    except httpx.HTTPStatusError as error:
        return error.response.status_code in (403, 404)
    return False
