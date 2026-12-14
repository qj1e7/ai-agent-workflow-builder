"""A scheduled run the live check stopped at its first call (ADR 0067, section 5): Jira project
MOCK now needs Component/s on new tickets, so the run is recorded and stops before any block of
the workflow runs, and it can be retried. And Bob's yes on a run waiting at Ask an Approver, which
the same change keeps from being taken (section 6)."""

from datetime import UTC, datetime

from platform_api.contracts.stories import (
    USE_CASE_ID,
    USE_CASE_NAME,
    USER_ALICE,
    WORKFLOW,
    Story,
    Timeline,
)
from platform_api.monitoring.events import (
    ExecutionLinked,
    ExecutionLinkedData,
    LiveCheckAsked,
    LiveCheckStopped,
    RunCreated,
    RunCreatedData,
    RunFailed,
)
from platform_api.orchestration import live_check_words
from platform_api.orchestration.approvals import Refusal
from platform_api.orchestration.http import RefusalOut
from platform_api.orchestration.live_check_run_start import StartChecked, Stopping
from platform_api.orchestration.runs import Failure, FailureReason, Stage, run_failed
from platform_api.shared import RunId, UserId
from platform_api.wire import WireModel

STOPPED = Story("live-check", RunId("run_01JBC"), datetime(2026, 12, 14, 1, 0, tzinfo=UTC), "61")
NEEDS = "Jira project MOCK now needs Component/s on new tickets."
RECORD_THE_RUN = "Record the run"


def live_check_events() -> Timeline:
    tl = Timeline(STOPPED)
    tl.add(
        RunCreated,
        0.0,
        USER_ALICE,
        f"Alice’s schedule started a check of the {USE_CASE_NAME}.",
        RunCreatedData(
            use_case_id=USE_CASE_ID,
            use_case_version=1,
            started_by=UserId("alice"),
            trigger="schedule",
        ),
    )
    tl.add(
        ExecutionLinked,
        0.004,
        WORKFLOW,
        f"n8n execution {tl.story.work_execution} is carrying the run (trigger).",
        ExecutionLinkedData(execution_id=tl.story.work_execution, mode="trigger"),
    )
    checked = StartChecked(
        "dep_01JBC", Stopping("doesnt_fit", NEEDS, ("Component/s",)), ("Jira",), 1
    )
    asked, stopped = checked.events(1)
    tl.add(LiveCheckAsked, 0.41, asked.actor, asked.summary, asked.data)
    tl.add(LiveCheckStopped, 0.412, stopped.actor, stopped.summary, stopped.data)
    failed = run_failed(
        Stage.WORKING,
        Failure(FailureReason.LIVE_CHECK, NEEDS, True, RECORD_THE_RUN, live_check="doesnt_fit"),
    )
    tl.add(RunFailed, 0.413, failed.actor, failed.summary, failed.data)
    return tl


YES_NOT_TAKEN = RefusalOut(
    refusal=Refusal.LIVE_CHECK,
    message=live_check_words.yes_not_taken("doesnt_fit", NEEDS, "Jira"),
)
"""The answer to Bob's Approve, 409: the yes wasn't taken and the request stays open."""


def live_check_fixtures() -> dict[str, WireModel | list[WireModel]]:
    return {
        "runs/live-check.json": list(live_check_events().events),
        "approvals/refusal.live_check.json": YES_NOT_TAKEN,
    }
