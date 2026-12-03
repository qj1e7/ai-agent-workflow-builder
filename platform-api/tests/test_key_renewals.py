"""A renewed key pauses nothing (ADR 0061, section 4, as the lead kept it on 4 Dec 2026, after
the Fable review of DG9, M4). Each workflow whose deploy record names the system, and each run of
that version, says who renewed the key and when, quietly."""

from datetime import datetime, timedelta

import pytest

from platform_api.builder.deploys import Renewal
from tests.test_deploys import Renewed
from tests.test_n8n_lifecycle import made
from tests.test_n8n_versions import Versions, lab, on_n8n, v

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
