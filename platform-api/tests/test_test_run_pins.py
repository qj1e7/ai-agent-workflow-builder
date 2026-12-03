"""A test run runs only with the pins the platform checked (DG-PIN's review, DG10). n8n keeps a
draft's version id when only its pinned output changes, so the start holds the run to a digest of
the pins as well as to the version id. Once DG10 lets n8n's own write blocks be deployed, the pins
are all that keeps such a block from running for real in a test run."""

from dataclasses import replace

import pytest

from platform_api.orchestration import pins_digest
from tests.test_n8n_engine import OWN, WORKFLOW, Engine, e

pytestmark = pytest.mark.anyio

__all__ = ["e"]


async def test_safety_a_test_run_starts_only_with_the_pins_the_platform_checked(e: Engine):
    target = OWN.n8n
    assert target is not None
    draft = e.records.workflows[WORKFLOW]
    checked = replace(
        OWN,
        stops_at_gate=True,
        n8n=replace(target, draft_version=draft["versionId"], draft_pins=pins_digest(draft)),
    )
    draft["pinData"] = {"Read release": [{"json": {"made": "up"}}]}
    await e.start(checked)
    await e.tick()
    assert e.records.draft_runs == [], "a pin edited in n8n since the check keeps the version id"

    await e.start(
        replace(
            checked,
            n8n=replace(target, draft_version=draft["versionId"], draft_pins=pins_digest(draft)),
        )
    )
    await e.tick()
    assert len(e.records.draft_runs) == 1
