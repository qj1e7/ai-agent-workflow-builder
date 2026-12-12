"""Spike DG-S2 only: patches platform-api in the dgs2 stack, never in the product.

Python imports this file at start because compose.harness.yaml puts its folder on PYTHONPATH.
Each patch is off until its flag file is in /flags, read on every call, so one stack can run the
code at its commit and the spike's design one after the other:

- checker_off: the safety checker refuses no test run (`builder.service.unchecked` finds nothing),
  as after DG10, where a finding is a risk note. Without it no test run of a version with n8n's
  own write blocks starts.
- digest: at a run's first call, the execution's workflowData (from the same
  GET /api/v1/executions/{id}?includeData=true the call already makes) is checked against what
  the platform recorded for that n8n version, two ways, and one HARNESS_DIGEST line logs both
  with their timings:
  - run_digest of workflowData against the recorded digest (builder/versions.py:507), the check
    the plan named;
  - workflowData's settings against the recorded document's settings, both as n8n runs with
    them (versions._settings). The version is already the one recorded, since the row is found
    by n8n's workflowVersionId, and n8n changes that id with any change to a block or a wire.
  A run whose settings differ is a version we don't know, so it stops with VERSION_FAILED.
- would_make: a test run's write with no Ask before it ends the test as passed. Our API answers
  200 with made 0, of N and test true, and the run ends as test_passed with the words "Test run
  passed. It would make N changes. Nothing was written."

Every call to our blocks' API also logs one HARNESS_CALL line with its kind and milliseconds.
"""

import contextvars
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("harness")
FLAGS = "/flags"
_SEEN: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "harness_digest", default=None
)


def on(flag: str) -> bool:
    return os.path.exists(os.path.join(FLAGS, flag))


def say(kind: str, fields: dict[str, Any]) -> None:
    print(f"{kind} {json.dumps(fields, sort_keys=True)}", flush=True)


def _patch_checker() -> None:
    from platform_api.builder import service

    built = service.unchecked

    def unchecked(document: Any, keys: Any) -> tuple[Any, ...]:
        return () if on("checker_off") else built(document, keys)

    service.unchecked = unchecked


def _patch_digest() -> None:
    from platform_api.builder.n8n_facts import BuilderWorkflowFacts
    from platform_api.builder.versions import _settings, run_digest
    from platform_api.orchestration import n8n

    built_execution = n8n.N8nExecutions.execution
    built_version = BuilderWorkflowFacts.version

    async def execution(self: Any, execution_id: Any) -> Any:
        if not on("digest"):
            return await built_execution(self, execution_id)
        started = time.perf_counter()
        response = await self._api._public(
            "GET", f"/executions/{execution_id}", params={"includeData": "true"}
        )
        if response.status_code == 404:
            return None
        parsed = n8n._parse(n8n._ExecutionOut, n8n._expect(response))
        record = n8n._record_of(parsed)
        fetched = time.perf_counter()
        digest = None if parsed.workflow_data is None else run_digest(parsed.workflow_data)
        digested = time.perf_counter()
        _SEEN.set(
            {
                "execution": str(execution_id),
                "workflow": record.workflow_id,
                "version": record.version_id,
                "mode": record.mode,
                "status": record.status,
                "has_workflow_data": parsed.workflow_data is not None,
                "digest": digest,
                "settings": _settings((parsed.workflow_data or {}).get("settings")),
                "fetch_ms": round((fetched - started) * 1000, 2),
                "digest_ms": round((digested - fetched) * 1000, 2),
            }
        )
        if record.status not in n8n.VOUCHED:
            return None
        return n8n._facts(record)

    async def version(self: Any, n8n_workflow_id: str, version_id: str) -> Any:
        found = await built_version(self, n8n_workflow_id, version_id)
        seen = _SEEN.get()
        if (
            not on("digest")
            or seen is None
            or (seen["workflow"], seen["version"])
            != (
                n8n_workflow_id,
                version_id,
            )
        ):
            return found
        started = time.perf_counter()
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT v.digest, v.document->'settings' AS settings"
                    " FROM builder.use_case_versions v JOIN builder.use_cases u"
                    " ON u.use_case_id = v.use_case_id"
                    " WHERE u.n8n_workflow_id = %s AND v.n8n_version_id = %s"
                    " ORDER BY v.version DESC LIMIT 1",
                    (n8n_workflow_id, version_id),
                )
            ).fetchone()
        recorded = None if row is None else row["digest"]
        settings_match = row is not None and _settings(row["settings"]) == seen["settings"]
        looked = time.perf_counter()
        stopped = found is not None and row is not None and not settings_match
        say(
            "HARNESS_DIGEST",
            {
                **{k: v for k, v in seen.items() if k != "settings"},
                "recorded": recorded,
                "match": recorded is not None and recorded == seen["digest"],
                "settings_match": settings_match,
                "settings_ran": seen["settings"],
                "lookup_ms": round((looked - started) * 1000, 2),
                "stopped": stopped,
            },
        )
        _SEEN.set(None)
        return None if stopped else found

    n8n.N8nExecutions.execution = execution
    BuilderWorkflowFacts.version = version


@dataclass(frozen=True)
class WouldMake:
    count: int


def _patch_would_make() -> None:
    from fastapi.responses import JSONResponse

    from platform_api.orchestration import n8n_call_service as calls
    from platform_api.orchestration import n8n_calls_http as http
    from platform_api.orchestration.runs import (
        PLATFORM,
        Moved,
        Outcome,
        PendingEvent,
        RunSucceededData,
        Succeeded,
        Working,
        _workflow_proposed,
    )
    from platform_api.shared import ProposalId, new_id

    built_admit = calls.NodeCalls._admit_write
    built_answered = http._answered

    async def _admit_write(self: Any, uow: Any, call: Any, gateway: Any) -> Any:
        if not on("would_make"):
            return await built_admit(self, uow, call, gateway)
        linked = await self._linked_run(uow, call)
        if not isinstance(linked, str):
            return linked
        record = await self._store.load_run(uow, linked, lock=True)
        state = record.state
        test = record.spec.stops_at_gate or await self._book.started_as_test(uow, linked)
        if not (test and isinstance(state, Working) and state.execution == call.execution_id):
            return await built_admit(self, uow, call, gateway)
        actions, left_out = await self._still_to_make(uow, record)
        unread = await self._watch.unread(uow, record)
        proposal = calls.Proposal(
            ProposalId(new_id("prp")), record.run_id, actions, calls.digest(actions)
        )
        lines = tuple(calls.describe(action) for action in actions)
        words = (
            f"Test run passed. It would make {len(actions)} "
            f"change{'' if len(actions) == 1 else 's'}. Nothing was written."
        )
        passed = PendingEvent(
            PLATFORM,
            "run_succeeded",
            words,
            RunSucceededData(outcome=Outcome.TEST_PASSED.value),
        )
        moved = Moved(
            Succeeded(state.run_id, Outcome.TEST_PASSED, (), unread),
            (_workflow_proposed(proposal.id, proposal.digest, lines, left_out), passed),
        )
        if actions:
            await self._store.insert_proposal(uow, proposal)
        await self._commit(uow, record, moved)
        say("HARNESS_WOULD_MAKE", {"run": record.run_id, "would_make": len(actions)})
        return WouldMake(len(actions))

    def _answered(result: Any) -> Any:
        if isinstance(result, WouldMake):
            body = {"made": 0, "of": result.count, "results": [], "test": True}
            return JSONResponse(status_code=200, content=body)
        return built_answered(result)

    calls.NodeCalls._admit_write = _admit_write
    http._answered = _answered


def _patch_timing() -> None:
    from platform_api.orchestration import n8n_call_service as calls

    built_call = calls.NodeCalls.call

    async def call(self: Any, node_call: Any) -> Any:
        started = time.perf_counter()
        try:
            return await built_call(self, node_call)
        finally:
            say(
                "HARNESS_CALL",
                {
                    "kind": node_call.kind,
                    "node": node_call.node_name,
                    "execution": str(node_call.execution_id),
                    "ms": round((time.perf_counter() - started) * 1000, 2),
                    "digest_flag": on("digest"),
                },
            )

    calls.NodeCalls.call = call


def _serving() -> bool:
    """Only the server is patched. PYTHONPATH reaches every python in the container, its health
    check too, which must not wait for platform_api to load."""
    try:
        with open("/proc/self/cmdline", "rb") as cmdline:
            return b"uvicorn" in cmdline.read()
    except OSError:
        return False


if _serving():
    for _patch in (_patch_checker, _patch_digest, _patch_would_make, _patch_timing):
        try:
            _patch()
            say("HARNESS_PATCHED", {"patch": _patch.__name__})
        except Exception as error:  # the stack still starts, and the log says which is missing
            say("HARNESS_PATCH_FAILED", {"patch": _patch.__name__, "error": repr(error)})
