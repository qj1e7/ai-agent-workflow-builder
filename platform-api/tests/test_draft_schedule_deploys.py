"""A schedule saved on a draft goes into the draft's own version, so Deploy to live sends exactly
what the draft's page shows, the Approver is asked about it, and the live workflow runs on it
(I8, principle 7: one source for the schedule)."""

from typing import Any

import pytest

from platform_api.builder import versions
from platform_api.builder.lifecycle_http import CHANGED_SINCE_OPENED
from platform_api.builder.planner_deploys import CHANGED
from platform_api.builder.versions import run_digest, schedule_of
from platform_api.orchestration.schedule import Schedule
from platform_api.orchestration.schedule_store import ScheduleBook
from platform_api.shared import (
    TEAM_TIME_ZONE,
    ApprovalId,
    Principal,
    Role,
    UseCaseId,
    UserId,
)
from tests.support import RESENT, deploy_requests, stopped_before_it_was_kept
from tests.test_n8n_builder import BODY, N8nLab
from tests.test_n8n_lifecycle import lab, own, version_row

pytestmark = pytest.mark.anyio

__all__ = ["lab", "own"]

DAILY_EIGHT = {"day": "every_day", "at": "08:00"}
CAROL = Principal(UserId("carol"), frozenset({Role.OPERATOR}), "Carol")


async def draft_without_a_time(own: N8nLab) -> str:
    created = await own.create({**BODY, "schedule": None})
    assert created.status_code == 201, created.text
    return created.json()["use_case_id"]


async def view(own: N8nLab, use_case_id: str) -> dict[str, Any]:
    return (await own.lab.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}")).json()


async def test_safety_a_schedule_saved_on_a_draft_is_in_the_version_deploy_to_live_sends(
    own: N8nLab,
):
    use_case_id = await draft_without_a_time(own)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("carol", "PUT", path, {**DAILY_EIGHT, "expected_version": 1})
    assert saved.status_code == 200, saved.text

    first = await version_row(own, use_case_id, 1)
    in_version = schedule_of(first["document"], TEAM_TIME_ZONE.key)
    assert in_version is not None, "the draft's version holds the schedule its page shows"
    assert (in_version.day, in_version.at) == ("every_day", "08:00")
    digest = await own.row(
        "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1",
        use_case_id,
    )
    assert digest is not None and digest["digest"] == run_digest(first["document"])
    shown = (await view(own, use_case_id))["schedule"]
    assert (shown["day"], shown["at"]) == ("every_day", "08:00")

    await own.planner.deployed(use_case_id)

    live = await view(own, use_case_id)
    assert live["state"] == "on"
    assert (live["schedule"]["day"], live["schedule"]["at"]) == ("every_day", "08:00")
    workflow = await own.row(
        "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert workflow is not None
    held = own.n8n.workflows[workflow["n8n_workflow_id"]]
    assert schedule_of(held, TEAM_TIME_ZONE.key) == in_version, "n8n runs it at 8:00"


async def test_a_draft_s_page_shows_the_schedule_its_version_holds(own: N8nLab):
    """One source: a schedule saved only in the Portal's store, as drafts before I8 kept it, is
    not shown as when the draft will run, since Deploy to live would not send it."""
    use_case_id = await draft_without_a_time(own)
    stale = Schedule("every_day", "08:00", TEAM_TIME_ZONE.key)
    await ScheduleBook(own.lab.h.db).save(UseCaseId(use_case_id), stale, CAROL)
    assert (await view(own, use_case_id))["schedule"] is None


async def test_safety_a_schedule_saved_after_the_press_ends_the_request_for_the_old_version(
    own: N8nLab,
):
    """Bob is asked about the version Deploy to live was pressed on. A schedule saved after the
    press changes that version, so his request ends, nothing goes live, and Carol presses again
    to ask about the new one, with its time."""
    use_case_id = await draft_without_a_time(own)
    pressed = await own.planner.press(use_case_id, user="carol")
    assert pressed.status_code == 200, pressed.text
    await own.planner.work()
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("carol", "PUT", path, {**DAILY_EIGHT, "expected_version": 1})
    assert saved.status_code == 200, saved.text

    approved = await own.planner.approve(link.rsplit("/", 1)[1])
    await own.planner.work()

    assert approved.status_code >= 400, "the old request can’t be approved"
    assert (await view(own, use_case_id))["state"] == "draft"
    assert all(held["activeVersionId"] is None for held in own.n8n.workflows.values())
    after = await own.planner.read(use_case_id, user="carol")
    assert after["approval_link"] is None
    assert after["can_deploy"], after["why_not_deploy"]
    again = await own.planner.press(use_case_id, user="carol")
    assert again.status_code == 200, again.text
    assert (await own.planner.read(use_case_id, user="carol"))["approval_link"] != link


async def declined_by_bob(own: N8nLab, use_case_id: str) -> None:
    """Carol presses Deploy to live and Bob declines it: Not needed."""
    pressed = await own.planner.press(use_case_id, user="carol")
    assert pressed.status_code == 200, pressed.text
    await own.planner.work()
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]
    approval_id = link.rsplit("/", 1)[1]
    page = (await own.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    body = {"verdict": "decline", "digest": page["digest"], "reason": "Not needed"}
    path = f"/api/v1/deploy-approvals/{approval_id}/decisions"
    assert (await own.lab.call("bob", "POST", path, body)).status_code == 201
    await own.planner.work()
    declined = (await own.planner.read(use_case_id, user="carol"))["deploy"]
    assert declined is not None and declined["state"] == "declined", "said of its own version"


async def test_a_declined_deploy_s_line_goes_once_a_newer_version_exists(own: N8nLab):
    """Walk, 12 Dec 2026: "An Approver declined it: Not needed. Nothing went live." stayed on a
    draft after Carol made a newer version. A deploy that put nothing live speaks of the version
    it was pressed on, so it says nothing once a newer version is the draft's."""
    use_case_id = await draft_without_a_time(own)
    await declined_by_bob(own, use_case_id)

    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("carol", "PUT", path, {**DAILY_EIGHT, "expected_version": 1})
    assert saved.status_code == 200, saved.text

    after = await own.planner.read(use_case_id, user="carol")
    assert (after["deploy"], after["can_deploy"]) == (None, True)


async def test_a_declined_deploy_s_line_stays_when_a_release_digests_its_version_again(
    own: N8nLab, monkeypatch: pytest.MonkeyPatch
):
    """A release that reads n8n's defaults otherwise digests each stored version again
    (`digest_again`). Nobody changed the draft, so it is still the version Bob declined, and his
    decline still shows."""
    with monkeypatch.context() as earlier_release:
        earlier_release.setattr(versions, "SETTING_FILLS", {})
        use_case_id = await draft_without_a_time(own)
        own.planner.runs.fails = True
        pressed = await own.planner.press(use_case_id, user="carol")
        assert pressed.status_code == 200, pressed.text
        await own.planner.work()
        link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]
        assert (await own.planner.approve(link.rsplit("/", 1)[1])).status_code == 201
        await own.planner.work()
        failed = (await own.planner.read(use_case_id, user="carol"))["deploy"]
        assert failed["state"] == "test_failed", "in n8n now, so the sweep looks at it"
        await declined_by_bob(own, use_case_id)
    digest = "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1"
    before = await own.row(digest, use_case_id)

    assert own.lab.builder.sweep is not None
    await own.lab.builder.sweep.sweep(use_case_id)

    assert await own.row(digest, use_case_id) != before, "this release digests it otherwise"
    after = await own.planner.read(use_case_id, user="carol")
    assert after["deploy"] is not None and after["deploy"]["state"] == "declined"


async def test_a_line_declined_after_a_release_digested_its_version_again_still_shows(
    own: N8nLab, monkeypatch: pytest.MonkeyPatch
):
    """I28: a deploy still on its way when a release worked the digest out again kept the old
    digest after it ended, so Bob's decline hid. It moves with the version now, so the line
    shows."""
    with monkeypatch.context() as earlier_release:
        earlier_release.setattr(versions, "SETTING_FILLS", {})
        use_case_id = await draft_without_a_time(own)
        pressed = await own.planner.press(use_case_id, user="carol")
        assert pressed.status_code == 200, pressed.text
        await own.planner.work()
    async with own.lab.h.db.transaction("builder") as uow:
        assert await versions.digest_again(uow.conn, use_case_id), "it digests otherwise now"
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]
    approval_id = link.rsplit("/", 1)[1]
    page = (await own.lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    body = {"verdict": "decline", "digest": page["digest"], "reason": "Not needed"}
    path = f"/api/v1/deploy-approvals/{approval_id}/decisions"
    assert (await own.lab.call("bob", "POST", path, body)).status_code == 201
    await own.planner.work()

    after = await own.planner.read(use_case_id, user="carol")
    assert after["deploy"] is not None and after["deploy"]["state"] == "declined"


async def deploy_digests(own: N8nLab, use_case_id: str, approval_id: str) -> tuple[Any, ...]:
    """What an approval binds: the deploy's digest, its run digest, its state, and the digest its
    approval request was asked with."""
    deploy = await own.row(
        "SELECT state, digest, run_digest FROM builder.deploys WHERE use_case_id = %s", use_case_id
    )
    assert deploy is not None
    async with own.lab.h.db.connection("orchestration") as conn:
        request = await (
            await conn.execute(
                "SELECT digest FROM orchestration.setup_requests WHERE approval_id = %s",
                (approval_id,),
            )
        ).fetchone()
    assert request is not None
    return deploy["state"], deploy["digest"], request["digest"]


@pytest.mark.parametrize("step", ["waiting", "approved"])
async def test_safety_a_deploy_on_its_way_keeps_its_yes_when_a_release_digests_its_version_again(
    own: N8nLab, monkeypatch: pytest.MonkeyPatch, step: str
):
    """ADR 0061, amended for I28: a release that only works a version's digest out again moves a
    deploy on its way to the new digest, worked out from the same stored document, and its yes
    holds. The request keeps the digest the Approver saw, and the deploy goes live."""
    with monkeypatch.context() as earlier_release:
        earlier_release.setattr(versions, "SETTING_FILLS", {})
        use_case_id = await draft_without_a_time(own)
        pressed = await own.planner.press(use_case_id, user="carol")
        assert pressed.status_code == 200, pressed.text
        await own.planner.work()
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]
    approval_id = link.rsplit("/", 1)[1]
    if step == "approved":
        assert (await own.planner.approve(approval_id)).status_code == 201
        await own.planner.approvals.work_once()
    state, digest, asked = await deploy_digests(own, use_case_id, approval_id)
    assert (state, digest) == (step, asked)
    version = "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1"

    async with own.lab.h.db.transaction("builder") as uow:
        again = await versions.digest_again(uow.conn, use_case_id)

    version_after = await own.row(version, use_case_id)
    assert version_after is not None
    assert again == {asked: version_after["digest"]}, "this release digests it otherwise"
    assert await deploy_digests(own, use_case_id, approval_id) == (
        step,
        version_after["digest"],
        asked,
    ), "the deploy moved to the new digest, and the request kept the one Bob saw"
    if step == "waiting":
        assert (await own.planner.approve(approval_id)).status_code == 201
    await own.planner.work()
    after = await own.planner.read(use_case_id, user="carol")
    assert after["deploy"] is not None and after["deploy"]["state"] == "on", after["deploy"]


async def pressed_before_a_release(own: N8nLab, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    """A draft Carol pressed Deploy to live on under a release that read n8n's defaults
    otherwise, and the approval she asked for."""
    with monkeypatch.context() as earlier_release:
        earlier_release.setattr(versions, "SETTING_FILLS", {})
        use_case_id = await draft_without_a_time(own)
        pressed = await own.planner.press(use_case_id, user="carol")
        assert pressed.status_code == 200, pressed.text
        await own.planner.work()
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]
    return use_case_id, link.rsplit("/", 1)[1]


async def test_safety_a_time_saved_after_a_release_digested_the_draft_again_holds_the_old_yes(
    own: N8nLab, monkeypatch: pytest.MonkeyPatch
):
    """I28 safety review: the version kept its digest before the release after Carol saved a new
    time on the draft in place, so the gate took Bob's yes as one to a document he was never
    asked about. A new document drops the digests it had before, and a yes needs the deploy's
    digest to be the version's now."""
    use_case_id, approval_id = await pressed_before_a_release(own, monkeypatch)
    async with own.lab.h.db.transaction("builder") as uow:
        assert await versions.digest_again(uow.conn, use_case_id), "it digests otherwise now"
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("carol", "PUT", path, {**DAILY_EIGHT, "expected_version": 1})
    assert saved.status_code == 200, saved.text

    state = await own.planner.approvals.get(ApprovalId(approval_id))
    assert state is not None
    gate = own.lab.app.state.planner_deploys.side
    assert await gate.held_now(state) == CHANGED


async def test_safety_a_deploy_moves_with_a_release_only_from_its_version_s_last_digest(
    own: N8nLab, monkeypatch: pytest.MonkeyPatch
):
    """I28 review: a deploy moved to a release's new digest whenever its version held that
    digest now, even when the version never had the deploy's digest. It moves only from the
    digest its own version had last before the release."""
    use_case_id, approval_id = await pressed_before_a_release(own, monkeypatch)
    first = await version_row(own, use_case_id, 1)
    now = run_digest(first["document"])
    async with own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.use_case_versions SELECT * FROM jsonb_populate_record("
            "NULL::builder.use_case_versions, (SELECT to_jsonb(v) || jsonb_build_object("
            "'version', 2, 'digest', %s::text, 'n8n_version_id', NULL)"
            " FROM builder.use_case_versions v WHERE use_case_id = %s AND version = 1))",
            (now, use_case_id),
        )
        await uow.conn.execute(
            "UPDATE builder.deploys SET revision = 2 WHERE use_case_id = %s", (use_case_id,)
        )
    _, pressed, asked = await deploy_digests(own, use_case_id, approval_id)

    async with own.lab.h.db.transaction("builder") as uow:
        assert await versions.digest_again(uow.conn, use_case_id) == {asked: now}

    _, after, _ = await deploy_digests(own, use_case_id, approval_id)
    assert after == pressed, "version 2 never had the pressed digest, so the deploy stays on it"


@pytest.mark.parametrize("live", [False, True], ids=["still a draft", "live since"])
async def test_a_schedule_saved_from_an_old_read_of_a_draft_never_replaces_a_teammate_s(
    own: N8nLab, live: bool
):
    """A draft is version 1 until it is changed live, so the version alone can't say that Carol set
    a time after Alice opened the page. Alice's save names the schedule she read as well."""
    use_case_id = await draft_without_a_time(own)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    read = {"expected_version": 1, "expected_schedule": None}
    friday = {"day": "friday", "at": "17:30"}
    assert (await own.lab.call("carol", "PUT", path, {**friday, **read})).status_code == 200
    if live:
        await own.planner.deployed(use_case_id)
    before = await view(own, use_case_id)

    stale = await own.lab.call("alice", "PUT", path, {**DAILY_EIGHT, **read})

    assert (stale.status_code, stale.json()["detail"]) == (409, CHANGED_SINCE_OPENED)
    after = await view(own, use_case_id)
    assert after == before and after["version"] == 1
    assert (after["schedule"]["day"], after["schedule"]["owner_name"]) == ("friday", "Carol")
    read_again = {"expected_version": 1, "expected_schedule": friday}
    saved = await own.lab.call("alice", "PUT", path, {**DAILY_EIGHT, **read_again})
    assert saved.status_code == 200, saved.text
    assert saved.json()["schedule"]["day"] == "every_day"


async def test_a_refused_save_on_a_draft_leaves_the_request_that_waits(own: N8nLab):
    use_case_id = await draft_without_a_time(own)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("carol", "PUT", path, {**DAILY_EIGHT, "expected_version": 1})
    assert saved.status_code == 200, saved.text
    assert (await own.planner.press(use_case_id, user="carol")).status_code == 200
    await own.planner.work()
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]

    monday = {"day": "monday", "at": "09:00", "expected_version": 1, "expected_schedule": None}
    stale = await own.lab.call("alice", "PUT", path, monday)

    assert stale.status_code == 409, stale.text
    assert (await own.planner.read(use_case_id, user="carol"))["approval_link"] == link
    assert (await own.planner.approve(link.rsplit("/", 1)[1])).status_code == 201


async def test_saving_the_same_schedule_keeps_the_request_that_waits(own: N8nLab):
    use_case_id = await draft_without_a_time(own)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {**DAILY_EIGHT, "expected_version": 1}
    assert (await own.lab.call("carol", "PUT", path, body)).status_code == 200
    assert (await own.planner.press(use_case_id, user="carol")).status_code == 200
    await own.planner.work()
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]

    assert (await own.lab.call("carol", "PUT", path, body)).status_code == 200

    assert (await own.planner.read(use_case_id, user="carol"))["approval_link"] == link
    assert (await own.planner.approve(link.rsplit("/", 1)[1])).status_code == 201


async def test_safety_whoever_saved_the_time_on_a_draft_can_t_approve_its_deploy(own: N8nLab):
    """The time is part of what goes live, so the person who set it is a party to the deploy,
    beside the owner and the presser: nobody approves their own work."""
    created = await own.lab.call(
        "carol", "POST", "/api/v1/agent-use-cases", {**BODY, "schedule": None}
    )
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await own.lab.call("alice", "PUT", path, {**DAILY_EIGHT, "expected_version": 1})
    assert saved.status_code == 200, saved.text
    assert (await own.planner.press(use_case_id, user="carol")).status_code == 200
    await own.planner.work()
    approval_id = (await own.planner.read(use_case_id, user="carol"))["approval_link"].rsplit(
        "/", 1
    )[1]

    assert (await own.planner.approve(approval_id, user="alice")).status_code == 403
    assert (await own.planner.approve(approval_id, user="bob")).status_code == 201


async def test_a_time_saved_on_a_draft_is_tried_on_practice_systems_again(
    own: N8nLab, monkeypatch: pytest.MonkeyPatch
):
    """Practice results belong to one version's digest, so a draft whose time changed is tried
    again, as any version the platform lays out again is (ADR 0054)."""
    use_case_id = await draft_without_a_time(own)
    claimed: list[str] = []
    simulations = own.lab.builder.simulations

    async def claim(conn: Any, use_case: str, now: Any) -> None:
        claimed.append(use_case)

    monkeypatch.setattr(simulations, "claim", claim)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {**DAILY_EIGHT, "expected_version": 1}
    assert (await own.lab.call("carol", "PUT", path, body)).status_code == 200
    assert claimed == [use_case_id]
    assert (await own.lab.call("carol", "PUT", path, body)).status_code == 200
    assert claimed == [use_case_id], "the same time again changes nothing to try"


@pytest.mark.parametrize("decided", RESENT)
async def test_a_layout_s_deploy_cut_off_after_its_send_goes_live_on_its_one_request(
    own: N8nLab, decided: str
):
    use_case_id = await draft_without_a_time(own)
    assert (await own.planner.press(use_case_id, user="carol")).status_code == 200
    link = (await own.planner.read(use_case_id, user="carol"))["approval_link"]
    approval_id = link.rsplit("/", 1)[1]
    await stopped_before_it_was_kept(own.lab.h.db, approval_id)
    if decided == "after the resend":
        await own.planner.work()

    assert (await own.planner.approve(approval_id)).status_code == 201
    await own.planner.work()

    assert await deploy_requests(own.lab.h.db, use_case_id) == [(approval_id, None)]
    deploy = await own.planner.deploys.of_subject(use_case_id)
    assert deploy is not None
    assert (deploy.state, deploy.approval_id, deploy.approved_by) == ("on", approval_id, "bob")
