"""What each read the agents make through our API asks first, after the callback token and the run
(the Fable review of DG13, minor 2). A system's key is read at each call, so each read asks again
whether the record the run's first call linked it to still makes its version deployed: a run in
flight never reads a place an Operator moved since, under its old record."""

from fastapi import HTTPException, Request

from platform_api.orchestration.n8n_call_service import NodeCalls
from platform_api.orchestration.n8n_calls import Deployed, Refused
from platform_api.shared import RunId


async def still_deployed(request: Request, run_id: RunId) -> Deployed | None:
    """The record the run's reads keep to, or None for a run no execution of ours is linked to
    (ADR 0065)."""
    calls: NodeCalls = request.app.state.node_calls
    if isinstance(found := await calls.record_for_reads(run_id), Refused):
        raise HTTPException(status_code=found.status, detail=found.detail)
    return found
