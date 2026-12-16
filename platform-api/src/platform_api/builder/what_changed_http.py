"""What changed since a workflow last worked, for the page of a run that stopped (#516, step 3)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from platform_api.auth import SIGNED_IN, CurrentPrincipal
from platform_api.builder.what_changed import WhatChangedView, view_of
from platform_api.builder.what_changed_reads import WhatChangedSince
from platform_api.orchestration import NotStopped
from platform_api.shared import RunId
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

NO_SUCH_RUN = "No such run"
NOT_STOPPED = "Only a live run that stopped is compared with the last one that worked"


def what_changed_since(request: Request) -> WhatChangedSince:
    return request.app.state.what_changed


@router.get(
    "/runs/{run_id}/what-changed",
    description="What changed between the last run of the workflow that worked and this one, which "
    "stopped: a new version, a connection the workflow uses, or what its steps passed on. Code "
    "works it out from the platform's records and n8n's, never a model. It names fields and "
    "counts records, and never shows one. Anyone on the team who is signed in may read it.",
    responses={
        **SIGNED_IN,
        404: error_response(NO_SUCH_RUN),
        409: error_response(NOT_STOPPED),
    },
)
async def read_what_changed(
    run_id: RunId,
    request: Request,
    _: CurrentPrincipal,
    since: Annotated[WhatChangedSince, Depends(what_changed_since)],
) -> WhatChangedView:
    changed = await since.of(run_id)
    if changed is None:
        raise HTTPException(404, NO_SUCH_RUN)
    if isinstance(changed, NotStopped):
        raise HTTPException(409, NOT_STOPPED)
    return view_of(run_id, changed, request.app.state.settings.team_time_zone)
