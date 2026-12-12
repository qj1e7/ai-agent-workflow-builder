"""A test run runs only with the pins the platform checked (DG-PIN's review, DG10). n8n keeps a
draft's version id when only its pinned output changes, so the start holds the run to a digest of
the pins as well as to the version id. Once DG10 lets n8n's own write blocks be deployed, the pins
are all that keeps such a block from running for real in a test run."""

from dataclasses import replace

import httpx
import pytest

from platform_api.orchestration import pins_digest
from platform_api.orchestration.n8n_starts import N8nStarts
from platform_api.orchestration.runs import Failed
from platform_api.shared import DRAFT_CHANGED, RunId
from tests.test_n8n_api import api_for
from tests.test_n8n_engine import OWN, WORKFLOW, Engine, e
from tests.test_n8n_lifecycle import made
from tests.test_n8n_versions import Versions, lab, v

pytestmark = pytest.mark.anyio

__all__ = ["e", "lab", "v"]


async def test_safety_a_test_run_starts_only_with_the_pins_the_platform_checked(e: Engine):
    target = OWN.n8n
    assert target is not None
    draft = e.records.workflows[WORKFLOW]
    checked = replace(
        OWN,
        stops_at_gate=True,
        n8n=replace(
            target, draft_version=draft["versionId"], draft_pins=pins_digest(draft.get("pinData"))
        ),
    )
    draft["pinData"] = {"Read release": [{"json": {"made": "up"}}]}
    refused = await e.start(checked)
    await e.tick()
    assert e.records.draft_runs == [], "a pin edited in n8n since the check keeps the version id"
    stopped = await e.state(refused)
    assert isinstance(stopped, Failed) and stopped.failure.message.endswith(DRAFT_CHANGED)
    assert not stopped.failure.retryable, "a retry runs the same check, so it never passes"

    await e.start(
        replace(
            checked,
            n8n=replace(
                target,
                draft_version=draft["versionId"],
                draft_pins=pins_digest(draft.get("pinData")),
            ),
        )
    )
    await e.tick()
    assert len(e.records.draft_runs) == 1


async def test_a_test_run_starts_on_the_pins_the_platform_checked_when_nothing_changed(
    v: Versions,
):
    """Walk 4, major 3: a version with blocks the platform pinned for its test run never started.
    The check and the start must read the same pins from the same draft."""
    use_case_id, workflow_id = await made(v.own, on=True)
    v.n8n.workflows[workflow_id]["pinData"] = {
        "Get practice releases": [{"json": {"skipped": "Get practice releases skipped."}}]
    }
    started = await v.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs", {"test": True})
    assert started.status_code == 201, started.text
    run_id = RunId(started.json()["run_id"])
    run = await v.own.lab.h.orchestrator.get_run(run_id)
    assert run is not None and run.record.spec.n8n is not None
    starts = N8nStarts(v.own.lab.h.db, api_for(v.n8n), "http://n8n", None, httpx.AsyncClient())

    execution = await starts.start(run_id, run.record.spec.n8n, "test")

    assert execution is not None
    assert [ran for ran, _ in v.n8n.draft_runs] == [workflow_id]
    await starts.close()
