"""Each workflow's newest run, for the Workflows rows, the check card and the Planner's facts.

All three read `UseCaseView.last_run`, so one run is never described two ways."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from platform_api.builder.models import LastRunView, RunStopView
from platform_api.orchestration import RunGist
from platform_api.shared import Principal, UseCaseId


class RunHistory(Protocol):
    async def newest_runs(
        self, use_case_ids: Sequence[UseCaseId], viewer: Principal | None = None
    ) -> dict[UseCaseId, RunGist]: ...

    async def scheduled_starts(
        self, use_case_ids: Sequence[UseCaseId], since: datetime
    ) -> Mapping[UseCaseId, Sequence[datetime]]:
        """When each run a schedule started of these workflows began, since `since`."""
        ...

    async def needing_you(
        self, viewer: Principal, off: Collection[UseCaseId]
    ) -> Mapping[UseCaseId, str]:
        """The workflows in this person's Needs you, each with why, while the workflows `off`
        start no run."""
        ...


def last_run_view(gist: RunGist) -> LastRunView:
    return LastRunView(
        run_id=gist.run_id,
        state=gist.state,
        at=gist.started_at,
        test=gist.test,
        declined_by=gist.declined_by,
        decline_reason=gist.decline_reason,
        approved_by=list(gist.approved_by),
        proposed=gist.proposed,
        written=gist.written,
        tickets=gist.tickets,
        you_can_decide=gist.you_can_decide,
        you_can_open=gist.you_can_open,
        retryable=gist.retryable,
        reason=gist.reason,
        outcome=gist.outcome,
        stop=None
        if gist.stop is None
        else RunStopView(at=gist.stop.at, what_happened=gist.stop.what_happened),
    )
