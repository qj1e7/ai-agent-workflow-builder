"""Ask by risk on a change to a live workflow (ADR 0070, section 4): the level is the whole new
version's, so a change that only reads now goes live with nobody asked, and one that still writes
waits for an Approver."""

from typing import Any

import pytest

from platform_api.builder.changes import NOT_NEEDED
from platform_api.builder.deploys import Passed
from tests.support import ask_by_risk
from tests.test_changes import ChangeLab, at_seven_thirty, c, lab, v

pytestmark = pytest.mark.anyio

__all__ = ["c", "lab", "v"]


def only_reads(workflow: dict[str, Any]) -> None:
    """The trigger and what reads stay, and everything after them goes."""
    keep = ("scheduleTrigger", ".wabRead")
    workflow["nodes"] = [n for n in workflow["nodes"] if n["type"].endswith(keep)]
    names = {n["name"] for n in workflow["nodes"]}
    workflow["connections"] = {
        name: {"main": [[w for w in wires if w["node"] in names] for wires in outs["main"]]}
        for name, outs in workflow["connections"].items()
        if name in names
    }


async def test_a_change_to_a_version_that_only_reads_goes_live_with_nobody_asked(c: ChangeLab):
    """The level is the whole new version's, not what changed in it: the live one writes."""
    use_case_id, _ = await c.live()
    await ask_by_risk(c.control)
    change = await c.open(use_case_id)
    c.edit(change, only_reads)
    done = await c.done(change)
    assert (done["needs"]["approvers"], done["needs"]["level"]) == (0, "reads_and_reports")

    pressed = await c.deploy(done)
    assert (pressed["state"], pressed["said"], pressed["approval_id"]) == (
        "approved",
        NOT_NEEDED,
        None,
    )
    c.trials.answer = Passed()
    await c.work()

    assert (await c.change(change["change_id"]))["state"] == "live"
    assert await c.approvals.latest(change["change_id"]) is None


async def test_a_change_that_still_writes_waits_under_ask_by_risk(c: ChangeLab):
    use_case_id, _ = await c.live()
    await ask_by_risk(c.control)
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    done = await c.done(change)
    assert done["needs"]["approvers"] == 1
    assert (await c.deploy(done))["state"] == "sent"


async def test_a_waiting_change_goes_at_once_only_when_it_needs_nobody_now(c: ChangeLab):
    _, _, reads = await c.sent(only_reads)
    await ask_by_risk(c.control)
    shown = await c.change(reads["change_id"])
    assert (shown["state"], shown["can_deploy"], shown["needs"]["approvers"]) == ("sent", True, 0)
    assert (await c.deploy(shown))["state"] == "approved"


async def test_a_waiting_change_that_writes_keeps_waiting_under_ask_by_risk(c: ChangeLab):
    _, _, writes = await c.sent()
    await ask_by_risk(c.control)
    shown = await c.change(writes["change_id"])
    assert (shown["state"], shown["can_deploy"], shown["needs"]["approvers"]) == ("sent", False, 1)
    assert (await c.press(shown)).status_code == 409
