"""The presses of Deploy to live nobody answered, as Home tells whoever pressed (ADR 0076, build
step 2). Carol makes and sends each draft here, unless a test says otherwise."""

from datetime import timedelta
from typing import Any

import pytest

from platform_api.shared import ApprovalId, UserId
from tests.test_deploys import record
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import Lab, drafted, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

CAROL = UserId("carol")
ALICE = UserId("alice")


async def unanswered(lab: Lab, user: str = "carol") -> tuple[dict[str, Any], ApprovalId]:
    """A draft this person sent, whose request then ended with no answer."""
    lab.drafter.answers = [drafted(release_check())]
    view = await lab.start(user="carol")
    pressed = await lab.deploy(view["drafted_id"], view["revision"], user=user)
    assert pressed.status_code == 200, pressed.text
    return view, await expires(lab, view)


async def expires(lab: Lab, view: dict[str, Any]) -> ApprovalId:
    """The draft's waiting request, once it ended with no answer."""
    approval_id = (await record(lab, view["drafted_id"])).approval_id
    assert approval_id is not None
    request = await lab.approvals.get(approval_id)
    assert request is not None and request.request.expires_at is not None
    await lab.approvals.work_once(request.request.expires_at + timedelta(seconds=1))
    await lab.work()
    ended = await record(lab, view["drafted_id"])
    assert (ended.state, lab.n8n.saved) == ("expired", []), "nobody's silence puts it live"
    return approval_id


async def told(lab: Lab, person: UserId) -> list[ApprovalId]:
    assert lab.deploys is not None
    return list(await lab.deploys.unanswered(person))


async def test_whoever_pressed_is_told_and_nobody_else(lab: Lab):
    """Alice pressed Deploy to live on Carol's draft, so it is Alice who asked."""
    view, approval_id = await unanswered(lab, user="alice")

    assert lab.deploys is not None
    use_case_id = (await record(lab, view["drafted_id"])).use_case_id
    assert await lab.deploys.unanswered(ALICE) == {approval_id: use_case_id}
    assert await told(lab, CAROL) == []


async def test_one_still_waiting_is_not_unanswered(lab: Lab):
    lab.drafter.answers = [drafted(release_check())]
    view = await lab.start(user="carol")
    assert (await lab.deploy(view["drafted_id"], view["revision"])).status_code == 200
    await lab.work()

    assert await told(lab, CAROL) == []


async def test_it_goes_once_deploy_to_live_is_pressed_again_and_only_the_newest_stays(lab: Lab):
    view, first = await unanswered(lab)
    assert await told(lab, CAROL) == [first]

    again = await lab.deploy(view["drafted_id"], view["revision"])
    assert again.status_code == 200, again.text
    assert await told(lab, CAROL) == []

    second = await expires(lab, view)
    assert second != first
    assert await told(lab, CAROL) == [second]


async def test_it_goes_when_someone_else_sends_the_same_draft(lab: Lab):
    view, _ = await unanswered(lab)

    assert (await lab.deploy(view["drafted_id"], view["revision"], "alice")).status_code == 200

    assert await told(lab, CAROL) == []


async def test_it_goes_with_its_discarded_draft(lab: Lab):
    view, _ = await unanswered(lab)

    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/discard"
    gone = await lab.call("carol", "POST", path, {"revision": view["revision"]})

    assert gone.status_code == 200, gone.text
    assert await told(lab, CAROL) == []
