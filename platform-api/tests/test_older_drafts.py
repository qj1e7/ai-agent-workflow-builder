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
from platform_api.orchestration import (
    KEYS,
    made_key,
    named_as_n8n_holds_them,
    workflow_digest,
)
from platform_api.orchestration.n8n_credentials import key_id
from tests.test_drafted_layout import SLACK_KEY
from tests.test_drafted_read_back import with_slack
from tests.test_drafted_review import FactsWithSlack
from tests.test_drafted_simulations import Bench, bench
from tests.test_drafted_workflows import Facts, Lab, drafted, lab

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


async def new_draft(lab: Lab, key: str = SLACK_KEY) -> dict[str, Any]:
    """A draft that posts in Slack, ready to deploy."""
    lab.drafted._facts = Facts(keys={key: made_key("slack", "slackApi", True)})  # type: ignore[attr-defined]
    lab.n8n.key_names = {key: "Slack"}
    lab.drafter.answers = [drafted(with_slack("#support"))]
    view = await lab.start()
    if view["question"] == APPROVERS:
        view = await lab.answer(view, APPROVERS, choice=ANY_APPROVER)
    return await lab.mine(view["drafted_id"])


async def older_draft(lab: Lab, key: str = SLACK_KEY) -> dict[str, Any]:
    """The same draft as the platform stored it before #551."""
    view = await new_draft(lab, key)
    await stamp(lab.db, view, with_the_old_name(await stored(lab.db, REVISION, view)))
    return await lab.mine(view["drafted_id"])


async def pressed(lab: Lab, view: dict[str, Any]) -> str:
    r = await lab.deploy(view["drafted_id"], view["revision"])
    assert r.status_code == 200, r.text
    return r.json()["approval"]["approval_id"]


async def ended(lab: Lab, view: dict[str, Any]) -> tuple[str, str, str | None]:
    after = await lab.read(view["drafted_id"])
    return after["state"], after["deploy"]["state"], after["deploy"]["words"]


@pytest.mark.parametrize("key", [SLACK_KEY, key_id()], ids=["from Key Vault", "from Settings"])
async def test_a_draft_saved_with_the_old_key_name_goes_live_as_the_approver_saw_it(
    lab: Lab, key: str
):
    view = await older_draft(lab, key)
    approval_id = await pressed(lab, view)
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()

    assert (await lab.approve(approval_id)).status_code == 201
    await lab.work()

    assert await ended(lab, view) == ("deployed", "on", None)
    [use_case] = await lab.use_cases()
    assert workflow_digest(use_case["document"]) == page["digest"]
    assert slack_block(use_case["document"])["credentials"] == {
        "slackApi": {"id": key, "name": "Slack"}
    }
    assert len(lab.trials.on) == 1


async def test_a_yes_asked_for_the_old_version_is_never_taken_for_the_new_one(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """A press and its request from before the update name the digest of the old document. The yes
    covers that document alone, and pressing Deploy to live again now works."""
    view = await older_draft(lab)
    with monkeypatch.context() as before_the_update:
        before_the_update.setattr(drafted_workflows, "named_as_n8n_holds_them", dict)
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
    slack_block(document)["credentials"]["slackApi"]["id"] = "wab-s-0123456789"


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


OF_JIRA, OF_GITHUB = "The platform's Jira key, reads only", "The platform's GitHub key, reads only"
PAT = "jiraSoftwareServerPatApi"


def naming(kind: str, key: object) -> dict[str, Any]:
    """A workflow where the words of each old name stand everywhere a block may hold them."""
    words = {"slack": OLD_NAME, "jira": OF_JIRA, "pat": PAT}
    return {
        "name": OLD_NAME,
        "nodes": [
            {"name": OLD_NAME, "parameters": words, "credentials": {kind: key}},
            {"name": "Other", "credentials": {"pagerDutyApi": {"id": "wab-s-1", "name": PAT}}},
            {"name": "None"},
        ],
    }


@pytest.mark.parametrize("settings_key", [False, True], ids=["from Key Vault", "from Settings"])
@pytest.mark.parametrize(
    ("key", "kind", "old", "now"),
    [
        (KEYS["slack"].id, "slackApi", OLD_NAME, "Slack"),
        (KEYS["github"].id, "githubApi", OF_GITHUB, "GitHub"),
        (KEYS["jira"].id, "jiraSoftwareCloudApi", OF_JIRA, "Jira"),
        (KEYS["jira"].id, PAT, OF_JIRA, "Jira"),
        (KEYS["jira"].id, PAT, PAT, "Jira"),
    ],
)
def test_each_old_name_is_read_as_the_name_n8n_holds_and_nothing_else_moves(
    key: str, kind: str, old: str, now: str, settings_key: bool
):
    key = key_id() if settings_key else key
    before = naming(kind, {"id": key, "name": old})
    after = naming(kind, {"id": key, "name": now})
    assert named_as_n8n_holds_them(before) == after
    assert before == naming(kind, {"id": key, "name": old}), "what it was given is left as it is"
    assert named_as_n8n_holds_them(after) == after


@pytest.mark.parametrize(
    ("key", "kind", "name"),
    [
        ("member-slack-key", "slackApi", OLD_NAME),
        ("wab-t-0123456789", "slackApi", OLD_NAME),
        ("wab-s-01234567890", "slackApi", OLD_NAME),
        (None, "slackApi", OLD_NAME),
        (SLACK_KEY, "slackOAuth2Api", OLD_NAME),
        (SLACK_KEY, "githubApi", OLD_NAME),
        (SLACK_KEY, "slackApi", "My Slack"),
        (SLACK_KEY, "slackApi", f"{OLD_NAME} "),
        (SLACK_KEY, "slackApi", OF_JIRA),
        (SLACK_KEY, "slackApi", "slackApi"),
    ],
)
def test_safety_another_id_type_or_name_is_left_as_it_is(key: object, kind: str, name: str):
    document = naming(kind, {"id": key, "name": name})
    assert named_as_n8n_holds_them(document) == document


@pytest.mark.parametrize("document", [{}, {"nodes": None}, {"nodes": [None, {"credentials": 1}]}])
def test_a_document_it_can_t_read_is_left_as_it_is(document: dict[str, Any]):
    assert named_as_n8n_holds_them(document) == document
    assert named_as_n8n_holds_them(naming("slackApi", "Slack")) == naming("slackApi", "Slack")
