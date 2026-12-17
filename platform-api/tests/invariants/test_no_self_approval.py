"""P4. An Approver never approves their own deploy while the approval switch is on. A deploy is
decided at POST /deploy-approvals/{id}/decisions, a drafted workflow's, a Planner layout's, a
change's and a fix's alike.
Its parties are everyone who described the draft, answered its questions, changed it or pressed
Deploy to live, and each is refused there and told why on the approval page. Someone who isn't an
Approver is refused too, and an Approver who isn't a party decides. With the switch off, no
request is made and the deploy record says approval was off, and who turned it off. A run waiting
for approval refuses its own parties the same way.

DG8 adds the Teams card's Approve and deploy, which must refuse every party too and gets its row
in DECIDES.

From DG7 a write the deploy record doesn't ask an Approver for makes its changes with no request,
so nobody's approval stands behind them. It makes only what its own blocks proposed, never a
change from a block that feeds a write an Approver is asked for, and only from the block n8n's
own record says it runs, and a proposal counts as a block's only when n8n named that block as it
ran, so no approval can be skipped through it (the lead's security reviews).

From DG-ASK an Ask an Approver step in a workflow asks one or two Approvers, one after the other,
as the deploy record of the version that runs names its count, for the block n8n's own record
says runs. Two means two different Approvers, and no party to the run is either of them. From
W11b that holds too for a step with nothing before it that proposes, which asks on each run."""

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import replace
from typing import Any

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import WHY_NOT, waiting_words
from platform_api.builder.place_links import Named
from platform_api.orchestration.approvals import Refusal
from platform_api.orchestration.http import REFUSAL_MESSAGES
from platform_api.orchestration.n8n_calls import (
    NOT_THE_RUNNING_BLOCK,
    AskCall,
    AskStep,
    Deployed,
    GuardedStep,
    NodeCall,
    RecordCall,
    Waiting,
)
from platform_api.orchestration.people_store import People
from platform_api.orchestration.service import Decided, DecisionRefused
from platform_api.shared import N8nExecutionId
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, CAROL, LOCAL_ENV, approval_off
from tests.test_change_refinements import Lab as RefineLab
from tests.test_change_refinements import fixed_change, made_on
from tests.test_drafted_workflows import WORDS, Lab, lab
from tests.test_fix_approval import READ as FIX_READ
from tests.test_fix_approval import FixLab, elsewhere, fix_lab
from tests.test_fix_of_a_change import CHANGE, CHANGE_DRAFT, change_failed_its_test_run
from tests.test_n8n_calls import SAFE_BY_ALICE
from tests.test_n8n_wait import ERIN, resume_url
from tests.test_n8n_write import (
    ASKED_WRITE,
    PROPOSE_A,
    PROPOSE_B,
    READ,
    UNASKED_WRITE,
    Writes,
    running,
    two_writes,
    w,
)
from tests.test_orchestrator import Harness, open_harness, work_leg_to_approval

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab", "lab", "w"]

DECIDES = {
    "/api/v1/deploy-approvals/{approval_id}/decisions": "a deploy to live, a change or a fix: "
    "test_a_party_to_a_deploy_never_approves_it, and a fix of a change: "
    "test_a_party_to_a_fix_of_a_change_never_approves_it",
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
    "/api/v1/home/unanswered/{approval_id}/put-away": "hides a request that already ended from "
    "its asker's own Home, decides nothing",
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
    pytest.param("carol", "carol", described, "alice", id="Alice pressed Deploy to live"),
]
"""Who described the draft, who answered its question, what happened next and who pressed.
Alice is an Operator and an Approver, so each way makes her a party who could otherwise decide."""


@pytest.mark.parametrize(("starter", "answerer", "then", "sender"), PARTIES)
async def test_a_party_to_a_deploy_never_approves_it(
    lab: Lab, starter: str, answerer: str, then: Step, sender: str
):
    r = await lab.call(starter, "POST", "/api/v1/drafted-workflows", {"words": WORDS})
    assert r.status_code == 202, r.text
    await lab.drafted.settle()
    view = await lab.read(r.json()["drafted_id"])
    assert view["question"] == APPROVERS
    view = await lab.answer(view, APPROVERS, answerer, choice=ANY_APPROVER)
    revision = await then(lab, view["drafted_id"], view["revision"])
    sent = await lab.deploy(view["drafted_id"], revision, user=sender)
    assert sent.status_code == 200, sent.text
    approval_id = sent.json()["approval"]["approval_id"]

    page = (await lab.call("alice", "GET", PAGE.format(approval_id))).json()
    her_part = waiting_words(Refusal.OWN_WORK, made=starter == "alice", sent=sender == "alice")
    assert (page["you_can_decide"], page["why_not"]) == (False, her_part), "as her card says"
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


async def made_the_change(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    return {"opened_by": "dave"}


async def pressed_the_change(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    return {"pressed_by": "dave"}


async def asked_for_the_fix(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    return {"asker": "dave"}


async def answered_its_question(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    return {"answerer": "dave"}


async def pressed_the_fix(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    return {"presser": "dave"}


async def owns_the_workflow(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET owner = 'dave' WHERE use_case_id = %s", (use_case_id,)
        )
    return {}


async def wrote_the_version_in_use(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions"
            ' SET also = coalesce(also, \'[]\') || \'[{"by": "dave", "in": "portal"}]\''
            " WHERE use_case_id = %s AND version = 1",
            (use_case_id,),
        )
    return {}


async def published_the_version_in_use(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET published_by = 'dave'"
            " WHERE use_case_id = %s AND version = 1",
            (use_case_id,),
        )
    return {}


async def asked_fix_it_for_me_on_the_change(fix_lab: FixLab, use_case_id: str) -> Mapping[str, str]:
    """Dave's Fix it for me on the change's practice cases made the version it deployed (ADR
    0055, amended 9 Dec 2026)."""
    return {"refined_by": "dave"}


FIX_OF_A_CHANGE_PARTIES: list[Any] = [
    pytest.param(made_the_change, id="Dave made the change"),
    pytest.param(pressed_the_change, id="Dave pressed the change's Deploy to live"),
    pytest.param(asked_fix_it_for_me_on_the_change, id="Dave asked Fix it for me on the change"),
    pytest.param(asked_for_the_fix, id="Dave asked for the fix"),
    pytest.param(answered_its_question, id="Dave answered the fix's question"),
    pytest.param(pressed_the_fix, id="Dave pressed the fix's Deploy to live"),
    pytest.param(owns_the_workflow, id="Dave owns the workflow"),
    pytest.param(wrote_the_version_in_use, id="Dave is an author of the version in use"),
    pytest.param(published_the_version_in_use, id="Dave published the version in use"),
]
"""Each way Dave, an Operator and an Approver, is a party to a fix of a change whose test run
failed, counted on the version in use the change was made from (ADR 0055, amended 6 Dec 2026).
Carol, who is no Approver, plays every other part, and Bob none."""


@pytest.fixture
async def refine_lab(fix_lab: FixLab) -> AsyncIterator[RefineLab]:
    yield made_on(fix_lab)


async def test_who_asked_a_fix_of_a_change_never_approves_it_even_after_it_opened_again(
    refine_lab: RefineLab,
):
    """I15 (ADR 0055, amended 13 Dec 2026). Alice asked Fix it for me on Carol's change, and
    Carol opened it again, which put the fix in her copy, and pressed Done. Dave asked an earlier
    fix the change kept. Both fixes may ride in the candidate, so neither approves its Deploy to
    live, and Bob does."""
    await fixed_change(refine_lab)
    async with refine_lab.fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.change_refinements (fix_id, change_id, digest, asked_by,"
            " started_at, ends_by, refined_digest, refined_key, proposed_at)"
            " VALUES ('fix_dave', %s, 'before', 'dave', %s, %s, 'kept', 'key', %s)",
            (CHANGE, uow.now, uow.now, uow.now),
        )
    reopened = await refine_lab.changes.open(refine_lab.use_case_id, CAROL)
    assert getattr(reopened, "state", None) == "open"
    done = await refine_lab.changes.done(CHANGE, CAROL)
    assert getattr(done, "state", None) in ("read_back", "checked"), done
    await refine_lab.simulations.settle()
    pressed = await refine_lab.changes.deploy(CHANGE, CAROL)
    assert getattr(pressed, "state", None) == "sent", pressed
    await refine_lab.fix_lab.lab.approvals.work_once()
    deploy = await refine_lab.fix_lab.deploys.of_subject(CHANGE)
    assert deploy is not None and deploy.approval_id is not None
    approval_id = str(deploy.approval_id)

    for party in ("alice", "dave"):
        page = await refine_lab.fix_lab.page(approval_id, user=party)
        assert (page["you_can_decide"], page["why_not"]) == (False, WHY_NOT[Refusal.OWN_WORK])
        refused = await refine_lab.fix_lab.decide(approval_id, party)
        assert refused.status_code == 403, f"{party} asked a fix in it"

    decided = await refine_lab.fix_lab.decide(approval_id, "bob")
    assert decided.status_code == 201, decided.text


@pytest.mark.parametrize("dave", FIX_OF_A_CHANGE_PARTIES)
async def test_a_party_to_a_fix_of_a_change_never_approves_it(
    fix_lab: FixLab, dave: Callable[[FixLab, str], Awaitable[Mapping[str, str]]]
):
    """Test 4 of ADR 0055's 6 Dec amendment."""
    use_case_id = await fix_lab.set_up()
    part = await dave(fix_lab, use_case_id)
    await change_failed_its_test_run(
        fix_lab,
        use_case_id,
        opened_by=part.get("opened_by", "carol"),
        pressed_by=part.get("pressed_by", "carol"),
    )
    if (refiner := part.get("refined_by")) is not None:
        async with fix_lab.db.transaction("builder") as uow:
            await uow.conn.execute(
                "INSERT INTO builder.change_refinements (fix_id, change_id, digest, asked_by,"
                " started_at, ends_by, refined_digest, refined_key, proposed_at)"
                " VALUES ('fix_refined', %s, 'before', %s, %s, %s, 'kept', 'key', %s)",
                (CHANGE, refiner, uow.now, uow.now, uow.now),
            )
    answerer = part.get("answerer")
    if answerer is not None:
        fix_lab.records.stopped_at = FIX_READ
    await fix_lab.stop(use_case_id, ran=CHANGE_DRAFT)
    fix_id = (await fix_lab.ask(user=part.get("asker", "carol")))["fix_id"]
    if answerer is None:
        await fix_lab.proven()
        stored = await fix_lab.store()
        assert stored.status_code == 200, stored.text
        assert (await fix_lab.propose(**stored.json())).json() == {"refused": None}
    else:
        moved = elsewhere(fix_lab.stopped(), repository="langchain-ai/other")
        await fix_lab.refused(fix_id, moved)
        typed = "langchain-ai/langgraph-py"
        fix_lab.places.places[("repository", typed)] = Named(typed, typed)
        path = f"/api/v1/fixes/{fix_id}/answers"
        body = {"setting": "repository", "typed": typed}
        answered = await fix_lab.call(answerer, "POST", path, body)
        assert answered.status_code == 200, answered.text
    pressed = await fix_lab.deploy(fix_id, user=part.get("presser", "carol"))
    assert pressed.status_code == 202, pressed.text
    approval_id = pressed.json()["approval_id"]

    page = await fix_lab.page(approval_id, user="dave")
    assert (page["you_can_decide"], page["why_not"]) == (False, WHY_NOT[Refusal.OWN_WORK])
    refused = await fix_lab.decide(approval_id, "dave")
    assert (refused.status_code, refused.json()) == (403, {"detail": WHY_NOT[Refusal.OWN_WORK]})

    decided = await fix_lab.decide(approval_id, "bob")

    assert decided.status_code == 201, decided.text


async def test_with_the_switch_off_no_request_is_made_and_the_record_says_approval_was_off(
    lab: Lab,
):
    assert lab.control is not None and lab.deploys is not None
    await approval_off(lab.control)
    started = await lab.start(user="alice")

    pressed = await lab.deploy(started["drafted_id"], started["revision"], user="alice")
    await lab.work()

    assert (pressed.status_code, pressed.json()["approval"]) == (200, None)
    async with lab.db.connection("orchestration") as conn:
        requests = await (
            await conn.execute(
                "SELECT 1 FROM orchestration.setup_requests WHERE drafted_id = %s",
                (started["drafted_id"],),
            )
        ).fetchall()
    assert requests == [], "no request exists, so nobody decides"
    deploy = await lab.deploys.get(pressed.json()["deploy"]["deploy_id"])
    assert deploy is not None
    assert (deploy.state, deploy.approval, deploy.approved_by, deploy.approval_off_by) == (
        "on",
        "off",
        None,
        "bob",
    )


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


async def test_a_change_an_approver_is_asked_for_is_never_made_by_a_write_with_no_ask(w: Writes):
    two_writes(w)
    w.started("101")
    await w.call("101", READ, "Read release")
    await w.call("101", PROPOSE_A, "Propose A")
    await w.call("101", PROPOSE_B, "Propose B")
    running(w, "101", ASKED_WRITE)

    assert await w.write(node=UNASKED_WRITE) == NOT_THE_RUNNING_BLOCK, "a name n8n isn't running"
    running(w, "101", UNASKED_WRITE)
    await w.write(node=UNASKED_WRITE)

    assert [t.title for t in await w.h.jira.tickets()] == ["B"], "A waits for an Approver"


async def test_a_change_proposed_under_another_block_s_name_is_never_made_with_no_ask(w: Writes):
    two_writes(w)
    w.started("101")
    await w.call("101", READ, "Read release")
    running(w, "101", "Propose A")

    assert await w.call("101", PROPOSE_A, "Propose B") == NOT_THE_RUNNING_BLOCK

    running(w, "101", UNASKED_WRITE)
    await w.write(node=UNASKED_WRITE)
    assert await w.tickets() == []


TWO_APPROVERS = "Ask 2 Approvers"
REMOVE = GuardedStep("Remove from group", "Could change data in Microsoft Entra", None, True)
ASKS_WITH_NOTHING_PROPOSED = [
    pytest.param(AskStep(2, (REMOVE,), after_a_proposal=True), id="n8n's own change after Yes"),
    pytest.param(AskStep(2, ()), id="no proposal before it"),
]
"""The access review's step (tests/golden/n8n/access_review.json), and walk 9's New workflow 8,
whose step has nothing before it that proposes and nothing after it that changes anything."""


@pytest.mark.parametrize("step", ASKS_WITH_NOTHING_PROPOSED)
async def test_a_step_that_asks_two_approvers_needs_two_different_ones_and_never_a_party(
    w: Writes, step: AskStep
):
    """A run that proposed nothing is asked at both steps. Alice owns the workflow and deployed
    it, so the run is her work. Carol is not an Approver."""
    assert step.asks_with_nothing_proposed
    asks = {TWO_APPROVERS: step}
    w.workflows.versions["v1"] = replace(
        SAFE_BY_ALICE, deployed=Deployed("dep_v1", ALICE.user_id, {}, asks=asks)
    )
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    running(w, "101", "Something else")
    forged = NodeCall(N8nExecutionId("101"), TWO_APPROVERS, AskCall(resume_url("101")))
    assert await w.calls.call(forged) == NOT_THE_RUNNING_BLOCK, "n8n must name the step"
    running(w, "101", TWO_APPROVERS)
    asked = await w.call("101", AskCall(resume_url("101")), TWO_APPROVERS)
    assert isinstance(asked, Waiting)

    assert await w.decide(ALICE, step=0) == DecisionRefused(Refusal.OWN_WORK)
    assert await w.decide(CAROL, step=0) == DecisionRefused(Refusal.NOT_AN_APPROVER)
    assert isinstance(await w.decide(BOB, step=0), Decided)
    await w.tick()
    assert w.waits.posts == [], "one Approver is not enough"
    assert await w.decide(ALICE, step=1) == DecisionRefused(Refusal.OWN_WORK)
    assert await w.decide(BOB, step=1) == DecisionRefused(Refusal.DECIDED_EARLIER_STEP)
    assert isinstance(await w.decide(ERIN, step=1), Decided)
    await w.tick()
    assert [body["decision"] for _, body in w.waits.posts] == ["yes"]
