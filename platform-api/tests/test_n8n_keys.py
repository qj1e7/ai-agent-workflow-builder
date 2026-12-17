"""The System keys Key Vault gives through the settings, and the credential sweep (ADR 0045, ADR
0061 section 4, ENGINE-PLAN E16, E17, DG9), on a fake n8n: the platform makes each key with its
fixed id and n8n tests it; every other key goes within a sweep, a member's above all; a workflow
n8n would run unchecked is taken off; and the daily self-test plants a key the next sweep must
remove. tests/test_system_keys.py holds the keys an Operator adds."""

import asyncio
import contextlib
import copy
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

import httpx
import pytest

from platform_api.builder import Builder, key_sweep
from platform_api.builder.key_sweep import OFF_IN_N8N, STILL_ON, TAKEN_OFF, KeySweep
from platform_api.builder.service import NOT_SHOWN, STOPPED_TEST
from platform_api.orchestration import KEYS, N8nError, PlatformKeys, attach_keys
from platform_api.orchestration.key_tests import Passed
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n import same_as_sent
from platform_api.orchestration.n8n_credentials import (
    GONE_WITHIN,
    PLANT_FAILED,
    PLANTED_KIND,
    TRYING,
    Putting,
    key_test_line,
)
from platform_api.orchestration.workflow_check import NO_ADDRESSES
from platform_api.settings import KeySystem, N8nKey
from tests.fake_n8n import FakeN8n
from tests.support import NOW
from tests.test_builder_lifecycle import Lab, ModelConnected
from tests.test_draft_turn_on import RUNS_PATH
from tests.test_n8n_access import PLATFORM_PROJECT, InN8n, in_the_platforms_project, lab, s
from tests.test_n8n_api import api_for
from tests.test_n8n_builder import WRITES
from tests.test_n8n_lifecycle import Workflows, made
from tests.test_system_keys import ADDRESSES, Outside

PAT = "jiraSoftwareServerPatApi"
"""The credential type of a Data Center personal access token."""

pytestmark = pytest.mark.anyio

__all__ = ["lab", "s"]

SLACK, GITHUB, JIRA = KEYS["slack"].id, KEYS["github"].id, KEYS["jira"].id
GIVEN: dict[KeySystem, N8nKey] = {
    "slack": N8nKey("slackApi", {"accessToken": "slack-token-for-tests"}, "http://slack/api"),
    "github": N8nKey(
        "githubApi",
        {"server": "http://github", "accessToken": "github-token-for-tests"},
        "http://github",
    ),
    "jira": N8nKey(
        PAT,
        {"domain": "http://jira", "personalAccessToken": "jira-token-for-tests"},
        "http://jira",
    ),
}
"""What Key Vault would hold. None of it is a secret: the systems are fakes."""


@dataclass
class Keyed:
    s: InN8n
    keys: PlatformKeys
    sweep: KeySweep

    @property
    def n8n(self) -> FakeN8n:
        return self.s.n8n

    async def given(self, keys: dict[KeySystem, N8nKey]) -> None:
        """platform-api starts again with these keys in its settings."""
        self.keys._keys = dict(keys)  # pyright: ignore[reportPrivateUsage]
        await self.keys.adopt()

    def in_n8n(self) -> dict[str, str]:
        """Each key n8n holds, by id, with the project it sits in."""
        return {key: c["projectId"] for key, c in self.n8n.credentials.items()}


async def settled(k: Keyed) -> None:
    """The keys made, and the daily self-test's planted key gone with the second sweep."""
    await k.sweep.sweep()
    await k.sweep.sweep()


async def member(k: Keyed, email: str = "carol@example.test") -> str:
    """Someone with an account of their own in the platform's n8n, as staff had before ADR 0058."""
    invited = await api_for(k.n8n).invite(email)
    assert invited is not None
    k.n8n.accept(invited.user_id)
    return invited.user_id


@pytest.fixture
async def k(s: InN8n) -> AsyncIterator[Keyed]:
    keys = PlatformKeys(
        s.lab.h.db, api_for(s.n8n), GIVEN, outside=Outside().client(), addresses=ADDRESSES
    )
    await keys.adopt()
    workflows = Workflows(s.n8n, s.lab.h.db)
    sweep = KeySweep(s.lab.h.db, keys, workflows, NO_ADDRESSES)
    lab: Lab = s.lab
    lab.builder = Builder(
        lab.h.db,
        lab.h.orchestrator,
        lab.app.state.watchlist,
        "https://portal.example",
        ModelConnected(),
        n8n=workflows,
        writes=WRITES,
        keys=keys,
    )
    lab.app.state.builder = lab.builder
    yield Keyed(s, keys, sweep)
    await keys.close()


async def test_the_platform_makes_each_key_in_its_own_project_with_its_fixed_id(k: Keyed):
    await k.sweep.sweep()
    assert k.in_n8n() == {
        JIRA: PLATFORM_PROJECT,
        GITHUB: PLATFORM_PROJECT,
        SLACK: PLATFORM_PROJECT,
        **{key: PLATFORM_PROJECT for key in k.n8n.credentials if key.startswith("wab-test-")},
    }
    assert {key: made.kind for key, made in (await k.keys.made()).items()} == {
        JIRA: PAT,
        GITHUB: "githubApi",
        SLACK: "slackApi",
    }
    slack = k.n8n.credentials[SLACK]
    assert (slack["type"], slack["data"], slack["name"]) == (
        "slackApi",
        {
            "accessToken": "slack-token-for-tests",
            "allowedHttpRequestDomains": "domains",
            "allowedDomains": "slack.com",
        },
        "Slack",
    )
    assert k.n8n.credentials[JIRA]["data"]["allowedDomains"] == "jira"
    k.n8n.calls.clear()
    await k.sweep.sweep()
    ours = (JIRA, GITHUB, SLACK)
    assert not [c for c in k.n8n.calls if c.endswith(ours)], "a key already made stays"


async def test_a_key_whose_test_fails_stays_and_says_why(k: Keyed):
    """A key may do whatever its account may since ADR 0061, so a failed test says it isn't
    working on Settings, Systems, and the key stays for when the system answers again."""
    k.n8n.credential_tests[GITHUB] = ("Error", "Bad credentials")
    await k.sweep.sweep()
    assert GITHUB in k.n8n.credentials
    async with k.s.lab.h.db.connection("orchestration") as conn:
        row = await (
            await conn.execute(
                "SELECT state, state_words FROM orchestration.system_keys WHERE id = %s", (GITHUB,)
            )
        ).fetchone()
    assert row is not None
    assert (row["state"], row["state_words"]) == (
        "not_working",
        "GitHub didn’t accept it. n8n said: Bad credentials",
    )


async def test_the_sweep_deletes_every_key_the_platform_did_not_make_and_keeps_its_own(k: Keyed):
    await settled(k)
    carol = await member(k)
    space = k.n8n.personal_project(carol)
    mine = k.n8n.add_credential(space, "jiraSoftwareCloudApi")
    owners = k.n8n.add_credential(PLATFORM_PROJECT, "githubApi")
    swept = await k.sweep.sweep()
    assert {r.id for r in swept.removed} == {mine, owners}
    assert not any(r.changed for r in swept.removed)
    assert mine not in k.n8n.credentials and owners not in k.n8n.credentials
    assert {JIRA, GITHUB, SLACK} <= set(k.n8n.credentials)


async def test_a_platform_key_changed_in_n8n_is_deleted_and_made_again(k: Keyed):
    """Its holder could have pointed it at their own server to read the token. The sweep cannot
    see what changed, only that something did."""
    await settled(k)
    made = k.n8n.credentials[JIRA]["createdAt"]
    k.n8n.edit_credential(JIRA, domain="https://elsewhere.example")
    swept = await k.sweep.sweep()
    assert [(r.id, r.changed) for r in swept.removed] == [(JIRA, True)]
    remade = k.n8n.credentials[JIRA]
    assert remade["createdAt"] != made and remade["data"]["domain"] == "http://jira"
    assert JIRA in await k.keys.made()


async def test_a_key_made_again_with_the_platform_s_id_by_someone_else_is_not_trusted(k: Keyed):
    await settled(k)
    carol = await member(k)
    del k.n8n.credentials[SLACK]
    k.n8n.add_credential(k.n8n.personal_project(carol), "slackApi", SLACK)
    swept = await k.sweep.sweep()
    assert [(r.id, r.changed) for r in swept.removed] == [(SLACK, True)]
    assert k.n8n.credentials[SLACK]["projectId"] == PLATFORM_PROJECT
    assert k.n8n.credentials[SLACK]["data"]["accessToken"] == "slack-token-for-tests"


async def test_a_new_secret_in_key_vault_makes_the_key_anew_never_changes_it(k: Keyed):
    """The record is only ever what n8n answered the platform's own create."""
    await settled(k)
    made = k.n8n.credentials[SLACK]["createdAt"]
    rotated = N8nKey("slackApi", {"accessToken": "rotated-for-tests"}, "http://slack/api")
    await k.given({**GIVEN, "slack": rotated})
    k.n8n.calls.clear()
    swept = await k.sweep.sweep()
    assert swept.removed == ()
    assert f"DELETE /api/v1/credentials/{SLACK}" in k.n8n.calls
    assert not [c for c in k.n8n.calls if c.startswith(("PATCH", "PUT"))], "never changed or moved"
    assert k.n8n.credentials[SLACK]["data"]["accessToken"] == "rotated-for-tests"
    assert k.n8n.credentials[SLACK]["createdAt"] != made
    assert SLACK in await k.keys.made()


async def test_a_key_no_longer_given_is_deleted(k: Keyed):
    await settled(k)
    await k.given({system: key for system, key in GIVEN.items() if system != "github"})
    assert GITHUB not in await k.keys.made()
    await k.sweep.sweep()
    assert GITHUB not in k.n8n.credentials and GITHUB not in await k.keys.made()


async def quarantined(k: Keyed, key: str, n8n_user_id: str) -> None:
    """A member's key noted as their staff account ended, before ADR 0058."""
    async with k.s.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.n8n_quarantined_keys (key_id, n8n_user_id, quarantined_at)"
            " VALUES (%s, %s, %s)",
            (key, n8n_user_id, uow.now),
        )


async def test_a_quarantined_key_stays_unused_in_the_platform_s_project_and_nowhere_else(
    k: Keyed,
):
    await settled(k)
    carol = await member(k)
    kept = k.n8n.add_credential(PLATFORM_PROJECT, "jiraSoftwareCloudApi")
    hers = k.n8n.add_credential(k.n8n.personal_project(carol), "slackApi")
    await quarantined(k, kept, carol)
    await quarantined(k, hers, carol)
    removed = {r.id for r in (await k.sweep.sweep()).removed}
    assert kept not in removed and kept in k.n8n.credentials
    assert kept not in await k.keys.made(), "never the platform's"
    assert hers in removed, "kept only while it sits in the platform's"


async def test_the_daily_self_test_plants_a_key_the_next_sweep_removes(k: Keyed):
    await k.sweep.sweep()
    [planted] = [key for key in k.n8n.credentials if key.startswith("wab-test-")]
    assert k.n8n.credentials[planted]["type"] == PLANTED_KIND
    assert planted not in await k.keys.made()
    assert (await k.keys.tested())[0] is True, "planted, and the sweep is due"
    await k.sweep.sweep()
    assert planted not in k.n8n.credentials
    ok, says = await k.keys.tested()
    assert ok and "removed within a minute" in says
    await k.sweep.sweep()
    assert not [key for key in k.n8n.credentials if key.startswith("wab-test-")], "once a day"
    k.s.lab.h.advance(timedelta(days=1))
    await k.sweep.sweep()
    assert [key for key in k.n8n.credentials if key.startswith("wab-test-")], "the next day"


def test_the_self_test_line_says_when_a_planted_key_stayed():
    later = NOW + GONE_WITHIN + timedelta(seconds=1)
    assert key_test_line((NOW, None), later)[0] is False
    assert "still in n8n" in key_test_line((NOW, None), later)[1]
    assert key_test_line((NOW, NOW + timedelta(seconds=30)), later) == (
        True,
        f"the key planted at {NOW.isoformat()} was removed within a minute",
    )
    assert key_test_line((NOW, later), later)[0] is False
    assert key_test_line(None, NOW)[0] is False
    assert key_test_line((NOW, NOW), NOW + timedelta(days=2))[0] is False, "none planted lately"


async def test_a_platform_key_moved_out_of_its_project_is_deleted_and_made_again(k: Keyed):
    """A key never leaves the platform's project, so one found elsewhere was moved by someone."""
    await settled(k)
    carol = await member(k)
    k.n8n.credentials[GITHUB]["projectId"] = k.n8n.personal_project(carol)
    swept = await k.sweep.sweep()
    assert [(r.id, r.changed) for r in swept.removed] == [(GITHUB, True)]
    assert k.n8n.credentials[GITHUB]["projectId"] == PLATFORM_PROJECT


def with_slack(k: Keyed, workflow_id: str) -> None:
    """The workflow's draft and the version n8n runs both post in Slack with the platform's key."""
    workflow = k.n8n.workflows[workflow_id]
    block = {
        "id": "slack",
        "name": "Tell Slack",
        "type": "n8n-nodes-base.slack",
        "typeVersion": 2.7,
        "position": [900, 0],
        "parameters": {
            "select": "channel",
            "channelId": {"__rl": True, "value": "C1", "mode": "id"},
        },
        "credentials": {"slackApi": {"id": SLACK, "name": KEYS["slack"].name}},
    }
    workflow["nodes"].append(block)
    live = workflow["activeVersionId"]
    if live is not None:
        k.n8n.history[workflow_id][live]["nodes"].append(copy.deepcopy(block))


def slack_in(k: Keyed, workflow_id: str) -> dict[str, Any]:
    [block] = [n for n in k.n8n.workflows[workflow_id]["nodes"] if n["name"] == "Tell Slack"]
    return block


MEMBERS_KEY = "member-slack-key"
"""A key a member made in n8n, which the platform did not make."""


def with_a_member_s_key(workflow: dict[str, Any]) -> None:
    """n8n's Slack block naming a key the platform did not make, after the trigger: a stop n8n
    would run anyway, whatever the platform's first call says."""
    [block] = [n for n in workflow["nodes"] if n["name"] == "Tell Slack"]
    block["credentials"] = {"slackApi": {"id": MEMBERS_KEY, "name": "Carol's Slack"}}


async def finding(k: Keyed, use_case_id: str) -> tuple[str, str]:
    view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    return view["grade"], view["findings"][-1]


async def test_the_sweep_takes_off_every_live_version_at_home_n8n_would_run_unchecked(
    k: Keyed,
):
    """Named by a use case or not, however it got there. The use case is marked, never
    deleted."""
    await settled(k)
    carol = await member(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    clean, _ = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)
    k.n8n.publish_as(workflow_id, carol, with_a_member_s_key)
    swept = await k.sweep.sweep()
    assert swept.taken_off == (workflow_id,)
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert workflow_id in k.n8n.workflows, "never deleted"
    assert await finding(k, use_case_id) == ("cant_run", TAKEN_OFF)
    view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{clean}")).json()
    assert (view["grade"], view["findings"]) == ("can_run", [])


RENEWED = Putting(
    "slack",
    "Slack",
    "slackApi",
    {"accessToken": "renewed-for-tests"},
    "http://slack/api",
    None,
    "bob",
)


def keeps_what_operators_add(k: Keyed, secret: str = "a-test-sealing-secret") -> None:
    k.keys._vault = KeyBox(secret)  # pyright: ignore[reportPrivateUsage]


def on_create(
    k: Keyed, first: Callable[[], Awaitable[None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs `first` as the platform asks n8n to make a key it keeps, before n8n does."""
    api = k.keys._api  # pyright: ignore[reportPrivateUsage]
    assert api is not None
    create = api.create_credential

    async def made(*args: Any) -> Any:
        if not args[0].startswith((TRYING, "wab-test-")):
            await first()
        return await create(*args)

    monkeypatch.setattr(api, "create_credential", made)


async def test_a_sweep_that_looks_while_a_key_is_saved_leaves_its_workflows_on(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    """The save has deleted the old key in n8n and not made the new one yet."""
    keeps_what_operators_add(k)
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)
    spaces = k.sweep._n8n  # pyright: ignore[reportPrivateUsage]
    project, at_the_workflows, saving = spaces.platform_project, asyncio.Event(), asyncio.Event()

    async def once_the_save_is_halfway() -> str | None:
        at_the_workflows.set()
        await saving.wait()
        return await project()

    monkeypatch.setattr(spaces, "platform_project", once_the_save_is_halfway)
    sweeping = asyncio.create_task(k.sweep.sweep())
    await asyncio.wait_for(at_the_workflows.wait(), 5)
    taken_off: list[tuple[str, ...]] = []

    async def the_sweep_goes_on() -> None:
        assert SLACK not in k.n8n.credentials
        saving.set()
        taken_off.append((await asyncio.wait_for(sweeping, 5)).taken_off)

    on_create(k, the_sweep_goes_on, monkeypatch)

    assert isinstance((await k.keys.put(RENEWED)).tested, Passed)
    assert taken_off == [()]
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is not None
    view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (view["grade"], view["findings"]) == ("can_run", [])


async def test_a_saved_key_n8n_is_slow_to_take_leaves_its_workflows_on(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    """The save put the key on record and n8n did not make it, nor at the next sweep, as when the
    platform or n8n restarts then."""
    keeps_what_operators_add(k)
    await settled(k)
    _, workflow_id = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)

    async def not_now() -> None:
        raise N8nError("n8n is starting", 503)

    with monkeypatch.context() as down:
        on_create(k, not_now, down)
        assert isinstance((await k.keys.put(RENEWED)).tested, Passed)
        assert (await k.sweep.sweep()).taken_off == ()
        assert SLACK not in k.n8n.credentials
    assert (await k.sweep.sweep()).taken_off == ()
    assert k.n8n.credentials[SLACK]["data"]["accessToken"] == "renewed-for-tests"
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is not None


async def test_a_workflow_that_goes_live_with_a_new_key_as_the_sweep_looks_stays_on(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    await k.given({system: key for system, key in GIVEN.items() if system != "slack"})
    await settled(k)
    _, workflow_id = await in_the_platforms_project(k.s)
    spaces = k.sweep._n8n  # pyright: ignore[reportPrivateUsage]
    workflows_in = spaces.workflows_in

    async def just_after_a_deploy(project_id: str) -> Any:
        if SLACK not in k.n8n.credentials:
            await k.given(GIVEN)
            await k.keys.sweep()
            with_slack(k, workflow_id)
        return await workflows_in(project_id)

    monkeypatch.setattr(spaces, "workflows_in", just_after_a_deploy)
    assert (await k.sweep.sweep()).taken_off == ()


@pytest.mark.parametrize("why", ["n8n refuses it", "the platform can't open it"])
async def test_a_key_the_platform_can_t_put_back_takes_its_workflows_off(
    k: Keyed, monkeypatch: pytest.MonkeyPatch, why: str
):
    keeps_what_operators_add(k)
    await settled(k)
    assert isinstance((await k.keys.put(RENEWED)).tested, Passed)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)
    assert (await k.sweep.sweep()).taken_off == ()
    k.n8n.edit_credential(SLACK, accessToken="someone-elses")
    if why == "n8n refuses it":

        async def refuses() -> None:
            raise N8nError("not this one", 400)

        on_create(k, refuses, monkeypatch)
    else:
        keeps_what_operators_add(k, "another-test-sealing-secret")

    assert (await k.sweep.sweep()).taken_off == (workflow_id,)
    assert await finding(k, use_case_id) == ("cant_run", TAKEN_OFF)


async def runs(k: Keyed, use_case_id: str) -> httpx.Response:
    path = f"/api/v1/use-cases/{use_case_id}/runs"
    return await k.s.lab.call("alice", "POST", path, {"test": True}, template=RUNS_PATH)


async def test_no_test_run_starts_on_a_draft_n8n_would_run_unchecked(k: Keyed):
    """In the platform's project n8n lets the draft use every key there is."""
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)
    with_a_member_s_key(k.n8n.workflows[workflow_id])
    answer = await runs(k, use_case_id)
    assert answer.status_code == 409
    words = "“Tell Slack” uses a key the platform did not make."
    assert answer.json()["detail"] == STOPPED_TEST.format(found=words)
    slack_in(k, workflow_id)["credentials"] = {"slackApi": {"id": SLACK, "name": "Slack"}}
    assert (await runs(k, use_case_id)).status_code == 201


async def test_n8n_keeps_a_block_with_each_of_the_platform_s_keys_as_it_was_sent(k: Keyed):
    """16 Dec: no drafted workflow with n8n's own GitHub or Jira block could go live. The block
    named its key one way and n8n's store another, so n8n wrote its own name over the block's,
    and Deploy to live said "It changed since Deploy to live was pressed"."""
    await settled(k)
    sent: dict[str, Any] = {
        "name": "Reads with each key",
        "nodes": [
            *(
                {"name": spec.said, "type": spec.node_type, "parameters": {}}
                for spec in KEYS.values()
            ),
            {
                "name": "Ask Jira",
                "type": "n8n-nodes-base.httpRequest",
                "parameters": {},
                "credentials": {PAT: {"id": JIRA, "name": "Any name"}},
            },
        ],
        "connections": {},
        "settings": {},
    }
    keyed = attach_keys(sent, await k.keys.made())
    assert all(node.get("credentials") for node in keyed["nodes"])
    saved = await api_for(k.n8n).create(keyed)
    held = await api_for(k.n8n).workflow(saved.id)
    assert held is not None
    assert same_as_sent(keyed, held.document)


async def test_a_key_n8n_holds_under_an_older_name_is_made_again_once(k: Keyed):
    """An n8n from before the names were one holds "Jira, a System key". The block names it by
    id, so its workflows keep their key."""
    await settled(k)
    k.n8n.credentials[JIRA]["name"] = "Jira, a System key"
    await k.keys.sweep()
    assert k.n8n.credentials[JIRA]["name"] == "Jira"
    assert JIRA in await k.keys.made()
    k.n8n.calls.clear()
    assert await k.keys.sweep() == []
    assert not [c for c in k.n8n.calls if c.startswith("DELETE /api/v1/credentials/")]


async def test_one_sweep_at_a_time_so_none_deletes_a_key_another_is_making(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    """n8n holds a new key a moment before the platform records it. A sweep that looked then
    would take it for one the platform did not make, so the second waits for the first."""
    api = k.keys._api  # pyright: ignore[reportPrivateUsage]
    assert api is not None
    create = api.create_credential
    others: list[asyncio.Task[object]] = []

    async def slow(*args: Any) -> Any:
        made = await create(*args)
        if not others:
            others.append(asyncio.create_task(k.keys.sweep()))
            await asyncio.sleep(0.1)
        return made

    monkeypatch.setattr(api, "create_credential", slow)
    k.n8n.calls.clear()
    await k.keys.sweep()
    await asyncio.gather(*others)
    assert not [c for c in k.n8n.calls if c.startswith("DELETE /api/v1/credentials/")]
    assert await k.keys.sweep() == [], "each key is still as the platform made it"


async def test_a_test_run_is_held_to_the_draft_the_platform_checked(k: Keyed):
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    answer = await runs(k, use_case_id)
    assert answer.status_code == 201, answer.text
    async with k.s.lab.h.db.connection("orchestration") as conn:
        row = await (
            await conn.execute(
                "SELECT spec FROM orchestration.runs WHERE run_id = %s", (answer.json()["run_id"],)
            )
        ).fetchone()
    assert row is not None
    assert row["spec"]["n8n"]["draft_version"] == k.n8n.workflows[workflow_id]["versionId"]


async def test_a_version_naming_a_key_since_taken_out_does_not_go_back_on(k: Keyed):
    """Its grade was made with the keys the platform held then. It is checked again as it goes
    live."""
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)
    assert (await k.s.lab.move("alice", "pause", use_case_id)).status_code == 200
    await k.given({system: key for system, key in GIVEN.items() if system != "slack"})
    await k.sweep.sweep()
    assert SLACK not in await k.keys.made()
    resumed = await k.s.lab.move("alice", "resume", use_case_id)
    assert resumed.status_code == 409, resumed.text
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is None


async def test_the_sweep_takes_off_a_live_version_n8n_does_not_show_and_goes_on(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    await settled(k)
    shy, shy_workflow = await in_the_platforms_project(k.s)
    _, other = await in_the_platforms_project(k.s)
    k.n8n.publish_as(other, await member(k), a_member_s_key_after_with_slack(k, other))
    workflows = k.sweep._n8n  # pyright: ignore[reportPrivateUsage]
    kept = workflows.kept

    async def hides_one(workflow_id: str, version_id: str) -> Any:
        if workflow_id == shy_workflow:
            raise N8nError("n8n did not answer")
        return await kept(workflow_id, version_id)

    monkeypatch.setattr(workflows, "kept", hides_one)
    monkeypatch.setattr(workflows, "workflows_in", unlisted(workflows.workflows_in))
    swept = await k.sweep.sweep()
    assert set(swept.taken_off) == {shy_workflow, other}
    assert await finding(k, shy) == ("cant_run", TAKEN_OFF)


def a_member_s_key_after_with_slack(k: Keyed, workflow_id: str) -> Any:
    with_slack(k, workflow_id)
    return with_a_member_s_key


def unlisted(workflows_in: Any) -> Any:
    """n8n's list without each published version, so the sweep asks for it by itself."""

    async def listed(project_id: str) -> Any:
        return [replace(item, live=None) for item in await workflows_in(project_id)]

    return listed


async def test_a_version_n8n_does_not_show_stays_off_and_says_so(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    await settled(k)
    use_case_id, _ = await in_the_platforms_project(k.s)
    assert (await k.s.lab.move("alice", "pause", use_case_id)).status_code == 200
    drafts = k.s.lab.builder._n8n  # pyright: ignore[reportPrivateUsage]
    assert drafts is not None

    async def silent(*_: object) -> None:
        raise N8nError("n8n did not answer")

    monkeypatch.setattr(drafts, "kept", silent)
    resumed = await k.s.lab.move("alice", "resume", use_case_id)
    assert (resumed.status_code, resumed.json()["detail"]) == (503, NOT_SHOWN)


@contextlib.asynccontextmanager
async def held_row(k: Keyed, use_case_id: str) -> AsyncIterator[None]:
    """Another transaction holding the workflow's row, as every platform write does."""
    async with k.s.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "SELECT 1 FROM builder.use_cases WHERE use_case_id = %s FOR UPDATE", (use_case_id,)
        )
        yield


async def test_a_take_off_whose_mark_is_lost_to_a_restart_is_marked_from_state(
    k: Keyed, monkeypatch: pytest.MonkeyPatch
):
    """The sweep takes it off at 10:00:00, its mark waits too long on a held row, and the platform
    restarts at 10:00:30. On in the records and off in n8n, it is marked at the next sweep all the
    same, so it never shows as on and safe while it does not run (principle 7)."""
    monkeypatch.setattr(key_sweep, "MARK_WAIT", "SET LOCAL lock_timeout = '100ms'")
    await settled(k)
    carol = await member(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)
    k.n8n.publish_as(workflow_id, carol, with_a_member_s_key)
    async with held_row(k, use_case_id):
        assert (await k.sweep.sweep()).taken_off == (workflow_id,)
    view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert view["grade"] == "can_run", "not marked while its row was held"
    restarted = KeySweep(
        k.s.lab.h.db,
        k.keys,
        k.sweep._n8n,  # pyright: ignore[reportPrivateUsage]
        NO_ADDRESSES,
    )
    assert (await restarted.sweep()).taken_off == ()
    assert await finding(k, use_case_id) == ("cant_run", OFF_IN_N8N)


async def test_a_workflow_turned_off_on_purpose_is_not_marked(k: Keyed):
    """Paused, or never turned on, it is off in n8n because the records say so."""
    await settled(k)
    paused, paused_workflow = await in_the_platforms_project(k.s)
    assert (await k.s.lab.move("alice", "pause", paused)).status_code == 200
    draft, draft_workflow = await made(k.s.own, on=False)
    k.n8n.workflows[draft_workflow]["shared"] = [
        {"projectId": PLATFORM_PROJECT, "role": "workflow:owner"}
    ]
    for workflow_id in (paused_workflow, draft_workflow):
        assert k.n8n.workflows[workflow_id]["activeVersionId"] is None
    await k.sweep.sweep()
    for use_case_id in (paused, draft):
        view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
        assert (view["grade"], view["findings"]) == ("can_run", []), view


async def test_a_workflow_n8n_has_off_is_marked_until_it_is_live_again(k: Keyed):
    """Whoever took it off, the records say on, so it shows Needs a fix. Put back on, the mark
    goes."""
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    live = k.n8n.workflows[workflow_id]["activeVersionId"]
    k.n8n.workflows[workflow_id].update(activeVersionId=None, active=False)
    await k.sweep.sweep()
    assert await finding(k, use_case_id) == ("cant_run", OFF_IN_N8N)
    k.n8n.workflows[workflow_id].update(activeVersionId=live, active=True)
    await k.sweep.sweep()
    view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (view["grade"], view["findings"]) == ("can_run", [])


async def test_the_daily_self_test_plants_a_key_n8n_takes(k: Keyed):
    """n8n takes a key id of at most 16 letters, digits, underscores or hyphens. The planted key's
    was 17, so n8n refused every plant, and the health line blamed the sweep."""
    planted = await k.keys.plant()
    assert planted is not None and planted in k.n8n.credentials
    for key in (planted, *(spec.id for spec in KEYS.values())):
        assert re.fullmatch(r"[a-zA-Z0-9_-]{1,16}", key), key


async def test_a_plant_n8n_refuses_is_tried_again_and_the_health_line_says_so(
    k: Keyed, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """A failed create plants nothing on record, so the next minute's sweep plants again, and the
    health line says the plant failed, never that the sweep missed a key."""
    api = k.keys._api  # pyright: ignore[reportPrivateUsage]
    assert api is not None
    create = api.create_credential

    async def refused(credential_id: str, *args: Any) -> Any:
        if credential_id.startswith("wab-test-"):
            raise N8nError("n8n refused it", status=400)
        return await create(credential_id, *args)

    monkeypatch.setattr(api, "create_credential", refused)
    await k.sweep.sweep()
    assert "the sweep's daily self-test did not start: N8nError, n8n answered 400" in caplog.text
    ready, line = await k.keys.tested()
    assert (ready, line) == (False, PLANT_FAILED.format(why="n8n answered 400"))
    async with k.s.lab.h.db.connection("orchestration") as conn:
        rows = await (await conn.execute("SELECT 1 FROM orchestration.n8n_key_tests")).fetchall()
    assert rows == [], "nothing planted is on record"
    monkeypatch.setattr(api, "create_credential", create)
    k.s.lab.h.advance(timedelta(minutes=1))
    await k.sweep.sweep()
    assert [key for key in k.n8n.credentials if key.startswith("wab-test-")], "planted again"
    await k.sweep.sweep()
    assert (await k.keys.tested())[0], "and the sweep removed it"


async def test_a_workflow_n8n_did_not_take_off_is_marked_and_tried_again(k: Keyed):
    """n8n answers 502 to the unpublish, so the workflow still runs unchecked. It is marked, never
    shown as on and safe, and the next sweep takes it off."""
    await settled(k)
    carol = await member(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    with_slack(k, workflow_id)
    k.n8n.publish_as(workflow_id, carol, with_a_member_s_key)
    k.n8n.unpublish_answers = [502]
    assert (await k.sweep.sweep()).taken_off == ()
    assert k.n8n.workflows[workflow_id]["activeVersionId"] is not None
    assert await finding(k, use_case_id) == ("cant_run", STILL_ON)
    assert (await k.sweep.sweep()).taken_off == (workflow_id,)
    assert await finding(k, use_case_id) == ("cant_run", TAKEN_OFF)


async def test_a_workflow_marked_off_in_n8n_and_then_paused_loses_that_mark(k: Keyed):
    """Its words are for a workflow that is on here. Paused, it is off on purpose."""
    await settled(k)
    use_case_id, workflow_id = await in_the_platforms_project(k.s)
    k.n8n.workflows[workflow_id].update(activeVersionId=None, active=False)
    await k.sweep.sweep()
    assert await finding(k, use_case_id) == ("cant_run", OFF_IN_N8N)
    assert (await k.s.lab.move("alice", "pause", use_case_id)).status_code == 200
    await k.sweep.sweep()
    view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (view["grade"], view["findings"]) == ("can_run", [])


@pytest.mark.parametrize("state", ["paused", "draft"])
async def test_a_workflow_off_here_that_n8n_runs_unchecked_is_taken_off_with_no_mark(
    k: Keyed, state: str
):
    """The records say it is off, so once n8n has it off too, nothing is wrong to show."""
    await settled(k)
    carol = await member(k)
    if state == "paused":
        use_case_id, workflow_id = await in_the_platforms_project(k.s)
        assert (await k.s.lab.move("alice", "pause", use_case_id)).status_code == 200
    else:
        use_case_id, workflow_id = await made(k.s.own, on=False)
        k.n8n.workflows[workflow_id]["shared"] = [
            {"projectId": PLATFORM_PROJECT, "role": "workflow:owner"}
        ]
    with_slack(k, workflow_id)
    k.n8n.publish_as(workflow_id, carol, with_a_member_s_key)
    assert (await k.sweep.sweep()).taken_off == (workflow_id,)
    view = (await k.s.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert TAKEN_OFF not in view["findings"], view
