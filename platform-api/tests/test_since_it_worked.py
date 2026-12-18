"""What our records say happened between the last run that worked and one that stopped (#516, step
3): each connection saved in between, read back from the settings history, and which of n8n's
records couldn't be compared."""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from string import Formatter
from typing import Any

import httpx
import pytest

from platform_api.db import Database
from platform_api.orchestration import (
    AI_MODEL,
    TELL_POSTS,
    ConnectionSaved,
    Emptied,
    InputsCompared,
    N8nError,
    N8nSilent,
    NotKept,
    PointsTo,
    RanOnce,
    RenewalUnsure,
    Repointed,
    SinceItWorked,
    since_it_worked,
)
from platform_api.orchestration.confirmations import ConfirmationStore
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n import N8nApi
from platform_api.orchestration.n8n_credentials import PlatformKeys, Putting
from platform_api.orchestration.systems_history import (
    LineKind,
    SystemsLine,
    read_systems_line,
    systems_line,
)
from platform_api.settings import KeySystem, N8nKey
from platform_api.shared import N8nExecutionId, RunId, UseCaseId, UserId
from tests.fake_n8n import FakeN8n
from tests.support import ALICE
from tests.test_model_settings import BOB, NCS, save, settings_for, waiting
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for
from tests.test_system_keys import ADDRESSES, Outside
from tests.test_teams_setup import B, C, Lab, flow, ts

pytestmark = pytest.mark.anyio

__all__ = ["ts"]

FILLED = {
    "system": "Jira",
    "was": "https://old.example.test, as bot@example.test",
    "now": "https://new.example.test",
    "who": "Carol",
    "posts": "Tell posts",
    "end": "a1b2",
    "where": ", in Ops, in practice",
    "effect": " 2 workflows paused.",
    "channel": "Ops. The new one",
    "emails": "Added: ana@example.test.",
    "access": ", with a service account that can read pages and spaces",
    "had": ", with a service account that can read pages and spaces",
    "way": "with a person’s sign-in",
    "then": " The platform’s settings’ key is used again.",
}


def line_fields(kind: LineKind) -> set[str]:
    return {field for _, field, _, _ in Formatter().parse(kind.value) if field}


EVER = datetime(2020, 1, 1, tzinfo=UTC)


async def said(db: Database) -> list[tuple[str | None, tuple[str, ...] | None, str | None]]:
    """Each save, newest first, with None for what changed when its line couldn't be read."""
    found = await SinceItWorked(db, None).saves(EVER)
    return [
        (each.connection, each.parts if isinstance(each, ConnectionSaved) else None, each.by)
        for each in found
    ]


def key(address: str, account: str | None, by: str, real: str | None = None) -> Putting:
    data = {"domain": address, "email": account or "", "apiToken": by}
    return Putting(
        "jira",
        "Jira",
        "jiraSoftwareCloudApi",
        data,
        address,
        account,
        by,
        None if real is None else UserId(real),
    )


async def home() -> str:
    return PLATFORM_PROJECT


async def test_each_saved_key_says_what_changed_and_who(ts: Lab):
    keys = PlatformKeys(
        ts.db,
        api_for(FakeN8n()),
        {},
        KeyBox("a-test-sealing-secret"),
        home,
        outside=Outside().client(),
        addresses=ADDRESSES,
    )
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


async def test_a_save_says_where_the_system_pointed_before_and_after(ts: Lab):
    """A place nobody's save led to was moved by the platform's settings."""
    keys = PlatformKeys(
        ts.db,
        api_for(FakeN8n()),
        {},
        KeyBox("a-test-sealing-secret"),
        home,
        outside=Outside().client(),
        addresses=ADDRESSES,
    )
    await keys.put(key("https://old.example.test", "bot@example.test", "alice"))
    await keys.put(key("https://new.example.test", None, "alice"))
    renewed, _ = await SinceItWorked(ts.db, None).saves(EVER)
    assert isinstance(renewed, ConnectionSaved)
    assert renewed.moved == Repointed(
        PointsTo("https://old.example.test", "bot@example.test"),
        PointsTo("https://new.example.test"),
    )


SLACK_GIVEN = N8nKey("slackApi", {"accessToken": "a-test-token"}, "https://slack.com/api")
SLACK_RENEWED = replace(SLACK_GIVEN, data={"accessToken": "a-new-test-token"})
JIRA_GIVEN = N8nKey(
    "jiraSoftwareCloudApi",
    {"domain": "https://old.example.test", "email": "bot@example.test", "apiToken": "a-test-token"},
    "https://old.example.test",
)
JIRA_MOVED = N8nKey(
    "jiraSoftwareCloudApi",
    {**JIRA_GIVEN.data, "domain": "https://new.example.test"},
    "https://new.example.test",
)
SEALED = KeyBox("a-test-sealing-secret")


async def starts(
    ts: Lab, n8n: FakeN8n, given: Mapping[KeySystem, N8nKey], box: KeyBox | None = SEALED
) -> PlatformKeys:
    """platform-api starts with these keys in its settings, and its sweep goes round twice."""
    keys = PlatformKeys(
        ts.db, api_for(n8n), given, box, home, outside=Outside().client(), addresses=ADDRESSES
    )
    await keys.adopt()
    for _ in range(2):
        await keys.sweep()
    return keys


ADDED = ("Slack", (), None)


async def test_a_key_the_platform_s_settings_stop_giving_is_in_the_history_before_a_sweep(ts: Lab):
    n8n = FakeN8n()
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    after = PlatformKeys(
        ts.db, api_for(n8n), {}, SEALED, home, outside=Outside().client(), addresses=ADDRESSES
    )
    await after.adopt()
    noted = [("Slack", ("removed",), None), ADDED]
    assert await said(ts.db) == noted, "with nobody to name"
    assert "wab-slack-send" in n8n.credentials
    await starts(ts, n8n, {})
    assert await said(ts.db) == noted, "once"
    assert "wab-slack-send" not in n8n.credentials


async def test_a_key_taken_away_then_given_back_before_a_sweep_is_said_once_each(ts: Lab):
    """The platform may start more than once before a sweep goes round."""
    n8n = FakeN8n()
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    gone = ("Slack", ("removed",), None)
    for gives, noted in (
        (False, [gone, ADDED]),
        (False, [gone, ADDED]),
        (True, [ADDED, gone, ADDED]),
        (True, [ADDED, gone, ADDED]),
    ):
        given: dict[KeySystem, N8nKey] = {"slack": SLACK_GIVEN} if gives else {}
        keys = PlatformKeys(
            ts.db,
            api_for(n8n),
            given,
            SEALED,
            home,
            outside=Outside().client(),
            addresses=ADDRESSES,
        )
        await keys.adopt()
        assert await said(ts.db) == noted
        assert await keys.made() == {}
    await keys.sweep()
    assert set(await keys.made()) == {"wab-slack-send"}
    assert await said(ts.db) == [ADDED, gone, ADDED]


async def test_a_token_renewed_in_the_platform_s_settings_is_in_the_history_once(ts: Lab):
    n8n = FakeN8n()
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    for _ in range(2):
        await starts(ts, n8n, {"slack": SLACK_RENEWED})
    assert n8n.credentials["wab-slack-send"]["data"]["accessToken"] == "a-new-test-token"
    assert await said(ts.db) == [("Slack", ("key",), None), ADDED]
    async with ts.db.connection("orchestration") as conn:
        line = await (
            await conn.execute(
                "SELECT changed_by, changed_by_real, summary FROM orchestration.settings_changes"
                " WHERE area = 'systems' ORDER BY id DESC LIMIT 1"
            )
        ).fetchone()
    assert line == {
        "changed_by": "deploy",
        "changed_by_real": None,
        "summary": "Slack’s key was renewed in the platform’s settings.",
    }


@pytest.mark.parametrize("status", [400, 500])
async def test_a_renewed_token_n8n_doesn_t_take_at_first_is_in_the_history_once(
    ts: Lab, status: int, monkeypatch: pytest.MonkeyPatch
):
    """n8n refuses the key's data with a 400, and the sweep tries a 500 again."""
    n8n = FakeN8n()
    await starts(ts, n8n, {"slack": SLACK_GIVEN})

    async def refused(*_: Any) -> Any:
        raise N8nError("n8n didn’t take it", status=status)

    with monkeypatch.context() as patched:
        patched.setattr(N8nApi, "create_credential", refused)
        await starts(ts, n8n, {"slack": SLACK_RENEWED})
    assert n8n.credentials == {}
    await starts(ts, n8n, {"slack": SLACK_RENEWED})
    assert await said(ts.db) == [("Slack", ("key",), None), ADDED]


def lost(n8n: FakeN8n) -> FakeN8n:
    del n8n.credentials["wab-slack-send"]
    return n8n


def changed(n8n: FakeN8n) -> FakeN8n:
    n8n.edit_credential("wab-slack-send", allowedDomains="*")
    return n8n


def fresh(n8n: FakeN8n) -> FakeN8n:
    return FakeN8n()


@pytest.mark.parametrize("happened", [lost, changed, fresh])
async def test_a_key_made_again_for_another_reason_is_no_renewal(
    ts: Lab, happened: Callable[[FakeN8n], FakeN8n]
):
    first = FakeN8n()
    await starts(ts, first, {"slack": SLACK_GIVEN})
    made = first.credentials["wab-slack-send"]["createdAt"]
    n8n = happened(first)
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    if n8n is first:
        assert n8n.credentials["wab-slack-send"]["createdAt"] != made
    assert n8n.credentials["wab-slack-send"]["data"]["allowedDomains"] == "slack.com"
    assert await said(ts.db) == [ADDED]


async def test_a_token_renewed_as_its_key_was_changed_in_n8n_is_still_a_renewal(ts: Lab):
    n8n = FakeN8n()
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    changed(n8n)
    await starts(ts, n8n, {"slack": SLACK_RENEWED})
    assert await said(ts.db) == [("Slack", ("key",), None), ADDED]


async def test_an_address_moved_with_the_same_token_is_no_renewal(ts: Lab):
    """The key is made again to hold the new host, and the page names the move by itself."""
    n8n = FakeN8n()
    await starts(ts, n8n, {"jira": JIRA_GIVEN})
    await starts(ts, n8n, {"jira": JIRA_MOVED})
    assert n8n.credentials["wab-jira-read"]["data"]["allowedDomains"] == "new.example.test"
    assert await said(ts.db) == [("Jira", (), None)]


@pytest.mark.parametrize("box", [None, KeyBox("another-test-sealing-secret")])
async def test_a_key_the_platform_can_t_compare_is_never_said_as_renewed_or_the_same(
    ts: Lab, box: KeyBox | None
):
    """Another sealing key, or none, which stands for a new one at each start."""
    n8n = FakeN8n()
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    await starts(ts, n8n, {"slack": SLACK_GIVEN}, box)
    unsure, added = await SinceItWorked(ts.db, None).saves(EVER)
    assert isinstance(unsure, RenewalUnsure) and unsure.connection == "Slack"
    assert isinstance(added, ConnectionSaved)


async def test_a_fingerprint_from_before_secrets_were_told_apart_is_brought_up_to_date(ts: Lab):
    """Else the first token renewed after the release would read as one nobody can compare."""
    n8n = FakeN8n()
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    made = n8n.credentials["wab-slack-send"]["createdAt"]
    async with ts.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys"
            " SET fingerprint = split_part(fingerprint, ':', 1) || ':' ||"
            " split_part(fingerprint, ':', 2)"
        )
    await starts(ts, n8n, {"slack": SLACK_GIVEN})
    assert n8n.credentials["wab-slack-send"]["createdAt"] == made, "not made again for it"
    await starts(ts, n8n, {"slack": SLACK_RENEWED})
    assert await said(ts.db) == [("Slack", ("key",), None), ADDED]


async def test_only_saves_after_the_run_that_worked_count(ts: Lab):
    keys = PlatformKeys(
        ts.db,
        api_for(FakeN8n()),
        {},
        KeyBox("a-test-sealing-secret"),
        home,
        outside=Outside().client(),
        addresses=ADDRESSES,
    )
    await keys.put(key("https://old.example.test", None, "alice"))
    runs = SinceItWorked(ts.db, None)
    [saved] = await runs.saves(EVER)
    assert await runs.saves(saved.at - timedelta(microseconds=1)) == (saved,)
    assert await runs.saves(saved.at) == ()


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
        (TELL_POSTS, None, "Alice"),
        (TELL_POSTS, None, "Alice"),
        (TELL_POSTS, ("address",), "Alice"),
    ], "each renewal names only its flow, and nothing keeps whose it was once that flow is gone"


async def test_a_line_with_words_this_version_has_no_kind_for_is_never_dropped(ts: Lab):
    async with ts.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by, summary)"
            " VALUES (%s, 'systems', 'carol', 'Jira’s key was rotated.')",
            (uow.now,),
        )
    assert await said(ts.db) == [(None, None, "Carol")]


@pytest.mark.parametrize("kind", LineKind)
async def test_every_kind_of_line_a_save_can_write_is_read_back(ts: Lab, kind: LineKind):
    """Only a kind in this table can be written (`record_systems_change`), so a new one fails here
    until a stopped run's page knows what it says."""
    line = systems_line(kind, **FILLED)
    assert read_systems_line(line.words) == SystemsLine(
        kind, {field: FILLED[field] for field in line_fields(kind)}
    )
    async with ts.db.transaction("orchestration") as uow:
        await ConfirmationStore().record_systems_change(
            uow, UserId("carol"), line, changed_by_real=None
        )
    if kind in (
        LineKind.SIGN_IN_REFUSED,
        LineKind.SIGN_IN_APP_SET_UP,
        LineKind.SIGN_IN_APP_CHANGED,
    ):
        assert await said(ts.db) == [], "it changed nothing a run uses"
        return
    [(connection, parts, by)] = await said(ts.db)
    assert by == "Carol"
    if kind is LineKind.FLOW_RENEWED:
        assert (connection, parts) == (TELL_POSTS, None)
    elif kind is LineKind.KEY_REMOVED_BY_ADMIN:
        assert (connection, parts) == ("Jira", ("removed",))
    elif kind in (LineKind.KEY_UNSURE, LineKind.SIGN_IN_ENDED):
        assert (connection, parts) == ("Jira", None)
    else:
        assert connection in (TELL_POSTS, "Jira") and parts is not None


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
