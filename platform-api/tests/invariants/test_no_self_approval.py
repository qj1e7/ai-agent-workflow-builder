"""P4. An Approver never approves their own work. Today a deploy is a set-up approval, decided at
POST /deploy-approvals/{id}/decisions, which also decides changes and fixes. Its parties are
everyone who described the draft, answered its questions, changed it or sent it, and each is
refused there and told why on the approval page. Someone who isn't an Approver is refused too,
and an Approver who isn't a party decides. A run waiting for approval refuses its own parties the
same way.

DG4 renames the route to deploy approvals and adds the switch: with it off, no request is made
and the deploy record says approval was off. DG8 adds the Teams card's Approve and deploy, which
must refuse every party too and gets its row in DECIDES."""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import WHY_NOT
from platform_api.orchestration.approvals import Refusal
from platform_api.orchestration.http import REFUSAL_MESSAGES
from platform_api.orchestration.people_store import People
from tests.conftest import PostgresUrls
from tests.support import ALICE, LOCAL_ENV
from tests.test_drafted_workflows import WORDS, Lab, lab
from tests.test_orchestrator import Harness, open_harness, work_leg_to_approval

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

DECIDES = {
    "/api/v1/deploy-approvals/{approval_id}/decisions": "a set-up, a change or a fix going live, "
    "today's deploy: test_a_party_to_a_set_up_never_approves_it",
    "/api/v1/approvals/{approval_id}/decisions": "a run waiting for approval: "
    "test_a_party_to_a_run_never_approves_it",
    "/api/v1/approvals/{approval_id}/questions": "asks about a run's approval, decides nothing",
    "/api/v1/approvals/{approval_id}/questions/{question_id}/answer": "answers that question, "
    "decides nothing",
    "/api/v1/confirmations/{confirmation_id}/decisions": "a change to People or the model's "
    "address, which the person who asked can't confirm (tests/test_people_http.py)",
    "/api/v1/settings/model/address-decision": "the model's address, the same confirmation",
    "/api/v1/people/{person_id}/approver": "asks to make someone an Approver, which another "
    "Approver confirms",
}
"""Every route that may decide an approval, and what it decides. A new one fails the check until
it has a row here, and one that decides a deploy also refuses every party."""

DECIDE = "/api/v1/deploy-approvals/{}/decisions"
PAGE = "/api/v1/deploy-approvals/{}"


def test_every_route_that_may_decide_an_approval_is_listed():
    paths = create_app(LOCAL_ENV).openapi()["paths"]
    deciding = {
        path
        for path, operations in paths.items()
        if "post" in operations and ("decision" in path or "approv" in path)
    }
    assert deciding == set(DECIDES)


async def described(lab: Lab, drafted_id: str, revision: int) -> int:
    return revision


async def changed_by_alice(lab: Lab, drafted_id: str, revision: int) -> int:
    path = f"/api/v1/drafted-workflows/{drafted_id}/changes"
    r = await lab.call(
        "alice", "POST", path, {"words": "post at 10:00 instead", "revision": revision}
    )
    assert r.status_code == 202, r.text
    await lab.drafted.settle()
    return (await lab.read(drafted_id))["revision"]


Step = Callable[[Lab, str, int], Awaitable[int]]

PARTIES: list[Any] = [
    pytest.param("alice", "carol", described, "carol", id="Alice described it"),
    pytest.param("carol", "alice", described, "carol", id="Alice answered its question"),
    pytest.param("carol", "carol", changed_by_alice, "carol", id="Alice changed it"),
    pytest.param("carol", "carol", described, "alice", id="Alice sent it"),
]
"""Who described the draft, who answered its question, what happened next and who sent it.
Alice is an Operator and an Approver, so each way makes her a party who could otherwise decide."""


@pytest.mark.parametrize(("starter", "answerer", "then", "sender"), PARTIES)
async def test_a_party_to_a_set_up_never_approves_it(
    lab: Lab, starter: str, answerer: str, then: Step, sender: str
):
    r = await lab.call(starter, "POST", "/api/v1/drafted-workflows", {"words": WORDS})
    assert r.status_code == 202, r.text
    await lab.drafted.settle()
    view = await lab.read(r.json()["drafted_id"])
    assert view["question"] == APPROVERS
    view = await lab.answer(view, APPROVERS, answerer, choice=ANY_APPROVER)
    revision = await then(lab, view["drafted_id"], view["revision"])
    sent = await lab.send(view["drafted_id"], revision, user=sender)
    assert sent.status_code == 200, sent.text
    approval_id = sent.json()["approval"]["approval_id"]

    page = (await lab.call("alice", "GET", PAGE.format(approval_id))).json()
    assert (page["you_can_decide"], page["why_not"]) == (False, WHY_NOT[Refusal.OWN_WORK])
    approve = {"verdict": "approve", "digest": page["digest"]}
    refused = await lab.call("alice", "POST", DECIDE.format(approval_id), approve)
    assert (refused.status_code, refused.json()) == (403, {"detail": WHY_NOT[Refusal.OWN_WORK]})
    declined = await lab.call(
        "alice",
        "POST",
        DECIDE.format(approval_id),
        {**approve, "verdict": "decline", "reason": "Not needed"},
    )
    assert declined.status_code == 403, "a party may not decline it either"
    not_an_approver = await lab.call("carol", "POST", DECIDE.format(approval_id), approve)
    assert (not_an_approver.status_code, not_an_approver.json()) == (
        403,
        {"detail": WHY_NOT[Refusal.NOT_AN_APPROVER]},
    )

    decided = await lab.call("bob", "POST", DECIDE.format(approval_id), approve)

    assert decided.status_code == 201, decided.text
    async with lab.db.connection("orchestration") as conn:
        rows = await (
            await conn.execute(
                "SELECT by FROM orchestration.setup_decisions WHERE approval_id = %s",
                (approval_id,),
            )
        ).fetchall()
    assert [row["by"] for row in rows] == ["bob"], "only Bob's decision is recorded"


@pytest.fixture
async def runs(postgres: PostgresUrls) -> AsyncIterator[tuple[Harness, httpx.AsyncClient]]:
    async with open_harness(postgres) as h:
        people = People(h.db)
        assert await people.seed_dev(DEV_PEOPLE)
        app = create_app(LOCAL_ENV)
        app.state.people = people
        app.state.orchestrator = h.orchestrator
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield h, client


async def test_a_party_to_a_run_never_approves_it(runs: tuple[Harness, httpx.AsyncClient]):
    h, client = runs
    _, _, approval_id = await work_leg_to_approval(h, by=ALICE)
    path = f"/api/v1/approvals/{approval_id}"

    async def decide(user: str, digest: str) -> httpx.Response:
        body = {"step": 0, "verdict": "approve", "digest": digest}
        return await client.post(f"{path}/decisions", headers={"X-Dev-User": user}, json=body)

    page = (await client.get(path, headers={"X-Dev-User": "alice"})).json()
    assert (page["you_can_decide"], page["why_not"]) == (False, "own_work")
    refused = await decide("alice", page["digest"])
    assert (refused.status_code, refused.json()["message"]) == (
        403,
        REFUSAL_MESSAGES[Refusal.OWN_WORK],
    )
    assert (await decide("carol", page["digest"])).status_code == 403

    decided = await decide("bob", page["digest"])

    assert (decided.status_code, decided.json()["decision"]["by"]) == (201, "bob")
