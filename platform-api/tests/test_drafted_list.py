"""Finding a drafted workflow again once the chat is gone (walkthrough of 3 Dec 2026, finding 5):
Workflows lists the drafts someone described that aren't set up yet, and the address their
Sticky Note in n8n links to finds the draft before it is set up, through the routes with the
drafter, n8n and Teams faked."""

import re
from typing import Any, cast

import pytest

from platform_api.orchestration import NoModel
from tests.test_drafted_workflows import Lab, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

LISTED = "/api/v1/drafted-workflows"


async def listed(lab: Lab, user: str, use_case_id: str | None = None) -> list[dict[str, Any]]:
    path = LISTED if use_case_id is None else f"{LISTED}?use_case_id={use_case_id}"
    r = await lab.call(user, "GET", path)
    assert r.status_code == 200, r.text
    return cast(list[dict[str, Any]], r.json()["drafted"])


async def sticky_note_link(lab: Lab, drafted_id: str) -> str:
    """The Portal address the Sticky Note of the newest revision's n8n workflow links to."""
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT document FROM builder.drafted_revisions WHERE drafted_id = %s"
                " ORDER BY revision DESC LIMIT 1",
                (drafted_id,),
            )
        ).fetchone()
    assert row is not None
    [note] = [n for n in row["document"]["nodes"] if n["type"] == "n8n-nodes-base.stickyNote"]
    found = re.search(r"Set up in the Portal: (\S+)", note["parameters"]["content"])
    assert found is not None
    return found.group(1)


async def test_a_draft_not_sent_is_listed_for_whoever_described_it(lab: Lab):
    alice = await lab.start(user="alice")
    carol = await lab.start(user="carol")

    [mine] = await listed(lab, "alice")
    assert mine["drafted_id"] == alice["drafted_id"]
    assert (mine["name"], mine["state"], mine["in_n8n"], mine["sent_at"]) == (
        "Release check",
        "draft",
        False,
        None,
    )
    assert [d["drafted_id"] for d in await listed(lab, "carol")] == [carol["drafted_id"]]
    assert await listed(lab, "bob") == []


async def test_a_sent_draft_stays_listed_until_it_is_set_up(lab: Lab):
    view = await lab.start()
    sent = (await lab.send(view["drafted_id"], view["revision"])).json()

    [waiting] = await listed(lab, "alice")
    assert (waiting["state"], waiting["sent_at"]) == ("waiting", sent["approval"]["sent_at"])

    approval_id = sent["approval"]["approval_id"]
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    r = await lab.call(
        "bob",
        "POST",
        f"/api/v1/deploy-approvals/{approval_id}/decisions",
        {"verdict": "approve", "digest": page["digest"]},
    )
    assert r.status_code == 201, r.text
    await lab.approvals.work_once()

    assert [u["use_case_id"] for u in await lab.use_cases()] == [waiting["use_case_id"]]
    assert await listed(lab, "alice") == []


async def test_a_draft_that_could_not_be_drafted_is_not_listed(lab: Lab):
    lab.drafter.answers = [NoModel()]
    view = await lab.start()

    assert view["state"] == "not_drafted"
    assert await listed(lab, "alice") == []


async def test_the_sticky_note_s_address_finds_the_draft_for_anyone_until_it_is_set_up(lab: Lab):
    view = await lab.start(user="alice")
    link = await sticky_note_link(lab, view["drafted_id"])
    use_case_id = link.removeprefix("https://portal.example/workflows/")

    assert await lab.use_cases() == [], "no workflow has that id until it is set up"
    [found] = await listed(lab, "carol", use_case_id)
    assert (found["drafted_id"], found["use_case_id"]) == (view["drafted_id"], use_case_id)
    assert await listed(lab, "carol", "uc_nothing_here") == []
