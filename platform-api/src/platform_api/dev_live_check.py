"""A dev route for the browser lanes (ADR 0067): run one workflow's daily live check now.

It sits beside the practice Jira's dev routes and is there only where they are: with dev sign-in
and the practice Jira."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from platform_api.auth import OPERATORS_ONLY, CurrentPrincipal
from platform_api.orchestration.live_check_daily import DailyLiveChecks
from platform_api.shared import Principal, Role
from platform_api.wire import error_response

dev_router = APIRouter(tags=["dev"])


def _operator(principal: CurrentPrincipal) -> Principal:
    if Role.OPERATOR not in principal.roles:
        raise HTTPException(
            status_code=403, detail="Only an Operator can do this. Ask an Operator on the team."
        )
    return principal


@dev_router.post(
    "/api/v1/dev/live-check/{use_case_id}/now",
    description=(
        "Dev sign-in only. Runs the daily live check of one live workflow now, and a second "
        "reading as if a few minutes had passed, so a write that no longer fits becomes the "
        "workflow's Needs you row at once. It only reads. Only an Operator may use it."
    ),
    responses={**OPERATORS_ONLY, 404: error_response("The workflow is not live")},
    status_code=204,
    response_class=Response,
    include_in_schema=False,
)
async def check_live_check_now(
    use_case_id: str, principal: Annotated[Principal, Depends(_operator)], request: Request
) -> None:
    daily: DailyLiveChecks = request.app.state.live_check_daily
    if not await daily.check_now(use_case_id):
        raise HTTPException(status_code=404, detail="That workflow is not live.")
