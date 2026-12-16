"""Whether a failed block stopped on its own error, as n8n's record reports it (walk 7, blocker).

The cause is inside the workflow when n8n says a block failed in its own code or in one of its
settings, an expression in one included. It is read from what failed, never from whether a retry
may go: every block failure can be retried, and a broken block can still be fixed.

golden/n8n_executions/code_failed.json is n8n's own record of run_01M90HSP164NRWRKRBVZZFBYE1 on
the team lead's stack (execution 83, 4 Dec 2026), with its start nonce and resume token kept out.
golden/n8n_executions/block_errors.json holds the error n8n 2.42.6 recorded for each case of the
W9a spike, which ran each failing block once in a throwaway n8n, without the stack trace."""

import json
from pathlib import Path
from typing import Any

import pytest

from platform_api.monitoring.events import RunFailedData
from platform_api.monitoring.troubleshooter import answers, explain_failure, inside_the_workflow
from platform_api.orchestration.n8n_calls import FailedExecution, block_failure
from platform_api.orchestration.runs import Stage, failed_data
from platform_api.shared import N8nExecutionId
from tests.fake_n8n import FakeN8n
from tests.test_n8n_api import failures_for

pytestmark = pytest.mark.anyio

KEPT = Path(__file__).parent / "golden" / "n8n_executions"
CODE_BLOCK = "Code in JavaScript"


def kept_record() -> dict[str, Any]:
    return json.loads((KEPT / "code_failed.json").read_text())


def spike_cases() -> dict[str, dict[str, Any]]:
    return json.loads((KEPT / "block_errors.json").read_text())


def record_of(block: dict[str, Any], error: dict[str, Any], execution_id: str = "84"):
    """An execution record as n8n 2.42.6's API gives it, around one block's own recorded error:
    the error ends the execution, and n8n's saved stack starts at the block that failed."""
    name = block["name"]
    return {
        "id": execution_id,
        "workflowId": "wf1",
        "status": "error",
        "mode": "webhook",
        "workflowVersionId": "v1",
        "data": {
            "resultData": {
                "error": error,
                "runData": {name: [{"executionStatus": "error", "error": error}]},
                "lastNodeExecuted": name,
            },
            "executionData": {"nodeExecutionStack": [{"node": block}]},
        },
        "workflowData": {"nodes": [block], "connections": {}},
    }


async def failed_in(record: dict[str, Any]) -> FailedExecution:
    n8n = FakeN8n()
    n8n.executions[str(record["id"])] = record
    failed = await failures_for(n8n).failure(N8nExecutionId(str(record["id"])))
    assert isinstance(failed, FailedExecution)
    return failed


async def stop_of(record: dict[str, Any]) -> RunFailedData:
    """The run_failed event the platform writes for this record, by the production path."""
    failed = await failed_in(record)
    return failed_data(Stage.WORKING, block_failure(failed, read_anything=True, refused_read=False))


async def expression_stop(block: dict[str, Any]) -> RunFailedData:
    """The block stopped on an expression that names a block the workflow no longer has, as n8n
    2.42.6 recorded it (spike case x-http-expr-missing-node)."""
    error = spike_cases()["x-http-expr-missing-node"]["error"]
    return await stop_of(record_of(block, error))


@pytest.mark.parametrize("case", sorted(spike_cases()))
async def test_n8n_s_own_record_says_whether_a_block_failed_on_its_own_error(case: str):
    given = spike_cases()[case]
    failed = await failed_in(record_of(given["block"], given["error"]))
    assert failed.own_error == given["own_error"]


@pytest.mark.parametrize(
    ("earlier", "status", "may"),
    [
        (("n8n-nodes-base.github", 1.1), "success", True),
        (("n8n-nodes-base.github", 1.1), "error", False),
        (("n8n-nodes-base.httpRequest", 4.2), "success", True),
        (("n8n-nodes-base.aBlockNobodyClassed", 1), "success", True),
        (("n8n-nodes-base.set", 3.4), "success", False),
        (("n8n-nodes-base.scheduleTrigger", 1.2), "success", False),
        (("CUSTOM.wabRead", 1), "success", False),
    ],
)
async def test_n8n_s_record_says_whether_its_own_blocks_may_have_read_before_the_stop(
    earlier: tuple[str, float], status: str, may: bool
):
    """#554: "Stopped before it read anything" showed after n8n's GitHub block had read. Our own
    block's read is in the platform's record of its calls, so it isn't counted here."""
    case = spike_cases()["x-http-expr-missing-node"]
    record = record_of(case["block"], case["error"])
    node_type, version = earlier
    before = {"name": "Before", "type": node_type, "typeVersion": version, "parameters": {}}
    record["workflowData"]["nodes"].append(before)
    record["data"]["resultData"]["runData"]["Before"] = [{"executionStatus": status}]
    assert (await failed_in(record)).may_have_read == may


@pytest.mark.parametrize("change", ["looped", "cancelled", "crashed with no data", "no workflow"])
async def test_a_record_that_can_t_show_nothing_was_read_never_says_so(change: str):
    """Review of #554: each of these read "Stopped before it read anything"."""
    case = spike_cases()["x-http-expr-missing-node"]
    record = record_of(case["block"], case["error"])
    reads = {"name": "Reads", "type": "n8n-nodes-base.github", "typeVersion": 1.1}
    record["workflowData"]["nodes"].append({**reads, "parameters": {}})
    ran = record["data"]["resultData"]
    match change:
        case "looped":
            passes = [{"executionStatus": "success"}, {"executionStatus": "error"}]
            ran["runData"] = {"Reads": passes}
        case "cancelled":
            record["status"] = "canceled"
            del ran["error"]
            ran["lastNodeExecuted"] = "Reads"
            ran["runData"] = {"Before": [{"executionStatus": "success"}]}
            stack = [{"node": record["workflowData"]["nodes"][1]}]
            record["data"]["executionData"]["nodeExecutionStack"] = stack
        case "crashed with no data":
            record["status"] = "crashed"
            record["data"] = {"resultData": {"runData": {}}}
        case _:
            del record["workflowData"]
    assert (await failed_in(record)).may_have_read


async def test_a_code_block_s_unnamed_error_is_its_own_only_when_n8n_checked_what_it_returned():
    """n8n names no error it raised itself (UserError), so the name alone can't tell them apart.
    Its check of what the code returned is in the code (spike case code-bad-return, and the
    check's other words in n8n 2.42.6's Code/result-validation.js). A Python runner that isn't
    there is not, though n8n raises it the same way."""
    block = spike_cases()["code-bad-return"]["block"]
    for message in (
        "Code doesn't return items properly",
        "Code doesn't return an object [item 0]",
        "Code doesn't return a single object [item 2]",
        "A 'json' property isn't an object [item 0]",
        "A 'binary' property isn't a dictionary",
        "Unknown top-level item key: tag [item 0]",
        "Invalid output format [item 1]",
    ):
        error = {"level": "info", "shouldReport": False, "tags": {}, "message": message}
        assert (await failed_in(record_of(block, error))).own_error == "code", message
    for message in ("Python runner unavailable: Python 3 is missing from this system", ""):
        error = {"level": "info", "shouldReport": False, "tags": {}, "message": message}
        assert (await failed_in(record_of(block, error))).own_error is None, message
    http = spike_cases()["http-bad-url"]["block"]
    said = {"level": "info", "tags": {}, "message": "Code doesn't return items properly"}
    assert (await failed_in(record_of(http, said))).own_error is None, "only a Code block's"


async def test_our_block_s_own_expression_is_its_own_error_and_its_platform_words_are_not():
    """n8n reads our blocks' settings before they run, so an expression that fails there is the
    block's own. Our blocks' own failures are the platform's words: an outage of the platform or
    a call it refused, never a setting."""
    propose = {"name": "Propose a ticket", "type": "CUSTOM.wabProposeChange", "typeVersion": 1}
    assert (await expression_stop(propose)).own_error == "setting"
    platform_down = {
        "name": "NodeOperationError",
        "message": "Our platform did not answer. n8n tries again if this block has retries on.",
        "node": propose,
    }
    assert (await failed_in(record_of(propose, platform_down))).own_error is None


async def test_the_kept_run_s_code_block_stopped_on_its_own_code():
    failed = await failed_in(kept_record())
    assert failed.node == CODE_BLOCK
    assert failed.block is not None and failed.block["type"] == "n8n-nodes-base.code"
    assert failed.own_error == "code"


async def test_the_kept_run_can_be_retried_and_its_cause_is_inside_the_workflow():
    """Walk 7: its run_failed event said retryable, and Fix it for me answered that the cause
    isn't in the workflow. Both can be true: a retry may go, and the code can be fixed."""
    stop = await stop_of(kept_record())
    assert stop.model_dump(exclude={"own_error"}) == {
        "stage": "working",
        "reason": "WorkflowNodeError",
        "retryable": True,
        "message": f"“{CODE_BLOCK}” failed in n8n: Cannot read properties of undefined "
        "(reading 'map') [line 4].",
        "block": CODE_BLOCK,
        "live_check": None,
        "nobody_asked": False,
    }
    assert stop.own_error == "code"
    assert inside_the_workflow(stop)
    assert answers(stop).retry.possible


async def test_the_kept_run_s_details_name_the_block_and_where_n8n_says_the_error_is():
    """Walk 7: the Details said "A workflow node could not reach the platform, or the workflow
    was changed in a way that breaks it.", which was untrue for this run."""
    advice = explain_failure(await stop_of(kept_record()))
    assert advice.likely_cause == (
        f"n8n stopped the run at “{CODE_BLOCK}”, on an error in the block’s own code."
    )


async def test_a_block_that_failed_on_an_answer_from_where_it_called_is_not_inside():
    """An outage or a refusal from where a block called can't be fixed in the workflow."""
    for case in ("http-503", "http-401", "http-unreachable", "x-code-http-503"):
        given = spike_cases()[case]
        stop = await stop_of(record_of(given["block"], given["error"]))
        assert stop.retryable and stop.own_error is None, case
        assert not inside_the_workflow(stop), case
