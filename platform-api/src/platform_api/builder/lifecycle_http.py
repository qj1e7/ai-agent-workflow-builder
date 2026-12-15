from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.deploys import NOT_AS_DRAWN, NotCarried
from platform_api.builder.drafted_workflows import AN_APPROVER, NotFound, Refused
from platform_api.builder.held_before import HeldBefore
from platform_api.builder.http import NO_SUCH, NOT_FOUND, CurrentBuilder, WorkflowOperator
from platform_api.builder.lifecycle import TooLate
from platform_api.builder.models import (
    RepublishIn,
    SweepOut,
    UndoIn,
    UseCaseDeleted,
    UseCaseScheduleIn,
    UseCaseView,
    VersionList,
)
from platform_api.builder.n8n_draft import DraftRefused, N8nNotReady, NotSafe
from platform_api.builder.planner_deploys import (
    DEPLOYING,
    NO_N8N,
    PlannerDeployIn,
    PlannerDeploys,
    PlannerDeployView,
)
from platform_api.builder.redeploys import DEPLOYING as AGAIN_DEPLOYING
from platform_api.builder.redeploys import NOTHING_MOVED, DeployAgainView, Redeploys
from platform_api.builder.redeploys import WAITING as AGAIN_WAITING
from platform_api.builder.service import (
    NO_APPROVED_RECORD,
    NOT_CHANGED_OUTSIDE,
    InN8nRefused,
    NeedsDeployToLive,
    NoApprovedRecord,
    NotChangedOutside,
    NotDeployed,
    Republished,
    ScheduleInN8n,
    ScheduleOnSoftwarePage,
    WatchlistStays,
)
from platform_api.builder.versions import (
    ChangedSince,
    DeletedInN8n,
    InUseChanged,
    NoSuchVersion,
    NotApproved,
    NotAScheduleChange,
    NotSafeToPublish,
)
from platform_api.orchestration import ChangedInN8n
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

SCHEDULE_ON_SOFTWARE_PAGE = "The Software watchlist’s schedule is saved on the Software page."
SCHEDULE_IN_N8N = "This workflow was made in n8n, so change when it runs there, with Open in n8n."
WATCHLIST_STAYS = "The Software watchlist can’t be deleted. Remove its software instead."
NO_SUCH_VERSION = "No such version"
CHANGED_SINCE = (
    "The workflow changed again since this version, so Undo would throw that change away."
)
NOT_A_SCHEDULE_CHANGE = "Only a change of when the workflow runs can be undone."
NO_UNDO_BODY = UndoIn()
NO_REPUBLISH_BODY = RepublishIn()
IN_USE_CHANGED = "Another version is in use by now, so nothing changed."
NOT_APPROVED = (
    "This version never went live through the platform, so it can’t be put in use again. Make "
    "a copy in n8n to change the workflow, and deploy the change to live."
)
NEEDS_DEPLOY_TO_LIVE = (
    "Going back to this version needs two Approvers now, so nothing changed. Press Roll back "
    "again to send it for approval."
)
DELETED_IN_N8N = "This workflow was deleted in n8n, so it can’t change there."
CHANGED_IN_N8N = "Changed again since, in n8n. Nothing was saved."
CHANGED_SINCE_OPENED = "Changed since you opened it. Nothing was saved."
N8N_NOT_READY = error_response(
    "n8n did not take the change in time, so nothing changed. Or: sign-in could not be checked "
    "because the identity provider's keys are unavailable"
)
N8N_CHANGED = error_response(CHANGED_IN_N8N)
NOT_SAFE = "This version did not pass the safety check, so it cannot be turned on."
DEPLOY_FIRST = "Only Deploy to live turns a draft on."


NOT_PUT_IN_USE = "This version did not pass the safety check, so it was not put in use."


def not_safe_to_publish(findings: tuple[str, ...]) -> str:
    return " ".join((NOT_PUT_IN_USE, *findings))


def refused_in_n8n(
    refused: InN8nRefused | NotSafe | NotSafeToPublish | NotApproved | InUseChanged | DeletedInN8n,
) -> HTTPException:
    """Why an own workflow's change was not made, as the words the Portal shows."""
    match refused:
        case NotApproved():
            return HTTPException(409, NOT_APPROVED)
        case NotSafeToPublish(findings):
            return HTTPException(409, not_safe_to_publish(findings))
        case InUseChanged():
            return HTTPException(409, IN_USE_CHANGED)
        case DeletedInN8n():
            return HTTPException(409, DELETED_IN_N8N)
        case N8nNotReady(detail):
            return HTTPException(503, detail)
        case ChangedInN8n():
            return HTTPException(409, CHANGED_IN_N8N)
        case NotSafe():
            return HTTPException(409, NOT_SAFE)
        case HeldBefore(words):
            return HTTPException(409, words)
        case DraftRefused(findings):
            return HTTPException(422, [{"loc": ["body"], "msg": f.text} for f in findings])
        case NotCarried(words):
            return HTTPException(409, words)


def _moved(found: UseCaseView | N8nNotReady | NotSafe | HeldBefore | None) -> UseCaseView:
    match found:
        case None:
            raise HTTPException(404, NO_SUCH)
        case N8nNotReady() | NotSafe() | HeldBefore():
            raise refused_in_n8n(found)
        case view:
            return view


@router.post(
    "/use-cases/{use_case_id}/pause",
    description="Stops the workflow starting runs, on its schedule or by hand, until an "
    "Operator resumes it. A run that has started carries on. Pausing a paused workflow, or a "
    "draft, changes nothing. A workflow n8n carries is taken off in n8n first.",
    responses={**OPERATORS_ONLY, 404: NOT_FOUND, 503: N8N_NOT_READY},
)
async def pause_use_case(
    use_case_id: str, principal: WorkflowOperator, builder: CurrentBuilder
) -> UseCaseView:
    return _moved(await builder.pause_use_case(use_case_id, principal))


@router.post(
    "/use-cases/{use_case_id}/resume",
    description="Turns a paused workflow back on. Its next run is the next slot of its "
    "schedule. Resuming a workflow that is on changes nothing, and a draft stays a draft until "
    "it is turned on. A workflow n8n carries reads on only once n8n has every trigger live.",
    responses={**OPERATORS_ONLY, 404: NOT_FOUND, 409: error_response(NOT_SAFE), 503: N8N_NOT_READY},
)
async def resume_use_case(
    use_case_id: str, principal: WorkflowOperator, builder: CurrentBuilder
) -> UseCaseView:
    return _moved(await builder.resume_use_case(use_case_id, principal))


@router.post(
    "/use-cases/{use_case_id}/put-back",
    description="Put back the approved version (ADR 0058, as amended 3 Dec 2026), on a workflow "
    "the drift check turned off because it was changed outside the platform. n8n runs the version "
    "in use again, the one deployed to live, approved or with approval off (ADR 0061), written "
    "over what n8n holds and read back by its run digest. The workflow is on again, or stays "
    "paused if an Operator had paused it. It makes no new version and needs no practice n8n. "
    "Asked again once done, it answers the same. 409 when the workflow wasn't changed outside, "
    "when the version in use never went live through the platform, when the platform has no "
    "copy of it it can write, or when that version doesn't pass the safety check now.",
    responses={
        **OPERATORS_ONLY,
        404: NOT_FOUND,
        409: error_response(f"{NOT_CHANGED_OUTSIDE} Or: {NOT_APPROVED} Or: {NO_APPROVED_RECORD}"),
        503: N8N_NOT_READY,
    },
)
async def put_back_approved(
    use_case_id: str, principal: WorkflowOperator, builder: CurrentBuilder
) -> UseCaseView:
    match await builder.put_back_approved(use_case_id, principal):
        case None:
            raise HTTPException(404, NO_SUCH)
        case NotChangedOutside():
            raise HTTPException(409, NOT_CHANGED_OUTSIDE)
        case NoApprovedRecord():
            raise HTTPException(409, NO_APPROVED_RECORD)
        case UseCaseView() as view:
            return view
        case refused:
            raise refused_in_n8n(refused)


@router.post(
    "/use-cases/{use_case_id}/turn-on",
    description="Turning on a workflow that was turned on before, even one paused since, changes "
    "nothing: Resume turns a paused one back on. A draft that n8n would carry goes on only "
    "through Deploy to live (ADR 0061), so it is refused with 409. A draft on the shared run "
    "workflow, where the platform has no n8n, is turned on here, publishing its version 1 (ADR "
    "0044). Not a write to Jira or Teams, so it needs no approval. The caller is its publisher, "
    "whose scheduled runs are their work and who can never approve them.",
    responses={
        **OPERATORS_ONLY,
        404: NOT_FOUND,
        409: error_response(f"{DEPLOY_FIRST} Or: {NOT_SAFE}"),
        503: N8N_NOT_READY,
    },
)
async def turn_on_use_case(
    use_case_id: str, principal: WorkflowOperator, builder: CurrentBuilder
) -> UseCaseView:
    turned = await builder.turn_on_use_case(use_case_id, principal)
    if isinstance(turned, NotDeployed):
        raise HTTPException(409, DEPLOY_FIRST)
    return _moved(turned)


def current_planner_deploys(request: Request) -> PlannerDeploys:
    planner: PlannerDeploys = request.app.state.planner_deploys
    return planner


CurrentPlannerDeploys = Annotated[PlannerDeploys, Depends(current_planner_deploys)]
NO_SUCH_LAYOUT = "No such workflow set up by the Planner"
NOTHING_DRAWN = PlannerDeployIn()


@router.get(
    "/use-cases/{use_case_id}/deploy",
    description="A workflow the Planner laid out, on its way to live (ADR 0061): whether Deploy "
    "to live may be pressed now, its newest deploy, and the Ask an Approver step before each "
    "write. 404 for a workflow the Planner didn't lay out, or one that is deleted.",
    responses={**SIGNED_IN, 404: error_response(NO_SUCH_LAYOUT)},
)
async def get_planner_deploy(
    use_case_id: str, principal: CurrentPrincipal, planner: CurrentPlannerDeploys
) -> PlannerDeployView:
    view = await planner.view(use_case_id, principal)
    if view is None:
        raise HTTPException(404, NO_SUCH_LAYOUT)
    return view


@router.post(
    "/use-cases/{use_case_id}/deploy",
    description="Deploy to live, for a workflow the Planner laid out (ADR 0061, section 1). With "
    "the approval switch on, an Approver who didn't set it up or press it approves first. With "
    "it off, it goes at once, and a press while an Approver's approval is awaited withdraws that "
    "request. Then the platform moves the version into its n8n, runs the real check, which "
    "writes nothing, and turns it on in the presser's name if the test passes. Pressing again "
    "while a deploy is on its way answers the same. The page sends the digest of the version it "
    "drew, and the press goes only with that version. 409 when it can't be pressed now, with the "
    "words to show.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_LAYOUT),
        409: error_response(
            f"{AN_APPROVER} Then why this person can’t decide it. Or: {DEPLOYING} Or: {NO_N8N}"
            f" Or: {NOT_AS_DRAWN}"
        ),
    },
)
async def deploy_planner_layout(
    use_case_id: str,
    principal: WorkflowOperator,
    planner: CurrentPlannerDeploys,
    body: Annotated[PlannerDeployIn, Body()] = NOTHING_DRAWN,
) -> PlannerDeployView:
    match await planner.press(use_case_id, principal, body.digest):
        case NotFound():
            raise HTTPException(404, NO_SUCH_LAYOUT)
        case Refused(words):
            raise HTTPException(409, words)
        case view:
            return view


def current_redeploys(request: Request) -> Redeploys:
    redeploys: Redeploys = request.app.state.redeploys
    return redeploys


CurrentRedeploys = Annotated[Redeploys, Depends(current_redeploys)]
NO_SUCH_IN_N8N = "No such workflow in the platform’s n8n"


@router.get(
    "/use-cases/{use_case_id}/deploy-again",
    description="A workflow the versions sweep turned off because a system it uses has another "
    "address or account now (ADR 0061, section 4): whether Deploy to live again may be pressed "
    "now, each system that moved, and its newest Deploy to live again. 404 for a workflow the "
    "platform's n8n doesn't carry, or one that is deleted.",
    responses={**SIGNED_IN, 404: error_response(NO_SUCH_IN_N8N)},
)
async def get_deploy_again(
    use_case_id: str, principal: CurrentPrincipal, redeploys: CurrentRedeploys
) -> DeployAgainView:
    view = await redeploys.view(use_case_id, viewer=principal)
    if view is None:
        raise HTTPException(404, NO_SUCH_IN_N8N)
    return view


@router.post(
    "/use-cases/{use_case_id}/deploy-again",
    description="Deploy to live again, for a workflow a changed system turned off. It moves "
    "nothing: the version in use, as n8n holds it, is recorded with the address and account "
    "each system has now. With the approval switch on, an Approver who didn't press it and "
    "isn't an author of the version approves first. Then the real check, which writes "
    "nothing, and the turn on, which clears the mark, in the presser's name. 409 when it can't "
    "be pressed now, with the words to show.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_IN_N8N),
        409: error_response(f"{AGAIN_WAITING} Or: {AGAIN_DEPLOYING} Or: {NOTHING_MOVED}"),
    },
)
async def deploy_again(
    use_case_id: str, principal: WorkflowOperator, redeploys: CurrentRedeploys
) -> DeployAgainView:
    match await redeploys.press(use_case_id, principal):
        case NotFound():
            raise HTTPException(404, NO_SUCH_IN_N8N)
        case Refused(words):
            raise HTTPException(409, words)
        case view:
            return view


@router.delete(
    "/use-cases/{use_case_id}",
    description="Takes the workflow out of the list and stops it running. Nothing is erased: "
    "its past runs stay readable, a run waiting for approval can still be decided, and it can be "
    "restored for a day. Deleting it again answers the same. One someone holds in n8n is taken "
    "back first, and stays theirs when n8n does not move it.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH),
        409: error_response(WATCHLIST_STAYS),
        503: N8N_NOT_READY,
    },
)
async def delete_use_case(
    use_case_id: str, principal: WorkflowOperator, builder: CurrentBuilder
) -> UseCaseDeleted:
    match await builder.delete_use_case(use_case_id, principal):
        case UseCaseDeleted() as deleted:
            return deleted
        case WatchlistStays():
            raise HTTPException(409, WATCHLIST_STAYS)
        case N8nNotReady() | HeldBefore() as refused:
            raise refused_in_n8n(refused)
        case None:
            raise HTTPException(404, NO_SUCH)


@router.post(
    "/use-cases/{use_case_id}/restore",
    description="Puts a deleted workflow back as it was, paused or on, within a day of the "
    "delete. Restoring a workflow that is not deleted changes nothing.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH),
        409: error_response(NOT_SAFE),
        410: error_response("The workflow was deleted more than a day ago"),
        503: N8N_NOT_READY,
    },
)
async def restore_use_case(
    use_case_id: str, principal: WorkflowOperator, builder: CurrentBuilder
) -> UseCaseView:
    match await builder.restore_use_case(use_case_id, principal):
        case TooLate():
            raise HTTPException(
                410, "This workflow was deleted more than a day ago, so it can’t be put back."
            )
        case N8nNotReady() | NotSafe() | HeldBefore() as refused:
            raise refused_in_n8n(refused)
        case None:
            raise HTTPException(404, NO_SUCH)
        case view:
            return view


@router.put(
    "/use-cases/{use_case_id}/schedule",
    description="Saves when the workflow runs on its own, in the team time zone. The caller "
    "becomes the schedule owner, whose scheduled runs start as them and who can never approve "
    "them. That lifts a hold, so an Operator takes over a workflow whose owner can no longer "
    "run it by saving its schedule. A new schedule publishes a new version of the workflow, "
    "which the answer names. Saving the same schedule again publishes none. A paused workflow "
    "stays paused. Saving is not a write to Jira or Confluence, so it needs no approval. With "
    "expected_version, a save made from a version that is no longer in use saves nothing. With "
    "expected_schedule, neither does one made from a schedule the workflow no longer has.",
    responses={
        **OPERATORS_ONLY,
        404: NOT_FOUND,
        409: error_response(
            f"{CHANGED_SINCE_OPENED} Or: {SCHEDULE_ON_SOFTWARE_PAGE} Or: {SCHEDULE_IN_N8N} Or: "
            f"{CHANGED_IN_N8N}"
        ),
        503: N8N_NOT_READY,
    },
)
async def save_schedule(
    use_case_id: str, body: UseCaseScheduleIn, principal: WorkflowOperator, builder: CurrentBuilder
) -> UseCaseView:
    match await builder.save_schedule(use_case_id, principal, body):
        case ScheduleOnSoftwarePage():
            raise HTTPException(409, SCHEDULE_ON_SOFTWARE_PAGE)
        case ScheduleInN8n():
            raise HTTPException(409, SCHEDULE_IN_N8N)
        case ChangedSince():
            raise HTTPException(409, CHANGED_SINCE_OPENED)
        case (
            N8nNotReady() | ChangedInN8n() | DraftRefused() | HeldBefore() | NotCarried()
        ) as refused:
            raise refused_in_n8n(refused)
        case None:
            raise HTTPException(404, NO_SUCH)
        case view:
            return view


@router.get(
    "/use-cases/{use_case_id}/versions",
    description="Every published version of the workflow, newest first, with when, who and what "
    "changed. Changing when it runs, or undoing that, publishes a version.",
    responses={**SIGNED_IN, 404: NOT_FOUND},
)
async def list_versions(
    use_case_id: str, principal: CurrentPrincipal, builder: CurrentBuilder
) -> VersionList:
    versions = await builder.list_versions(use_case_id)
    if versions is None:
        raise HTTPException(404, NO_SUCH)
    return versions


@router.post(
    "/use-cases/{use_case_id}/versions/{version}/undo",
    description="Undoes a change of when the workflow runs: publishes the schedule from before "
    "it again, as a new version, and makes the caller the schedule owner, as a save does. Only "
    "the newest version can be undone, so Undo never throws away a later change. Undoing it "
    "again answers the same. Not a write to Jira or Confluence, so it needs no approval. It "
    "puts back the version before, so only one an Approver approved (ADR 0058, point 4).",
    responses={
        **OPERATORS_ONLY,
        404: error_response("No such workflow, or it is deleted, or no such version"),
        409: error_response(
            f"{CHANGED_SINCE} Or: {NOT_A_SCHEDULE_CHANGE} Or: {NOT_APPROVED} Or: {CHANGED_IN_N8N}"
        ),
        503: N8N_NOT_READY,
    },
)
async def undo_version(
    use_case_id: str,
    version: int,
    principal: WorkflowOperator,
    builder: CurrentBuilder,
    body: Annotated[UndoIn, Body()] = NO_UNDO_BODY,
) -> UseCaseView:
    match await builder.undo_version(use_case_id, version, principal, body):
        case None:
            raise HTTPException(404, NO_SUCH)
        case NoSuchVersion():
            raise HTTPException(404, NO_SUCH_VERSION)
        case ChangedSince():
            raise HTTPException(409, CHANGED_SINCE)
        case NotAScheduleChange():
            raise HTTPException(409, NOT_A_SCHEDULE_CHANGE)
        case (
            NotApproved()
            | N8nNotReady()
            | ChangedInN8n()
            | DraftRefused()
            | HeldBefore()
            | NotCarried()
        ) as refused:
            raise refused_in_n8n(refused)
        case view:
            return view


def _republished(answer: Republished | None) -> UseCaseView:
    match answer:
        case None:
            raise HTTPException(404, NO_SUCH)
        case NoSuchVersion():
            raise HTTPException(404, NO_SUCH_VERSION)
        case UseCaseView() as view:
            return view
        case NeedsDeployToLive():
            raise HTTPException(409, NEEDS_DEPLOY_TO_LIVE)
        case refused:
            raise refused_in_n8n(refused)


REPUBLISH_REFUSED = error_response(
    f"{IN_USE_CHANGED} Or: {CHANGED_IN_N8N} Or: {NOT_PUT_IN_USE} Or: {DELETED_IN_N8N}"
)
ROLLBACK_REFUSED = error_response(
    f"{IN_USE_CHANGED} Or: {NOT_APPROVED} Or: {NEEDS_DEPLOY_TO_LIVE} Or: {CHANGED_IN_N8N} Or: "
    f"{NOT_PUT_IN_USE} Or: {DELETED_IN_N8N}"
)


@router.post(
    "/use-cases/{use_case_id}/versions/{version}/rollback",
    description="Puts an earlier version back in use, as a new version, so the list only grows "
    "(ENGINE-PLAN 2.5). n8n publishes the version it still holds, or, after the day n8n keeps "
    "history for, the workflow the platform kept for it, each under the version compare: "
    'anything changed in n8n since the platform last looked answers 409 with "Changed again '
    'since, in n8n." and changes nothing. Only a version an Approver approved (ADR 0058, point '
    "4), and that passes the safety check now, is put back. A paused workflow stays paused, and "
    "the version is in use once it is resumed. The caller is its publisher, and whoever "
    "published the version it puts back joins every run of it, so neither can approve one. "
    "Rolling back again answers the same. A version that deletes something or changes who has "
    "access, and that two people never approved, is refused while approval is on: it goes "
    "through Deploy to live, as a change that holds it (ADR 0070).",
    responses={
        **OPERATORS_ONLY,
        404: error_response("No such workflow, or it is deleted, or no such version"),
        409: ROLLBACK_REFUSED,
        503: N8N_NOT_READY,
    },
)
async def rollback_version(
    use_case_id: str,
    version: int,
    principal: WorkflowOperator,
    builder: CurrentBuilder,
    body: Annotated[RepublishIn, Body()] = NO_REPUBLISH_BODY,
) -> UseCaseView:
    return _republished(await builder.rollback_version(use_case_id, version, principal, body))


@router.post(
    "/n8n/sweep",
    description="Looks in n8n now for versions published in its editor, as the sweep does every "
    "minute: for one workflow, or for all when use_case_id is left out. The Portal asks when its "
    "tab regains focus, so a Changed in n8n card comes without the minute's wait. Each version "
    "found is graded and kept, and Home lists it. Asked again within a few seconds, it looks "
    "only once. Only Operators get the Changed in n8n card, so only they ask.",
    responses={**OPERATORS_ONLY},
)
async def sweep_versions(
    principal: WorkflowOperator, builder: CurrentBuilder, use_case_id: str | None = None
) -> SweepOut:
    return await builder.sweep_now(use_case_id)
