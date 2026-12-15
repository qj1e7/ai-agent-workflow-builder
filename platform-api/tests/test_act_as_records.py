"""Act as in the records (ADR 0069, section 5). While an Admin acts as someone, the activity log's
actor and the settings history name the person really signed in beside the chosen one. With
nobody acting they stay empty."""

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import httpx
import psycopg
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.db import Database
from platform_api.monitoring import (
    ActivityLog,
    Copier,
    CosmosEvents,
    PendingEvent,
    RealActor,
    RunRetriedData,
    person_actor,
)
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.approvals import Verdict
from platform_api.orchestration.people_store import People
from platform_api.orchestration.service import Decided
from platform_api.shared import RunId, UserId
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, CAROL, LOCAL_ENV, SPEC
from tests.test_orchestrator import open_harness, start, work_leg_to_approval
from tests.test_people_http import model_settings_for

pytestmark = pytest.mark.anyio

AS_ALICE = {"X-Dev-User": "alice"}
AS_BOB = {"X-Dev-User": "bob"}
AS_CAROL = {"X-Dev-User": "carol"}
RUN = RunId("run_01ACTED")


def acting(who: dict[str, str], chosen: str) -> dict[str, str]:
    return {**who, "X-Act-As": chosen}


@pytest.fixture
async def client(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    app = create_app({**LOCAL_ENV, "ACT_AS": "on"})
    app.state.people = people
    app.state.model_settings = model_settings_for(db, people)
    app.state.approval_control = ApprovalControl(db, people)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def add(client: httpx.AsyncClient, who: dict[str, str], email: str, name: str) -> Any:
    response = await client.post(
        "/api/v1/people",
        headers=who,
        json={"email": email, "display": name, "operator": True, "approver": False},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def history(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/settings/history", headers=AS_CAROL)
    assert response.status_code == 200
    return response.json()["changes"]


def stored(postgres: PostgresUrls) -> list[tuple[object, ...]]:
    with psycopg.connect(postgres.owner) as conn:
        return conn.execute(
            "SELECT changed_by, changed_by_real, confirmed_by, confirmed_by_real"
            " FROM orchestration.settings_changes ORDER BY id"
        ).fetchall()


async def test_a_settings_change_names_the_real_person_only_while_someone_acts(
    client: httpx.AsyncClient, postgres: PostgresUrls
):
    await add(client, acting(AS_BOB, "alice"), "dave@example.test", "Dave")
    await add(client, AS_ALICE, "erin@example.test", "Erin")

    erin, dave = (await history(client))[:2]
    assert (dave["by"], dave["by_real"], dave["by_name"]) == (
        "alice",
        "bob",
        "Bob, acting as Alice",
    )
    assert (erin["by"], erin["by_real"], erin["by_name"]) == ("alice", None, "Alice")
    assert dave["summary"] == "Alice added Dave (dave@example.test) as an Operator."
    seeded, *added = stored(postgres)
    assert seeded == ("deploy", None, None, None)
    assert added == [("alice", "bob", None, None), ("alice", None, None, None)]


async def test_a_confirmation_names_the_real_person_on_each_side(
    client: httpx.AsyncClient, postgres: PostgresUrls
):
    dave = await add(client, AS_ALICE, "dave@example.test", "Dave")
    asked = await client.post(
        f"/api/v1/people/{dave['id']}/approver", headers=acting(AS_BOB, "alice")
    )
    assert asked.status_code == 202, asked.text
    as_bob = acting(AS_ALICE, "bob")
    [waiting] = (await client.get("/api/v1/confirmations", headers=as_bob)).json()["confirmations"]
    confirmed = await client.post(
        f"/api/v1/confirmations/{waiting['confirmation_id']}/decisions",
        headers=as_bob,
        json={"verdict": "confirm", "digest": waiting["digest"]},
    )
    assert confirmed.status_code == 201, confirmed.text
    assert confirmed.json()["decided_by"] == "bob"

    decided, ask = (await history(client))[:2]
    assert (ask["by"], ask["by_real"], ask["confirmed_by"], ask["confirmed_by_real"]) == (
        "alice",
        "bob",
        None,
        None,
    )
    assert (
        decided["by"],
        decided["by_real"],
        decided["confirmed_by"],
        decided["confirmed_by_real"],
    ) == ("alice", "bob", "bob", "alice")
    assert (decided["by_name"], decided["confirmed_by_name"]) == (
        "Bob, acting as Alice",
        "Alice, acting as Bob",
    )
    assert stored(postgres)[-2:] == [("alice", "bob", None, None), ("alice", "bob", "bob", "alice")]


async def test_a_run_started_and_approved_while_acting_names_both_people(postgres: PostgresUrls):
    async with open_harness(postgres) as h:
        run_id, _, approval_id = await work_leg_to_approval(h, by=replace(CAROL, real=BOB))
        detail = await h.orchestrator.get_approval(approval_id, BOB)
        assert detail is not None
        decided = await h.orchestrator.decide(
            approval_id, replace(BOB, real=ALICE), 0, Verdict.APPROVE, detail.request.digest
        )
        assert isinstance(decided, Decided)
        assert decided.decision.by == "bob"
        events = await h.log.read_after(run_id, 0)
        plain = await start(h, key="key-2", by=ALICE)
        [created_plainly, *_] = await h.log.read_after(plain, 0)

    created = events[0]
    assert (created.kind, created.actor.id) == ("run_created", "carol")
    assert created.actor.real == RealActor(id=UserId("bob"), display="Bob")
    assert created.summary == f"Bob, acting as Carol, started a run of the {SPEC.use_case_name}."
    [approved] = [e for e in events if e.kind == "approval_decided"]
    assert (approved.actor.id, approved.actor.real) == (
        "bob",
        RealActor(id=UserId("alice"), display="Alice"),
    )
    assert approved.summary.startswith("Alice, acting as Bob, approved the request (")
    assert (created_plainly.actor.id, created_plainly.actor.real) == ("alice", None)
    assert created_plainly.summary == f"Alice started a run of the {SPEC.use_case_name}."


class FakeContainer:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    async def read_item(self, item: str, partition_key: str) -> dict[str, Any]:
        return {"id": item, "runId": partition_key, "generation": "generation-1"}

    async def upsert_item(self, body: dict[str, Any]) -> None:
        self.items.append(body)


class FakeDatabase:
    def __init__(self, container: FakeContainer) -> None:
        self._container = container

    def get_container_client(self, name: str) -> FakeContainer:
        return self._container


class FakeCosmos:
    """Only what the copy asks of Cosmos DB: the generation, then one upsert per event."""

    def __init__(self) -> None:
        self.container = FakeContainer()

    def get_database_client(self, name: str) -> FakeDatabase:
        return FakeDatabase(self.container)


async def test_the_cosmos_copy_keeps_the_real_person_as_the_log_holds_it(db: Database):
    acted = person_actor(replace(CAROL, real=BOB))
    events = [
        PendingEvent(acted, "run_retried", "one", RunRetriedData(leg="work", attempt=2)),
        PendingEvent(
            person_actor(ALICE), "run_retried", "two", RunRetriedData(leg="work", attempt=3)
        ),
    ]
    async with db.transaction("orchestration") as uow:
        await ActivityLog(db).append(uow, RUN, events)
    cosmos = FakeCosmos()

    assert await Copier(db, CosmosEvents(cosmos)).copy_run(RUN) == 2  # type: ignore[arg-type]

    assert [item["actor"] for item in cosmos.container.items] == [
        {
            "kind": "user",
            "id": "carol",
            "display": "Carol",
            "real": {"id": "bob", "display": "Bob"},
        },
        {"kind": "user", "id": "alice", "display": "Alice", "real": None},
    ]
