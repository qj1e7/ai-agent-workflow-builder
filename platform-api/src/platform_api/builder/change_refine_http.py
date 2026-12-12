"""The routes Fix it for me on a change's practice cases calls from the agent runtime (ADR 0055,
amended 9 Dec 2026). They mirror a drafted workflow's refinement routes (`refine_http.py`), under
the change and with a token signed for a change's refinement, so neither kind's token opens the
other's routes, and a fix's opens neither. The revisions route keeps the fixed version as the
change's next read-back, which is checked again. None writes to a real system or turns anything
on."""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field, ValidationError

from platform_api.builder.change_refinements import ChangeRefinements
from platform_api.builder.fix_http import FIX_DATA, NOT_SET_UP, NOT_THIS_FIX, FixCheckIn
from platform_api.builder.fix_parts import (
    CHANGE_REFINE,
    FIX_TOKEN_HEADER,
    FixCheckOut,
    FixId,
    FixParts,
    FixRevisionOut,
    FixScenariosIn,
    FixScenariosOut,
    FixSimulationIn,
    FixSimulationOut,
    refine_token_ok,
)
from platform_api.builder.fixes import NotStored
from platform_api.builder.refine_http import (
    RefineEventIn,
    RefineEventOut,
    RefineRevisionIn,
    not_simulated,
)
from platform_api.orchestration import NotSimulated
from platform_api.wire import error_response

router = APIRouter(
    prefix="/internal/v1/changes/{change_id}/refinements/{fix_id}", tags=["internal"]
)

type ChangeId = Annotated[str, Field(pattern=r"^chg_[0-9A-Za-z]{1,40}$")]


def _key(request: Request) -> str:
    return str(request.app.state.settings.callback_signing_key)


async def _authorized(
    change_id: ChangeId,
    fix_id: FixId,
    key: Annotated[str, Depends(_key)],
    token: Annotated[str | None, Header(alias=FIX_TOKEN_HEADER)] = None,
) -> None:
    now = datetime.now(UTC)
    if token is None or not refine_token_ok(key, change_id, fix_id, token, now, CHANGE_REFINE):
        raise HTTPException(status_code=401, detail="Unauthorized")


def _parts(request: Request) -> FixParts | None:
    return getattr(request.app.state, "change_refine_parts", None)


def _refinements(request: Request) -> ChangeRefinements | None:
    return getattr(request.app.state, "change_refinements", None)


def _here[T](part: T | None) -> T:
    if part is None:
        raise HTTPException(status_code=503, detail=NOT_SET_UP)
    return part


Authorized = Annotated[None, Depends(_authorized)]
Parts = Annotated[FixParts | None, Depends(_parts)]
AllRefinements = Annotated[ChangeRefinements | None, Depends(_refinements)]
REFUSED: dict[int | str, dict[str, Any]] = {
    401: error_response("The token is not valid for this change and refinement"),
    503: error_response(NOT_SET_UP),
}


@router.post(
    "/events",
    response_model=RefineEventOut,
    description="Keeps one event of the fix by its change, under the rules a drafted "
    "workflow's refinement keeps them, or says why none was kept. A proposal must name the "
    "candidate the fix kept.",
    responses={**REFUSED, 422: error_response(NOT_THIS_FIX)},
)
async def note_change_refine_event(
    change_id: ChangeId,
    fix_id: FixId,
    body: RefineEventIn,
    _: Authorized,
    refinements: AllRefinements,
) -> RefineEventOut:
    try:
        data = FIX_DATA[body.kind].model_validate(body.data)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=[e["msg"] for e in error.errors()]) from None
    if data.fix_id != fix_id:
        raise HTTPException(status_code=422, detail=NOT_THIS_FIX)
    try:
        return RefineEventOut(refused=await _here(refinements).note(change_id, fix_id, data))
    except NotStored as not_stored:
        raise HTTPException(status_code=422, detail=not_stored.words) from None


@router.post(
    "/revisions",
    response_model=FixRevisionOut,
    description="Keeps the fixed version as the change's next read-back, once: asking again "
    "with the same plan answers the same. Only while the fix runs and the change still holds "
    "the candidate it started from, with no setting changed, the change inside the blocks where "
    "a case failed, a simulation here that every case passed, and the safety checker's grade of "
    "safe. It is checked again, and goes live only through Deploy to live.",
    responses={
        **REFUSED,
        409: error_response("The fix ended, or nothing here proved the version"),
        422: error_response("A refinement can't change a setting."),
    },
)
async def keep_change_refined(
    change_id: ChangeId,
    fix_id: FixId,
    body: RefineRevisionIn,
    _: Authorized,
    refinements: AllRefinements,
) -> FixRevisionOut:
    try:
        return await _here(refinements).store(change_id, fix_id, body.version, body.cause)
    except NotStored as refused:
        raise HTTPException(status_code=refused.status, detail=refused.words) from None


@router.post(
    "/scenarios",
    response_model=FixScenariosOut,
    description="Scenarios for the change's candidate, as a drafted workflow's refinement gets "
    "them.",
    responses={**REFUSED, 422: error_response("The version can't be simulated")},
)
async def change_refine_scenarios(
    fix_id: FixId, body: FixScenariosIn, _: Authorized, parts: Parts
) -> FixScenariosOut | JSONResponse:
    written = await _here(parts).scenarios(fix_id, body)
    return not_simulated(written) if isinstance(written, NotSimulated) else written


@router.post(
    "/simulations",
    response_model=FixSimulationOut,
    description="Runs a plan in the scenarios given on practice systems, and grades each run, "
    "with what it reached.",
    responses={**REFUSED, 422: error_response("The version or a scenario can't be simulated")},
)
async def change_refine_simulation(
    fix_id: FixId, body: FixSimulationIn, _: Authorized, parts: Parts
) -> FixSimulationOut | JSONResponse:
    done = await _here(parts).simulate(fix_id, body)
    return not_simulated(done) if isinstance(done, NotSimulated) else done


@router.post(
    "/checks",
    response_model=FixCheckOut,
    description="The safety checker's grade of a plan, laid out as any drafted plan is.",
    responses=REFUSED,
)
async def change_refine_check(
    fix_id: FixId, body: FixCheckIn, _: Authorized, parts: Parts
) -> FixCheckOut:
    return await _here(parts).check(fix_id, body.version)
