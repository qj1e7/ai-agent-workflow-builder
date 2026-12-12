"""What each read the agents make through our API asks first, after the callback token and the run
(the Fable review of DG13, minor 2). A system's key is read at each call, so each read asks again
whether the record the run's first call linked it to still makes its version deployed: a run in
flight never reads a place an Operator moved since, under its old record."""

from fastapi import HTTPException, Request

from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.shared import RunId


async def still_deployed(request: Request, run_id: RunId) -> None:
    calls: NodeCalls = request.app.state.node_calls
    if (moved := await calls.still_deployed(run_id)) is not None:
        raise HTTPException(status_code=moved.status, detail=moved.detail)
