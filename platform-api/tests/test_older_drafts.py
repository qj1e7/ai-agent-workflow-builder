"""Drafts saved before #551 name a System key as the platform did then, and n8n writes its own name
over it, so Deploy to live ended with "It changed since Deploy to live was pressed" (#560). A draft
is read with the name n8n holds the key under, so the version an Approver says yes to is still,
byte for byte, the version that goes live."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from platform_api.builder import drafted_workflows
from platform_api.builder.deploys import NOT_AS_PRESSED
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import CHANGED
from platform_api.db import Database
from platform_api.orchestration import named_as_n8n_holds_them, workflow_digest
from tests.test_drafted_layout import SLACK_KEY
from tests.test_drafted_read_back import with_slack
from tests.test_drafted_review import FactsWithSlack
from tests.test_drafted_simulations import Bench, bench
from tests.test_drafted_workflows import Lab, drafted, lab

pytestmark = pytest.mark.anyio

__all__ = ["bench", "lab"]

OLD_NAME = "The platform's Slack key, posts only"
REVISION = "builder.drafted_revisions WHERE drafted_id = %(drafted_id)s AND revision = %(revision)s"
VERSION = "builder.use_case_versions WHERE use_case_id = %(use_case_id)s"


async def stored(db: Database, where: str, row: dict[str, Any]) -> dict[str, Any]:
    async with db.connection("builder") as conn:
        found = await (await conn.execute(f"SELECT document FROM {where}", row)).fetchone()  # type: ignore[arg-type]
    assert found is not None
    return dict(found["document"])


async def store(db: Database, where: str, row: dict[str, Any], document: dict[str, Any]) -> None:
    async with db.transaction("builder") as uow:
        await uow.conn.execute(
            f"UPDATE {where.replace(' WHERE', ' SET document = %(document)s WHERE')}",  # type: ignore[arg-type]
            {**row, "document": json.dumps(document)},
        )


async def stamp(db: Database, view: dict[str, Any], document: dict[str, Any]) -> None:
    """Keeps the revision with the digest of its document, as the platform keeps every one."""
    await store(db, REVISION, view, document)
    async with db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.drafted_revisions SET digest = %s"
            " WHERE drafted_id = %s AND revision = %s",
            (workflow_digest(document), view["drafted_id"], view["revision"]),
        )


def slack_block(document: dict[str, Any]) -> dict[str, Any]:
    [block] = [n for n in document["nodes"] if "slackApi" in (n.get("credentials") or {})]
    return block


def with_the_old_name(document: dict[str, Any]) -> dict[str, Any]:
    slack_block(document)["credentials"]["slackApi"]["name"] = OLD_NAME
    return document


async def new_draft(lab: Lab) -> dict[str, Any]:
    """A draft that posts in Slack, ready to deploy."""
    lab.drafted._facts = FactsWithSlack()  # type: ignore[attr-defined]
    lab.n8n.key_names = {SLACK_KEY: "Slack"}
    lab.drafter.answers = [drafted(with_slack("#support"))]
    view = await lab.start()
    if view["question"] == APPROVERS:
        view = await lab.answer(view, APPROVERS, choice=ANY_APPROVER)
    return await lab.mine(view["drafted_id"])


async def older_draft(lab: Lab) -> dict[str, Any]:
    """The same draft as the platform stored it before #551."""
    view = await new_draft(lab)
    await stamp(lab.db, view, with_the_old_name(await stored(lab.db, REVISION, view)))
    return await lab.mine(view["drafted_id"])


async def pressed(lab: Lab, view: dict[str, Any]) -> str:
    r = await lab.deploy(view["drafted_id"], view["revision"])
    assert r.status_code == 200, r.text
    return r.json()["approval"]["approval_id"]


async def ended(lab: Lab, view: dict[str, Any]) -> tuple[str, str, str | None]:
    after = await lab.read(view["drafted_id"])
    return after["state"], after["deploy"]["state"], after["deploy"]["words"]


async def test_a_draft_saved_with_the_old_key_name_goes_live_as_the_approver_saw_it(lab: Lab):
    view = await older_draft(lab)
    approval_id = await pressed(lab, view)
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()

    assert (await lab.approve(approval_id)).status_code == 201
    await lab.work()

    assert await ended(lab, view) == ("deployed", "on", None)
    [use_case] = await lab.use_cases()
    assert workflow_digest(use_case["document"]) == page["digest"]
    assert len(lab.trials.on) == 1


async def test_a_yes_asked_for_the_old_version_is_never_taken_for_the_new_one(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """A press and its request from before the update name the digest of the old document. The yes
    covers that document alone, and pressing Deploy to live again now works."""
    view = await older_draft(lab)
    with monkeypatch.context() as before_the_update:
        before_the_update.setattr(
            drafted_workflows, "named_as_n8n_holds_them", lambda document: None
        )
        approval_id = await pressed(lab, view)

    assert (await lab.approve(approval_id)).status_code == 201
    await lab.work()

    assert await ended(lab, view) == ("draft", "failed", NOT_AS_PRESSED)
    assert (lab.n8n.saved, lab.trials.on) == ([], [])
    assert (await lab.approve(await pressed(lab, view))).status_code == 201
    await lab.work()
    assert await ended(lab, view) == ("deployed", "on", None)


def other_words(document: dict[str, Any]) -> None:
    slack_block(document)["parameters"]["text"] = "Other words"


def a_name_the_platform_never_gave(document: dict[str, Any]) -> None:
    slack_block(document)["credentials"]["slackApi"]["name"] = "My Slack"


def another_channel(document: dict[str, Any]) -> None:
    slack_block(document)["parameters"]["channelId"]["value"] = "#elsewhere"


def another_key(document: dict[str, Any]) -> None:
    slack_block(document)["credentials"]["slackApi"]["id"] = "wab-s-another"


CHANGES = [other_words, another_channel, a_name_the_platform_never_gave, another_key]


@pytest.mark.parametrize("change", CHANGES)
async def test_anything_else_changed_since_the_press_is_still_refused(
    lab: Lab, change: Callable[[dict[str, Any]], None]
):
    view = await older_draft(lab)
    approval_id = await pressed(lab, view)
    document = await stored(lab.db, REVISION, view)
    change(document)
    await stamp(lab.db, view, document)

    approved = await lab.approve(approval_id)
    await lab.work()

    if change is another_key:
        assert approved.status_code == 403, "the checker stops it before the digest is read"
    else:
        assert await ended(lab, view) == ("draft", "failed", NOT_AS_PRESSED)
    assert (lab.n8n.saved, lab.trials.on) == ([], [])


@pytest.mark.parametrize("change", CHANGES)
async def test_an_old_draft_its_digest_doesn_t_name_is_never_pressed(
    lab: Lab, change: Callable[[dict[str, Any]], None]
):
    view = await older_draft(lab)
    document = await stored(lab.db, REVISION, view)
    change(document)
    await store(lab.db, REVISION, view, document)

    r = await lab.deploy(view["drafted_id"], view["revision"])

    assert r.status_code == 409
    assert lab.channel.posted == []


async def test_what_n8n_keeps_otherwise_than_approved_is_still_refused(lab: Lab):
    view = await older_draft(lab)
    lab.n8n.changes_it = True
    assert (await lab.approve(await pressed(lab, view))).status_code == 201

    await lab.work()

    assert await ended(lab, view) == ("draft", "failed", CHANGED)
    assert lab.trials.on == []


@pytest.mark.parametrize("stored_before", ["the draft", "the draft and its live version"])
async def test_a_live_workflow_s_version_still_finds_the_plan_it_was_set_up_from(
    lab: Lab, stored_before: str
):
    """Fix it for me starts from that plan. n8n held the key under the old name until 12 Dec, so a
    workflow that went live by then holds it in its version too."""
    view = await (older_draft if stored_before == "the draft" else new_draft)(lab)
    assert (await lab.deployed(view))["state"] == "deployed"
    [use_case] = await lab.use_cases()
    if stored_before != "the draft":
        await stamp(lab.db, view, with_the_old_name(await stored(lab.db, REVISION, view)))
        await store(lab.db, VERSION, use_case, with_the_old_name(use_case["document"]))

    found = await lab.drafted.version_plan(use_case["use_case_id"], 1)

    assert found is not None
    assert (found.drafted_id, found.plan.name) == (view["drafted_id"], view["name"])


async def test_an_old_draft_is_tried_on_practice_systems_again_once(bench: Bench):
    """Its result was kept for the old document, as any small change would leave it."""
    bench.drafted._facts = FactsWithSlack()  # type: ignore[attr-defined]
    bench.drafted._drafting.answers = [drafted(with_slack("#support"))]  # type: ignore[attr-defined]
    view = await bench.start()
    await bench.drafted.settle()
    tried = len(bench.driver.versions)
    document = with_the_old_name(await stored(bench.db, REVISION, view))
    await stamp(bench.db, view, document)
    async with bench.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.simulations SET digest = %s", (workflow_digest(document),)
        )

    for _ in range(2):
        await bench.read(view["drafted_id"])
        await bench.drafted.settle()

    assert (await bench.read(view["drafted_id"]))["simulation"]["state"] == "done"
    assert len(bench.driver.versions) == tried + 1


async def test_an_approval_from_before_still_shows_the_practice_result_it_was_asked_with(
    bench: Bench,
):
    bench.drafted._facts = FactsWithSlack()  # type: ignore[attr-defined]
    bench.drafted._drafting.answers = [drafted(with_slack("#support"))]  # type: ignore[attr-defined]
    view = await bench.start()
    await bench.drafted.settle()
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/deploy"
    sent = await bench.call("carol", "POST", path, {"revision": view["revision"]})
    page = f"/api/v1/deploy-approvals/{sent.json()['approval']['approval_id']}"
    asked_with = (await bench.call("bob", "GET", page)).json()
    document = with_the_old_name(await stored(bench.db, REVISION, view))
    await stamp(bench.db, view, document)
    before = {"digest": workflow_digest(document)}
    async with bench.db.transaction("builder") as uow:
        await uow.conn.execute("UPDATE builder.simulations SET digest = %(digest)s", before)
    async with bench.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.setup_requests SET digest = %(digest)s", before
        )

    now = (await bench.call("bob", "GET", page)).json()

    assert asked_with["simulation"]["state"] == "done"
    assert now["simulation"] == asked_with["simulation"]


@pytest.mark.parametrize(
    ("key", "kind", "old", "now"),
    [
        ("wab-slack-send", "slackApi", "The platform's Slack key, posts only", "Slack"),
        ("wab-github-read", "githubApi", "The platform's GitHub key, reads only", "GitHub"),
        ("wab-jira-read", "jiraSoftwareCloudApi", "The platform's Jira key, reads only", "Jira"),
        ("wab-jira-read", "jiraSoftwareServerPatApi", "jiraSoftwareServerPatApi", "Jira"),
    ],
)
def test_each_old_name_is_read_as_the_name_n8n_holds_and_nothing_else_moves(
    key: str, kind: str, old: str, now: str
):
    def document(name: str) -> dict[str, Any]:
        return {
            "name": old,
            "nodes": [
                {
                    "name": old,
                    "parameters": {"text": old},
                    "credentials": {kind: {"id": key, "name": name}},
                },
                {"name": "Other", "credentials": {"pagerDutyApi": {"id": "wab-s-1", "name": old}}},
                {"name": "None"},
            ],
        }

    before = document(old)
    assert named_as_n8n_holds_them(before) == document(now)
    assert before == document(old), "the document it was given is left as it is"
    assert named_as_n8n_holds_them(document(now)) is None
