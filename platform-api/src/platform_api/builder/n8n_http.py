from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from platform_api.auth import SIGNED_IN, CurrentPrincipal
from platform_api.builder.http import NO_SUCH, NOT_FOUND
from platform_api.builder.n8n_view import InN8nViews, RunBlocksView, RunN8nView, UseCaseN8nView
from platform_api.orchestration import NO_ACCESS
from platform_api.shared import Principal, RunId
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

NOT_CONNECTED = "This platform is not connected to n8n."


def _views(request: Request) -> InN8nViews:
    views: InN8nViews | None = getattr(request.app.state, "in_n8n", None)
    if views is None:
        raise HTTPException(409, NOT_CONNECTED)
    return views


CurrentViews = Annotated[InN8nViews, Depends(_views)]


def _with_access(principal: CurrentPrincipal) -> Principal:
    if not principal.n8n_access:
        raise HTTPException(403, NO_ACCESS)
    return principal


N8nViewer = Annotated[Principal, Depends(_with_access)]


@router.get(
    "/use-cases/{use_case_id}/n8n",
    description="The workflow as n8n holds the version in use: its blocks and edges, and who "
    "published it. For people with n8n access.",
    responses={**SIGNED_IN, 403: error_response(NO_ACCESS), 404: NOT_FOUND},
)
async def use_case_in_n8n(
    use_case_id: str, principal: N8nViewer, views: CurrentViews
) -> UseCaseN8nView:
    view = await views.use_case(use_case_id)
    if view is None:
        raise HTTPException(404, NO_SUCH)
    return view


@router.get(
    "/runs/{run_id}/n8n",
    description="A run as n8n carried it: the blocks and edges of the version it ran, and each "
    "block's state, from our blocks' calls and, once the run ended, n8n's own record. For "
    "people with n8n access.",
    responses={**SIGNED_IN, 403: error_response(NO_ACCESS), 404: error_response("No such run")},
)
async def run_in_n8n(run_id: RunId, principal: N8nViewer, views: CurrentViews) -> RunN8nView:
    view = await views.run(run_id)
    if view is None:
        raise HTTPException(404, "No such run")
    return view


@router.get(
    "/runs/{run_id}/blocks",
    description="Which of a run's blocks ran, by name, as GET /api/v1/runs/{run_id}/n8n says it, "
    "for the steps view that everyone signed in reads. Once n8n's own record of the ended run is "
    "read (from_n8n), a block that is not in states never ran.",
    responses={**SIGNED_IN, 404: error_response("No such run")},
)
async def run_blocks(
    run_id: RunId, principal: CurrentPrincipal, views: CurrentViews
) -> RunBlocksView:
    view = await views.run(run_id)
    if view is None:
        raise HTTPException(404, "No such run")
    return RunBlocksView(run_id=run_id, states=view.states, from_n8n=view.from_n8n)
