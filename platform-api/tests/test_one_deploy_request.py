"""One press of Deploy to live makes one request, and a decision on it always counts (ADR 0061,
amended 11 Dec 2026). CI run 48676028303 caught one press making two: the press and
the worker each sent one."""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import psycopg
import pytest

from platform_api.builder.deploys import NO_LONGER_AN_OPERATOR, TELL_NONE, Deploy, Stop, never_live
from platform_api.builder.drafted_workflows import CONNECTED_IT
from platform_api.db import Database, UnitOfWork, json
from platform_api.orchestration import deploy_approvals
from platform_api.orchestration.deploy_approvals import DeployAsk, SetUpRequest
from platform_api.shared import UserId
from tests.conftest import PostgresUrls
from tests.support import (
    BOB,
    FEW_SECONDS,
    NOW,
    PRESSES_AT_ONCE,
    deploy_requests,
    deploys_of,
    pressed_at_once,
    stopped_before_it_was_kept,
)
from tests.test_deploys import record, restarted
from tests.test_drafted_workflows import Lab, lab

__all__ = ["lab"]

pytestmark = pytest.mark.anyio

VERDICTS = {"approve": "on", "decline": "declined"}
"""Bob's decision, and where it takes the deploy."""


async def decide(lab: Lab, approval_id: str, verdict: str) -> None:
    page = await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")
    body = {"verdict": verdict, "digest": page.json()["digest"]}
    if verdict == "decline":
        body["reason"] = "Not needed"
    path = f"/api/v1/deploy-approvals/{approval_id}/decisions"
    decided = await lab.call("bob", "POST", path, body)
    assert decided.status_code == 201, decided.text


def before_the_press_sends(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, happens: Callable[[], Awaitable[None]]
) -> None:
    """Something happens once the press is kept and before it sends its request."""
    assert lab.deploys is not None
    get, once = lab.deploys.get, [happens]

    async def held(deploy_id: str) -> Deploy | None:
        if once:
            await once.pop()()
        return await get(deploy_id)

    monkeypatch.setattr(lab.deploys, "get", held)


class LateWorker:
    """The worker read the press before the press sent its request, and sends its own only once
    let go."""

    def __init__(
        self,
        lab: Lab,
        monkeypatch: pytest.MonkeyPatch,
        works_out: Callable[[DeployAsk], DeployAsk] = lambda ask: ask,
    ) -> None:
        self._reached, self._let_go = asyncio.Event(), asyncio.Event()
        self._round: asyncio.Task[None] | None = None
        self._lab = lab
        ask = lab.drafted.ask

        async def slow(deploy: Deploy) -> DeployAsk | Stop:
            found = await ask(deploy)
            self._reached.set()
            await self._let_go.wait()
            return found if isinstance(found, Stop) else works_out(found)

        monkeypatch.setattr(lab.drafted, "ask", slow)
        before_the_press_sends(lab, monkeypatch, self._start)

    async def _start(self) -> None:
        assert self._lab.deploys is not None
        self._round = asyncio.create_task(self._lab.deploys.work_once())
        await asyncio.wait_for(self._reached.wait(), 10)

    async def goes_on(self) -> None:
        self._let_go.set()
        assert self._round is not None
        await self._round


async def pressed(lab: Lab, view: dict[str, Any]) -> str:
    """Carol's press, and the request it answers with."""
    answer = await lab.deploy(view["drafted_id"], view["revision"], user="carol")
    assert answer.status_code == 200, answer.text
    return answer.json()["approval"]["approval_id"]


async def test_a_press_and_the_worker_at_the_same_moment_make_one_request(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    view = await lab.start(user="alice")
    worker: list[asyncio.Task[None]] = []
    both_looked = asyncio.Event()
    look = deploy_approvals._requests_of  # pyright: ignore[reportPrivateUsage]

    async def looks(uow: UnitOfWork, drafted_id: str, lock: bool = False) -> list[SetUpRequest]:
        found = await look(uow, drafted_id, lock)
        if lock and worker:
            both_looked.set()
        elif lock:
            assert lab.deploys is not None
            worker.append(asyncio.create_task(lab.deploys.work_once()))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(both_looked.wait(), 1)
        return found

    monkeypatch.setattr(deploy_approvals, "_requests_of", looks)

    approval_id = await pressed(lab, view)
    await asyncio.gather(*worker)

    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, None)]
    await decide(lab, approval_id, "approve")
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "on"
    assert await lab.approvals.waiting_for(BOB) == [], "nothing is left for Bob"


@pytest.mark.parametrize("verdict", list(VERDICTS))
async def test_a_worker_late_to_send_makes_no_request_after_the_decision(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, verdict: str
):
    view = await lab.start(user="alice")
    late = LateWorker(lab, monkeypatch)
    approval_id = await pressed(lab, view)
    await decide(lab, approval_id, verdict)

    await late.goes_on()
    await lab.work()

    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, None)]
    deploy = await record(lab, view["drafted_id"])
    assert (deploy.state, deploy.approval_id) == (VERDICTS[verdict], approval_id)
    assert await lab.approvals.waiting_for(BOB) == []


async def test_a_worker_that_works_out_other_parties_never_ends_the_request_the_press_sent(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """As for Deploy to live again, when someone saves a System key between the two."""
    view = await lab.start(user="alice")
    late = LateWorker(
        lab, monkeypatch, lambda ask: replace(ask, parties=ask.parties | {UserId("dave")})
    )
    approval_id = await pressed(lab, view)

    await late.goes_on()

    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, None)]
    deploy = await record(lab, view["drafted_id"])
    assert (deploy.state, deploy.approval_id) == ("waiting", approval_id)
    await decide(lab, approval_id, "approve")
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "on"


@pytest.mark.parametrize("workers", [1, 2])
async def test_a_press_a_restart_cut_off_before_it_sent_is_sent_once(
    lab: Lab, db: Database, monkeypatch: pytest.MonkeyPatch, workers: int
):
    """Two workers run at once while a new release starts and the old one has yet to stop."""

    class Killed(Exception):
        pass

    async def killed(*_: object) -> SetUpRequest:
        raise Killed

    view = await lab.start(user="alice")
    with monkeypatch.context() as cut, pytest.raises(Killed):
        cut.setattr(lab.approvals, "send", killed)
        await lab.deploy(view["drafted_id"], view["revision"], user="carol")
    assert await deploy_requests(lab.db, view["drafted_id"]) == []

    fresh = restarted(lab, db)
    await asyncio.gather(*(fresh.work_once() for _ in range(workers)))
    await fresh.work_once()

    [(approval_id, ended)] = await deploy_requests(lab.db, view["drafted_id"])
    assert ended is None
    await decide(lab, approval_id, "approve")
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "on"


@pytest.mark.parametrize("verdict", list(VERDICTS))
async def test_a_decision_made_before_the_deploy_kept_its_request_counts(
    lab: Lab, db: Database, postgres: PostgresUrls, verdict: str
):
    """The platform stopped between sending the request and keeping it, and Bob decided before
    the worker's first round."""
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    await stopped_before_it_was_kept(lab.db, approval_id)
    await decide(lab, approval_id, verdict)

    restarted(lab, db)
    await lab.work()

    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, None)]
    deploy = await record(lab, view["drafted_id"])
    assert (deploy.state, deploy.approval_id) == (VERDICTS[verdict], approval_id)
    live = 1 if verdict == "approve" else 0
    assert (len(lab.n8n.saved), len(lab.trials.on)) == (live, live), "live once, or never"


async def test_whoever_connected_the_tell_flow_is_a_party_before_the_deploy_kept_its_request(
    lab: Lab, db: Database, postgres: PostgresUrls
):
    """The safety review of this fix. Bob connected the first Tell flow after Carol's press, so he
    never decides it (Fable m2), also while the platform has yet to keep the request it sent."""
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    tell = {
        "system": "Teams",
        "address": TELL_NONE,
        "account": None,
        "first": {
            "mark": "flow:aaaaaaaaaaaaaaaa",
            "end": "a1b2",
            "by": "bob",
            "by_name": "Bob",
            "at": (NOW + timedelta(hours=1)).isoformat(),
        },
    }
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("UPDATE builder.deploys SET systems = %s", (json([tell]),))
    await stopped_before_it_was_kept(lab.db, approval_id)

    async def bob_is_refused() -> None:
        page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
        assert (page["you_can_decide"], page["why_not"]) == (False, CONNECTED_IT)
        refused = await lab.approve(approval_id)
        assert (refused.status_code, refused.json()["detail"]) == (403, CONNECTED_IT)

    await bob_is_refused()
    restarted(lab, db)
    await lab.work()

    assert (await record(lab, view["drafted_id"])).state == "waiting"
    await bob_is_refused()
    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, None)]
    assert lab.n8n.saved == [] and lab.trials.on == []


async def test_a_yes_on_a_press_that_can_t_go_any_more_puts_nothing_live(
    lab: Lab, db: Database, postgres: PostgresUrls
):
    """Bob approved before the deploy kept its request, and Carol stopped being an Operator before
    the worker's first round: the deploy ends and says why."""
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    await stopped_before_it_was_kept(lab.db, approval_id)
    await decide(lab, approval_id, "approve")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("UPDATE orchestration.people SET is_operator = false WHERE id = 'carol'")

    restarted(lab, db)
    await lab.work()

    deploy = await record(lab, view["drafted_id"])
    assert (deploy.state, deploy.words) == ("failed", NO_LONGER_AN_OPERATOR)
    page = (await lab.call("bob", "GET", f"/api/v1/deploy-approvals/{approval_id}")).json()
    said = never_live(NO_LONGER_AN_OPERATOR)
    assert (page["deploy"]["state"], page["deploy"]["words"]) == ("failed", said), "Bob reads why"
    assert await deploy_requests(lab.db, view["drafted_id"]) == [(approval_id, None)]
    assert lab.n8n.saved == [] and lab.trials.on == []


async def test_a_press_the_worker_ended_before_it_sent_makes_no_request(
    lab: Lab, postgres: PostgresUrls, monkeypatch: pytest.MonkeyPatch
):
    view = await lab.start(user="alice")

    async def carol_stops_being_an_operator() -> None:
        with psycopg.connect(postgres.owner, autocommit=True) as conn:
            conn.execute("UPDATE orchestration.people SET is_operator = false WHERE id = 'carol'")
        assert lab.deploys is not None
        await lab.deploys.work_once()

    before_the_press_sends(lab, monkeypatch, carol_stops_being_an_operator)

    await lab.deploy(view["drafted_id"], view["revision"], user="carol")

    assert (await record(lab, view["drafted_id"])).state == "failed"
    assert await deploy_requests(lab.db, view["drafted_id"]) == []


@pytest.mark.parametrize("verdict", list(VERDICTS))
async def test_a_decision_on_a_request_no_deploy_names_puts_nothing_live_and_ends_nothing(
    lab: Lab, postgres: PostgresUrls, verdict: str
):
    """A second request a press made before this was fixed may still wait."""
    view = await lab.start(user="alice")
    approval_id = await pressed(lab, view)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.setup_requests (approval_id, drafted_id, revision, digest,"
            " name, in_short, policy, parties, sent_by, created_at, expires_at)"
            " SELECT 'apr_stray', drafted_id, revision, digest, name, in_short, policy, parties,"
            " sent_by, created_at, expires_at FROM orchestration.setup_requests"
        )

    await decide(lab, "apr_stray", verdict)
    await lab.work()

    deploy = await record(lab, view["drafted_id"])
    assert (deploy.state, deploy.approval_id) == ("waiting", approval_id)
    assert lab.n8n.saved == [] and lab.trials.on == []
    await decide(lab, approval_id, "approve")
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "on"


async def test_presses_at_the_same_moment_are_each_answered_and_make_one_request(lab: Lab):
    """I20: seven presses at the same moment used up the platform's database connections, and
    some failed after 30 seconds."""
    view = await lab.start(user="alice")

    codes = await pressed_at_once(lambda: lab.deploy(view["drafted_id"], view["revision"]))

    assert sorted(codes) == [200] + [409] * (PRESSES_AT_ONCE - 1)
    assert len(await deploy_requests(lab.db, view["drafted_id"])) == 1
    assert await deploys_of(lab.db, view["drafted_id"]) == 1


@pytest.mark.xfail(
    strict=True,
    reason="Known, I20 follow-up: a press takes more builder connections while it holds its lock",
)
async def test_presses_on_different_drafts_at_the_same_moment_are_each_answered(lab: Lab):
    """I20, still open: each press holds its lock's connection and takes up to two more while it
    holds it (its view, `Deploys.press` and the request it sends), so presses on eight drafts at
    once use up the pool between them and wait 30 seconds. The fix does each press's work on the
    connection it holds, which reaches every Deploy to live path and the order #441's single
    request relies on: its deploy is committed before the request is sent."""
    views = [await lab.start(user="alice") for _ in range(PRESSES_AT_ONCE)]

    async def answered(view: dict[str, Any]) -> int | None:
        try:
            press = lab.deploy(view["drafted_id"], view["revision"])
            return (await asyncio.wait_for(press, FEW_SECONDS)).status_code
        except TimeoutError:
            return None

    codes = await asyncio.gather(*(answered(view) for view in views))

    assert codes == [200] * PRESSES_AT_ONCE, f"each press is answered within 5 s: {codes}"
    for view in views:
        assert len(await deploy_requests(lab.db, view["drafted_id"])) == 1
