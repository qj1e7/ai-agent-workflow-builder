from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.answer_limit import TOO_MANY, AnswerLimit
from platform_api.builder.discovery_store import DiscoveryConflict, DiscoveryUnavailable
from platform_api.builder.http import SET_UP_OR_RUN, operators_only
from platform_api.builder.planner import (
    AnswerIn,
    CapabilitiesView,
    CheckPartIn,
    DiscoveryResult,
    EndorsePlan,
    NoSuchWorkflow,
    PartChecked,
    PlannerFront,
    PlannerReply,
    RegistryUnavailable,
)
from platform_api.shared import Principal
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

Operator = Annotated[Principal, Depends(operators_only(SET_UP_OR_RUN))]
NOT_ANSWERING = "The agent runtime did not answer. Try again in a minute."
STALE_PLAN = "The plan changed or expired. Refresh the plan before continuing."
CHECK_DRAFT = "I couldn’t confirm the draft. Check its status before trying again."


def current_front(request: Request) -> PlannerFront:
    front: PlannerFront = request.app.state.planner_front
    return front


CurrentFront = Annotated[PlannerFront, Depends(current_front)]


def current_limit(request: Request) -> AnswerLimit:
    limit: AnswerLimit = request.app.state.answer_limit
    return limit


CurrentLimit = Annotated[AnswerLimit, Depends(current_limit)]


@router.post(
    "/planner/answer",
    description="The Planner's one answer to what a person types or taps on Home. A typed "
    "request with discovery and an Idempotency-Key can start or update a checked plan. "
    "A discovery reply asks one question or offers a review. Only POST /planner/drafts can "
    "create a workflow from that review. Other requests can return a set-up card, "
    "a part, a can't, a "
    "watchlist row, a question about software, a refusal, or one of the question kinds the "
    "Portal fills from its own routes. An intent chip never asks the model. Without a model, "
    "or after 35 seconds, or when the answer cannot be used, it answers `offline`, with the "
    "starter workflows only while the AI model itself is the trouble. Someone who isn't an "
    "Operator asks questions only (ADR 0043): they get the question kinds, `decided` for their "
    "own decisions and `decide` for an approve or decline, which goes to the request. Anything "
    "else answers `operators`, and a change beside a question is a part marked `operators`. "
    "One person may send typed words 20 times a minute; past that it answers 429 in plain words. "
    "A typed request that starts a drafted workflow is bound to its Idempotency-Key: the same key "
    "from the same person answers the drafted workflow it started, however late it comes, so a "
    "retry after a lost answer never makes a second one.",
    responses={
        **SIGNED_IN,
        404: error_response("No such workflow"),
        409: error_response(STALE_PLAN),
        429: error_response(TOO_MANY),
        503: error_response(NOT_ANSWERING),
    },
)
async def answer(
    body: AnswerIn,
    principal: CurrentPrincipal,
    front: CurrentFront,
    limit: CurrentLimit,
    request: Request,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> PlannerReply:
    # Counted against the person really signed in, so acting as others gives no extra model calls.
    if body.text is not None and not limit.allow((principal.real or principal).user_id):
        raise HTTPException(429, TOO_MANY)
    try:
        result = await front.answer(body, principal, idempotency_key)
    except DiscoveryConflict as exc:
        raise HTTPException(409, STALE_PLAN) from exc
    except DiscoveryUnavailable as exc:
        raise HTTPException(503, NOT_ANSWERING) from exc
    match result:
        case NoSuchWorkflow():
            raise HTTPException(404, "No such workflow")
        case reply:
            # A fallback is a 200, so it is counted here, or a timeout would look like a success.
            counter = getattr(request.app.state, "offline_answers", None)
            if reply.answer == "offline" and counter is not None:
                counter.add()
            return reply


@router.post(
    "/planner/drafts",
    description="Create one inactive draft from a current Operator review. Retrying the same "
    "request checks its receipt before attempting any work.",
    responses={
        **OPERATORS_ONLY,
        409: error_response(STALE_PLAN),
        503: error_response(CHECK_DRAFT),
    },
)
async def create_reviewed_draft(
    body: EndorsePlan,
    principal: Operator,
    front: CurrentFront,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
) -> DiscoveryResult:
    if front.discovery is None:
        raise HTTPException(409, "Planning is unavailable. Start a new chat.")
    try:
        return await front.discovery.create(body, principal, idempotency_key)
    except DiscoveryConflict as exc:
        raise HTTPException(409, STALE_PLAN) from exc
    except DiscoveryUnavailable as exc:
        raise HTTPException(503, CHECK_DRAFT) from exc


@router.post(
    "/planner/check-part",
    description="Checks one part the person changed, by code only, through the agent runtime's "
    "abilities check. No AI model is asked.",
    responses={**OPERATORS_ONLY, 503: error_response(NOT_ANSWERING)},
)
async def check_part(body: CheckPartIn, principal: Operator, front: CurrentFront) -> PartChecked:
    match await front.check_part(body):
        case RegistryUnavailable():
            raise HTTPException(503, NOT_ANSWERING)
        case checked:
            return checked


@router.get(
    "/capabilities",
    description="What the platform can do, from the agent runtime's registry. Each capability "
    "has a state that code works out from the registry and the connections it uses, so no "
    "screen decides it for itself, and the agents that use it. The last good registry is "
    "served while the runtime is waking up.",
    responses={**SIGNED_IN, 503: error_response(NOT_ANSWERING)},
)
async def capabilities(principal: CurrentPrincipal, front: CurrentFront) -> CapabilitiesView:
    match await front.capabilities():
        case RegistryUnavailable():
            raise HTTPException(503, NOT_ANSWERING)
        case view:
            return view
