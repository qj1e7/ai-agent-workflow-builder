"""callback.check against trunk's real SetUpApprovals.decide over the throwaway Postgres
(DG-S3). A set-up approval stands in for DG4's deploy request: the same gate decides both.

The ticket store here is callback.MemoryTickets, an in-memory dict, not a table.

Run from platform-api:
PYTHONPATH=. uv run pytest <this file> -q -s -p no:cacheprovider
"""

import math
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from callback import (
    FLOW_KEY_HEADER,
    GateAnswer,
    MemoryTickets,
    Standing,
    check,
    issue_ticket,
)
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from tests.conftest import *  # noqa: F403
from tests.test_drafted_workflows import Lab, lab  # noqa: F401

from platform_api.orchestration.approvals import AlreadyRecorded, Recorded, Refused, Verdict
from platform_api.orchestration.people import Person
from platform_api.orchestration.people_store import PeopleStore
from platform_api.orchestration.setup_approvals import Decided, DecisionRefused, NoSuchRequest
from platform_api.shared import ApprovalId, Digest, Principal

pytestmark = pytest.mark.anyio

FLOW_KEY = "lab-flow-key"
TENANT = "t-lab"
ROUTE = "/prototype/teams/decisions"
OIDS = {"alice": "a-oid", "bob": "b-oid", "carol": "c-oid"}
PERF_PAIRS = 20
PERF_OUT = Path(__file__).resolve().parent.parent / "raw" / "perf-lab.txt"


def decisions_router(env: Lab, tickets: MemoryTickets) -> APIRouter:
    """The prototype route DG8 would build: the flow's callback, checked, then the gate."""
    store = PeopleStore()

    class LabPeople:
        async def by_oid(self, oid: str) -> Person | None:
            async with env.db.transaction("orchestration") as uow:
                return await store.by_oid(uow, oid)

        async def unbound_by_email(self, email: str) -> Person | None:
            async with env.db.transaction("orchestration") as uow:
                people = await store.all(uow)
            return next(
                (
                    p
                    for p in people
                    if p.on_list and p.entra_oid is None and p.email.lower() == email.lower()
                ),
                None,
            )

    async def decide(
        approval_id: ApprovalId, principal: Principal, digest: Digest, now: datetime
    ) -> GateAnswer:
        match await env.approvals.decide(approval_id, principal, Verdict.APPROVE, digest, None):
            case Decided(decision=decision, repeated=False):
                return Recorded(decision)
            case Decided(decision=decision):
                return AlreadyRecorded(decision)
            case DecisionRefused(reason):
                return Refused(reason)
            case NoSuchRequest():
                return None

    async def stand(approval_id: ApprovalId) -> Standing | None:
        state = await env.approvals.get(approval_id)
        if state is None:
            return None
        return Standing(state.status, state.request.expires_at, state.names)

    router = APIRouter()

    @router.post(ROUTE)
    async def decisions(request: Request) -> JSONResponse:
        checked = await check(
            request.headers.get(FLOW_KEY_HEADER),
            await request.json(),
            expected_flow_key=FLOW_KEY,
            tenant_id=TENANT,
            people=LabPeople(),
            tickets=tickets,
            decide=decide,
            stand=stand,
            now=datetime.now(UTC),
        )
        return JSONResponse(checked.as_json(), checked.status)

    return router


@dataclass
class Teams:
    lab: Lab
    tickets: MemoryTickets

    async def waiting(self) -> tuple[ApprovalId, str]:
        """A fresh set-up approval for Alice's draft, sent by Carol: both are parties."""
        view = await self.lab.start()
        sent = await self.lab.send(view["drafted_id"], view["revision"])
        assert sent.json().get("approval"), sent.text
        return ApprovalId(sent.json()["approval"]["approval_id"]), view["drafted_id"]

    async def ticket(self, approval_id: ApprovalId, person_id: str) -> str:
        state = await self.lab.approvals.get(approval_id)
        assert state is not None
        async with self.lab.db.transaction("orchestration") as uow:
            person = await PeopleStore().get(uow, person_id)
        assert person is not None
        ticket, row = issue_ticket(approval_id, person, state.request.digest, datetime.now(UTC))
        self.tickets.add(row)
        return ticket

    def body(self, ticket: str, email: str, oid: str | None) -> dict[str, Any]:
        responder = {
            "objectId": oid,
            "tenantId": TENANT,
            "email": email,
            "userPrincipalName": email,
            "displayName": email.split("@")[0],
        }
        return {
            "ticket": ticket,
            "submitActionId": "approve_and_deploy",
            "responder": responder,
            "responseTime": datetime.now(UTC).isoformat(),
        }

    async def press(self, ticket: str, person_id: str) -> httpx.Response:
        """The flow's callback after this person pressed Approve and deploy in their chat."""
        body = self.body(ticket, f"{person_id}@example.test", OIDS.get(person_id))
        return await self.send(body)

    async def send(self, body: dict[str, Any], key: str = FLOW_KEY) -> httpx.Response:
        return await self.lab.client.post(ROUTE, json=body, headers={FLOW_KEY_HEADER: key})

    async def deciders(self, approval_id: ApprovalId) -> list[str]:
        async with self.lab.db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT by FROM orchestration.setup_decisions WHERE approval_id = %s",
                    (approval_id,),
                )
            ).fetchall()
        return [row["by"] for row in rows]


@pytest.fixture
async def teams(lab: Lab) -> AsyncIterator[Teams]:  # noqa: F811
    async with lab.db.transaction("orchestration") as uow:
        for person, oid in OIDS.items():
            await uow.conn.execute(
                "UPDATE orchestration.people SET entra_oid = %s, bound_at = %s WHERE id = %s",
                (oid, uow.now, person),
            )
    transport = lab.client._transport  # pyright: ignore[reportPrivateUsage]
    assert isinstance(transport, httpx.ASGITransport)
    app = transport.app
    assert isinstance(app, FastAPI)
    tickets = MemoryTickets()
    app.include_router(decisions_router(lab, tickets))
    yield Teams(lab, tickets)


def verdict(response: httpx.Response) -> tuple[int, str, str]:
    said = response.json()
    return response.status_code, said["verdict"], said["answer"]


async def test_bob_s_press_records_bob_s_decision(teams: Teams):
    approval_id, _ = await teams.waiting()

    answered = await teams.press(await teams.ticket(approval_id, "bob"), "bob")

    assert verdict(answered) == (
        200,
        "approved",
        "Approved by Bob. It goes live once its real test passes.",
    )
    assert await teams.deciders(approval_id) == ["bob"]


async def test_a_ticket_never_issued_or_a_wrong_flow_key_records_nothing(teams: Teams):
    approval_id, _ = await teams.waiting()
    ticket = await teams.ticket(approval_id, "bob")

    forged = await teams.press("a-ticket-nobody-issued", "bob")
    unkeyed = await teams.send(teams.body(ticket, "bob@example.test", "b-oid"), key="wrong")

    assert verdict(forged)[:2] == (401, "unknown_ticket")
    assert verdict(unkeyed)[:2] == (401, "unsigned")
    assert await teams.deciders(approval_id) == []


async def test_a_replayed_callback_records_nothing_twice(teams: Teams):
    approval_id, _ = await teams.waiting()
    body = teams.body(await teams.ticket(approval_id, "bob"), "bob@example.test", "b-oid")

    first = await teams.send(body)
    again = await teams.send(body)

    assert verdict(first)[:2] == (200, "approved")
    assert verdict(again) == (409, "replay", "Approved by Bob")
    assert await teams.deciders(approval_id) == ["bob"]


async def test_an_email_not_on_the_people_list_is_refused(teams: Teams):
    approval_id, _ = await teams.waiting()
    body = teams.body(await teams.ticket(approval_id, "bob"), "zed@example.test", None)

    answered = await teams.send(body)

    assert verdict(answered) == (
        403,
        "unknown_person",
        "You aren’t on AI Workflow Builder’s People list.",
    )
    assert await teams.deciders(approval_id) == []


async def test_alice_a_party_is_refused_as_her_own_work(teams: Teams):
    approval_id, _ = await teams.waiting()

    answered = await teams.press(await teams.ticket(approval_id, "alice"), "alice")

    assert verdict(answered) == (
        403,
        "own_work",
        "You can’t approve this, because it is your own work.",
    )
    assert await teams.deciders(approval_id) == []


async def test_carol_who_is_no_approver_is_refused(teams: Teams):
    approval_id, _ = await teams.waiting()

    answered = await teams.press(await teams.ticket(approval_id, "carol"), "carol")

    assert verdict(answered) == (403, "not_an_approver", "Only an Approver can approve this.")
    assert await teams.deciders(approval_id) == []


async def test_a_press_after_the_request_expired_gets_the_expiry_words(teams: Teams):
    approval_id, _ = await teams.waiting()
    ticket = await teams.ticket(approval_id, "bob")
    async with teams.lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.setup_requests SET expires_at = now() - interval '1 minute'"
            " WHERE approval_id = %s",
            (approval_id,),
        )

    answered = await teams.press(ticket, "bob")

    assert verdict(answered) == (409, "expired", "Nobody answered in time")
    assert await teams.deciders(approval_id) == []


async def test_a_press_after_the_draft_was_withdrawn_gets_the_withdrawn_words(teams: Teams):
    approval_id, drafted_id = await teams.waiting()
    ticket = await teams.ticket(approval_id, "bob")
    await teams.lab.approvals.withdraw_waiting(drafted_id)

    answered = await teams.press(ticket, "bob")

    assert verdict(answered) == (409, "withdrawn", "Withdrawn before an answer")
    assert await teams.deciders(approval_id) == []


def _summary(name: str, times: list[float]) -> str:
    ordered = sorted(times)
    p50 = ordered[math.ceil(0.5 * len(ordered)) - 1]
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
    return (
        f"{name}: n={len(times)} p50={p50:.1f} ms p95={p95:.1f} ms max={ordered[-1]:.1f} ms\n"
        f"  each (ms): {' '.join(f'{t:.1f}' for t in times)}"
    )


async def test_perf_the_page_s_approve_against_a_teams_press(teams: Teams):
    """From the request to the decision row being visible, trunk's page Approve against the
    Teams callback, in interleaved pairs on fresh set-up approvals, taking turns going first."""

    async def until_decided(approval_id: ApprovalId) -> None:
        while not await teams.deciders(approval_id):
            pass

    async def by_page(approval_id: ApprovalId) -> float:
        state = await teams.lab.approvals.get(approval_id)
        assert state is not None
        body = {"verdict": "approve", "digest": state.request.digest}
        start = time.perf_counter()
        page = await teams.lab.call(
            "bob", "POST", f"/api/v1/setup-approvals/{approval_id}/decisions", body
        )
        assert page.status_code == 201, page.text
        await until_decided(approval_id)
        return (time.perf_counter() - start) * 1000

    async def by_teams(approval_id: ApprovalId) -> float:
        ticket = await teams.ticket(approval_id, "bob")
        start = time.perf_counter()
        pressed = await teams.press(ticket, "bob")
        assert verdict(pressed)[:2] == (200, "approved"), pressed.text
        await until_decided(approval_id)
        return (time.perf_counter() - start) * 1000

    page_ms: list[float] = []
    teams_ms: list[float] = []
    for pair in range(PERF_PAIRS):
        page_id, _ = await teams.waiting()
        teams_id, _ = await teams.waiting()
        if pair % 2 == 0:
            page_ms.append(await by_page(page_id))
            teams_ms.append(await by_teams(teams_id))
        else:
            teams_ms.append(await by_teams(teams_id))
            page_ms.append(await by_page(page_id))

    report = (
        "Lab (in-process ASGI client, throwaway Postgres): request to decision row, by SELECT.\n"
        f"Run {datetime.now(UTC).isoformat(timespec='seconds')}, load average "
        f"{' '.join(f'{x:.2f}' for x in os.getloadavg())}, {os.cpu_count()} cores.\n"
        "Trunk: POST /api/v1/setup-approvals/{id}/decisions as Bob (X-Dev-User).\n"
        f"Teams: POST {ROUTE} with the flow key and Bob's ticket, then check() and\n"
        "SetUpApprovals.decide. Pairs interleaved, taking turns going first. Nearest rank.\n"
        f"{_summary('trunk page Approve', page_ms)}\n"
        f"{_summary('Teams press', teams_ms)}\n"
    )
    PERF_OUT.write_text(report)
    print("\n" + report)
