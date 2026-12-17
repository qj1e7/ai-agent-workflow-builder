"""A renewed key pauses nothing (ADR 0061, section 4, as the lead kept it on 4 Dec 2026, after
the Fable review of DG9, M4). Each workflow whose deploy record names the system, and each run of
that version, says who renewed the key and when, quietly."""

from datetime import datetime, timedelta

import pytest

from platform_api.builder.deploys import Renewal
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n_credentials import PlatformKeys, Putting
from platform_api.shared import RunId
from tests.fake_n8n import FakeN8n
from tests.invariants.test_only_deployed_runs import first_call
from tests.test_deploys import Renewed
from tests.test_n8n_access import PLATFORM_PROJECT
from tests.test_n8n_api import api_for
from tests.test_n8n_lifecycle import made, version_row
from tests.test_n8n_versions import Versions, lab, on_n8n, v
from tests.test_system_keys import ADDRESSES, Outside

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]


async def pressed_at(v: Versions, use_case_id: str) -> datetime:
    async with v.own.lab.h.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT pressed_at FROM builder.deploys WHERE use_case_id = %s AND state = 'on'",
                (use_case_id,),
            )
        ).fetchone()
    assert row is not None
    return row["pressed_at"]


async def test_a_workflow_says_whose_key_was_renewed_after_its_version_was_deployed(v: Versions):
    use_case_id, _ = await made(v.own, on=True)
    deployed = await pressed_at(v, use_case_id)
    after, before = deployed + timedelta(minutes=5), deployed - timedelta(hours=1)
    renewed = {
        "Jira": Renewal("Carol", after),
        "GitHub": Renewal("Alice", before),
        "Slack": Renewal("Bob", after),
    }
    on_n8n(v.own.lab, v.n8n, v.requests, systems=Renewed(renewed))

    view = await v.view(use_case_id)

    assert view["state"] == "on", "a renewal pauses nothing"
    assert [
        (k["system"], k["by"], datetime.fromisoformat(k["at"])) for k in view["keys_renewed"]
    ] == [("Jira", "Carol", after)], "GitHub's came before the deploy, and it uses no Slack"


def jira_key(by: str) -> Putting:
    data = {"domain": "https://jira.example.test", "email": "bot@example.test", "apiToken": by}
    return Putting(
        "jira",
        "Jira",
        "jiraSoftwareCloudApi",
        data,
        "https://jira.example.test",
        "bot@example.test",
        by,
    )


def github_key(by: str) -> Putting:
    data = {"server": "https://api.github.com", "user": "", "accessToken": by}
    return Putting("github", "GitHub", "githubApi", data, "https://api.github.com", None, by)


async def test_a_run_s_log_says_a_key_was_renewed_after_its_version_was_deployed(v: Versions):
    """Our API reads the renewal from System keys itself at the run's first call, and the record
    the call found says which systems the version uses and when it was deployed."""

    async def home() -> str:
        return PLATFORM_PROJECT

    h = v.own.lab.h
    keys = PlatformKeys(
        h.db,
        api_for(FakeN8n()),
        {},
        KeyBox("a-test-sealing-secret"),
        home,
        outside=Outside().client(),
        addresses=ADDRESSES,
    )
    await keys.put(github_key("alice"))
    await keys.put(github_key("bob"))
    h.advance(timedelta(minutes=1))
    use_case_id, workflow_id = await made(v.own, on=True)
    stored = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    h.advance(timedelta(minutes=5))
    await keys.put(jira_key("alice"))
    await keys.put(jira_key("carol"))

    answer, _ = await first_call(v, workflow_id, "trigger", stored)

    assert (answer.status_code, answer.json()) == (200, {"goes_on": True}), "it pauses nothing"
    [run] = await v.own.lab.runs()
    events = await h.log.read_after(RunId(run["run_id"]), 0)
    assert [(e.kind, e.summary) for e in events if e.kind == "key_renewed"] == [
        (
            "key_renewed",
            "Jira’s key was renewed by Carol on 3 Nov, 10:20, after this version was deployed.",
        )
    ], "GitHub's renewal came before the deploy"
