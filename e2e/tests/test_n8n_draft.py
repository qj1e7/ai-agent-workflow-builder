"""A new workflow is laid out as an n8n workflow of its own with an Ask an Approver step before the
write, which the safety checker graded safe (ENGINE-PLAN 2.5, E4). The platform's n8n holds
nothing of it until Deploy to live moves it there (ADR 0061)."""

import os

from harness import N8N_OWNER, Api, Json

N8N_URL = os.environ.get("N8N_BASE_URL", "http://n8n:5678")
PLANTED = {"GitHub repository": "acme/planted", "Jira project": "MOCK"}
SKETCH_LOG = [
    "Adding blocks in n8n…",
    "The blocks fit together.",
    "Safety checker is checking the write…",
    "I added an approval step. Before each ticket is made, an Approver must approve it in the "
    "Portal.",
    "Ready to deploy to live.",
]


def held_in_n8n(workflow_id: str) -> Json:
    """The draft as n8n holds it."""
    return N8N_OWNER.call("GET", f"/workflows/{workflow_id}")


def into(document: Json, target: str) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    connections: dict[str, Json] = document["connections"]
    for source, outputs in connections.items():
        exits: list[list[Json] | None] = outputs["main"]
        for index, targets in enumerate(exits):
            found.extend((source, index) for edge in targets or [] if edge["node"] == target)
    return found


def test_set_up_keeps_a_layout_that_only_deploy_to_live_puts_in_n8n(
    api: Api, mock_model: None
) -> None:
    """Deploy to live tries it first, and its agent asks the model, so the model is connected."""
    body: Json = {
        "name": "e2e release check in n8n",
        "instruction": "Check acme/planted for new releases.",
        "agents": [{"card_id": "crd_version_checker", "values": PLANTED}],
        "schedule": {"day": "every_day", "at": "08:00"},
    }
    created = api.post("alice", "/api/v1/agent-use-cases", body, expect=(201,)).json()
    assert created["grade"] == "can_run"
    assert [line["text"] for line in created["build_log"]] == SKETCH_LOG
    assert [step["kept"] for step in created["approval_steps"]] == [True]
    use_case_id = created["use_case_id"]
    api.in_n8n(use_case_id, expect=(404,))

    api.deploy("alice", use_case_id)

    workflow_id = api.in_n8n(use_case_id)["workflow_id"]
    held = held_in_n8n(workflow_id)
    assert held["activeVersionId"] is not None, "Deploy to live published it"
    types = {node["name"]: node["type"] for node in held["nodes"]}
    [ask] = [node["name"] for node in held["nodes"] if node["type"] == "CUSTOM.wabAskForYes"]
    assert types["Create ticket"] == "CUSTOM.wabMakeApprovedChanges"
    assert into(held, "Create ticket") == [(ask, 1)], "only the Yes exit writes"
    assert held["settings"]["timezone"] == "Asia/Singapore"
    assert held["settings"]["saveExecutionProgress"] is True

    view = api.get("alice", f"/api/v1/use-cases/{use_case_id}")
    assert view["state"] == "on"
    assert [b["name"] for b in view["blocks"]] == [b["name"] for b in created["blocks"]]
    api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200,))
