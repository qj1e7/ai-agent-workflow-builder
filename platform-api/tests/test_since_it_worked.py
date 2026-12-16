"""What our records say happened between the last run that worked and one that stopped (#516, step
3): each connection saved in between, read back from the settings history, and which of n8n's
records couldn't be compared."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from platform_api.db import Database
from platform_api.orchestration import (
    AI_MODEL,
    TELL_POSTS,
    Emptied,
    InputsCompared,
    N8nError,
    N8nSilent,
    NotKept,
    RanOnce,
    SinceItWorked,
    since_it_worked,
)
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_credentials import PlatformKeys, Putting
from platform_api.shared import N8nExecutionId, RunId, UseCaseId, UserId
from tests.fake_n8n import FakeN8n
from tests.support import ALICE
from tests.test_model_settings import BOB, NCS, save, settings_for, waiting
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for
from tests.test_teams_setup import B, C, Lab, flow, ts

pytestmark = pytest.mark.anyio

__all__ = ["ts"]

EVER = (datetime(2020, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC))


async def said(db: Database) -> list[tuple[str, tuple[str, ...], str | None]]:
    found = await SinceItWorked(db, None).connections(*EVER)
    return [(each.connection, each.parts, each.by) for each in found]


def key(address: str, account: str | None, by: str, real: str | None = None) -> Putting:
    data = {"domain": address, "email": account or "", "apiToken": by}
    return Putting(
        "jira",
        "Jira",
        "jiraSoftwareCloudApi",
        data,
        address,
        account,
        True,
        by,
        None if real is None else UserId(real),
    )


async def home() -> str:
    return PLATFORM_PROJECT


async def test_each_saved_key_says_what_changed_and_who(ts: Lab):
    keys = PlatformKeys(ts.db, api_for(FakeN8n()), {}, KeyBox("a-test-sealing-secret"), home)
    old, new = "https://old.example.test", "https://new.example.test"
    await keys.put(key(old, "bot@example.test", "alice"))
    await keys.put(key(old, "bot@example.test", "carol", real="alice"))
    await keys.put(key(new, "bot@example.test", "alice"))
    await keys.put(key(new, "robot@example.test", "alice"))
    await keys.put(key(old, None, "alice"))

    assert await said(ts.db) == [
        ("Jira", ("address", "account", "key"), "Alice"),
        ("Jira", ("account", "key"), "Alice"),
        ("Jira", ("address", "key"), "Alice"),
        ("Jira", ("key",), "Alice, acting as Carol"),
        ("Jira", (), "Alice"),
    ]


async def test_only_saves_after_the_one_and_up_to_the_other_count(ts: Lab):
    keys = PlatformKeys(ts.db, api_for(FakeN8n()), {}, KeyBox("a-test-sealing-secret"), home)
    await keys.put(key("https://old.example.test", None, "alice"))
    runs = SinceItWorked(ts.db, None)
    [saved] = await runs.connections(*EVER)
    moment = timedelta(microseconds=1)
    assert await runs.connections(saved.at - moment, saved.at) == (saved,)
    assert await runs.connections(saved.at, saved.at + moment) == ()


async def test_tell_posts_are_told_apart_from_the_other_teams_rows(ts: Lab):
    async def saved(kind: str, **body: Any) -> None:
        await ts.a_minute_later()
        answer = await ts.save(kind, **body)
        assert answer.status_code == 200, answer.text

    await saved("tell", address=flow(B), channel="Ops")
    await saved("approvals", address=flow(C), channel="Ops")
    await saved("tell", address=flow(B, sig="other-sig"), channel="Ops")
    # The approval requests go through the same flow, and only their copy of its address is renewed.
    await saved("approvals", address=flow(B), channel="Ops")
    await saved("approvals", address=flow(B, sig="third-sig"), channel="Ops")
    await saved("tell", address=flow(B, sig="other-sig"), channel="Ops 2")
    assert [parts for _, parts, _ in await said(ts.db)] == [
        ("settings",),
        ("address",),
        ("address",),
    ]
    await saved("tell", address=flow(C), channel="Ops 2", email_to=["ana@example.test"])
    await ts.call("bob", "DELETE", "/api/v1/settings/teams/approvals")
    gone = await ts.call("bob", "DELETE", "/api/v1/settings/teams/tell")
    assert gone.status_code == 200, gone.text

    assert await said(ts.db) == [
        (TELL_POSTS, ("address",), "Bob"),
        (TELL_POSTS, ("settings",), "Alice"),
        (TELL_POSTS, ("address",), "Alice"),
        (TELL_POSTS, ("settings",), "Alice"),
        (TELL_POSTS, ("address",), "Alice"),
    ], "another flow since, so the renewal of the one before says nothing more"


async def test_a_model_that_only_waits_for_a_second_admin_changed_nothing(ts: Lab):
    settings = settings_for(ts.db)
    await save(settings)
    await save(settings, base_url=NCS, style="openai", model="ncs-model")
    assert await said(ts.db) == [(AI_MODEL, ("settings",), "Alice")]

    await settings.decide(BOB, False, await waiting(settings))
    assert await said(ts.db) == [(AI_MODEL, ("settings",), "Alice")]

    await save(settings, BOB, base_url=NCS, style="openai", model="ncs-model")
    await settings.decide(ALICE, True, await waiting(settings))
    assert await said(ts.db) == [
        (AI_MODEL, ("settings",), "Bob"),
        (AI_MODEL, ("settings",), "Alice"),
    ]


def ran(run_id: str, execution_id: str | None) -> RanOnce:
    at = datetime(2026, 12, 14, tzinfo=UTC)
    held = None if execution_id is None else N8nExecutionId(execution_id)
    return RanOnce(RunId(run_id), UseCaseId("uc_1"), 1, at, at, held, "v1", None)


def held(count: int) -> dict[str, Any]:
    node = {"name": "Get releases", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2}
    items = [{"json": {"tag": "v1"}}] * count
    return {
        "workflowData": {"nodes": [node], "connections": {}},
        "data": {"resultData": {"runData": {"Get releases": [{"data": {"main": [items]}}]}}},
    }


@dataclass
class Executions:
    records: dict[str, Mapping[str, Any]] = field(default_factory=dict[str, Mapping[str, Any]])
    raises: Exception | None = None
    hangs: bool = False

    async def as_held(self, execution_id: N8nExecutionId) -> Mapping[str, Any] | None:
        if self.hangs:
            await asyncio.Event().wait()
        if self.raises is not None:
            raise self.raises
        return self.records.get(execution_id)


WORKED, STOPPED = ran("run_1", "41"), ran("run_2", "42")


async def compared(
    executions: Executions, worked: RanOnce = WORKED, stopped: RanOnce = STOPPED
) -> InputsCompared:
    runs = SinceItWorked(Database({}), executions)  # type: ignore[arg-type]
    return await runs.inputs(stopped, worked)


async def test_the_two_runs_are_compared_the_right_way_round():
    found = await compared(Executions({"41": held(3), "42": held(0)}))
    assert found == InputsCompared((Emptied("Get releases", 3),))


@pytest.mark.parametrize(
    ("records", "gone"), [({"41": held(1)}, "stopped"), ({"42": held(1)}, "worked")]
)
async def test_a_run_n8n_no_longer_holds_is_unknown(records: dict[str, Any], gone: Any):
    assert (await compared(Executions(records))).unknown == (NotKept(gone),)


@pytest.mark.parametrize("error", [N8nError("n8n answered 500"), httpx.ConnectError("down")])
async def test_an_n8n_that_fails_is_unknown(error: Exception):
    assert (await compared(Executions(raises=error))).unknown == (N8nSilent(),)


async def test_an_n8n_that_never_answers_is_unknown_in_time(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(since_it_worked, "N8N_WAIT_SECONDS", 0.01)
    assert (await compared(Executions(hangs=True))).unknown == (N8nSilent(),)


async def test_a_run_n8n_never_started_read_nothing():
    found = await compared(Executions(), stopped=replace(STOPPED, execution_id=None))
    assert found == InputsCompared()


async def test_a_last_run_with_no_execution_is_unknown():
    found = await compared(Executions(), worked=replace(WORKED, execution_id=None))
    assert found.unknown == (NotKept("worked"),)
