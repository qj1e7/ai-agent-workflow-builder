"""A change to a live workflow's routes (ADR 0058, decision 5): an Operator with n8n access makes a
sandbox copy of the version in use, changes it in the sandbox n8n, presses Done and then Deploy
to live (ADR 0061). Anyone on the team who is signed in may read a change. While approval is on,
the yes goes through the deploy approval page, which leads with what changed."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.change_refinements import FIX_OFF
from platform_api.builder.changes import Changes, ChangeView, WorkflowChangeOut
from platform_api.builder.drafted_workflows import Forbidden, NotFound, Refused, Unavailable
from platform_api.builder.http import NO_SUCH, NOT_FOUND, WorkflowOperator
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

NO_SUCH_CHANGE = "No such change"
NOT_HERE = "Copies in n8n aren’t set up here."
REFUSED = {
    409: error_response("Why not now, in words to show"),
    503: error_response("n8n didn't do it, so nothing changed"),
}


def current_changes(request: Request) -> Changes | None:
    return getattr(request.app.state, "changes", None)


CurrentChanges = Annotated[Changes | None, Depends(current_changes)]


def _here(changes: Changes | None) -> Changes:
    if changes is None:
        raise HTTPException(503, NOT_HERE)
    return changes


def _answered(
    answer: ChangeView | Refused | Forbidden | NotFound | Unavailable, missing: str
) -> ChangeView:
    match answer:
        case Refused(words):
            raise HTTPException(409, words)
        case Forbidden(words):
            raise HTTPException(403, words)
        case Unavailable(words):
            raise HTTPException(503, words)
        case NotFound():
            raise HTTPException(404, missing)
        case _:
            return answer


@router.get(
    "/use-cases/{use_case_id}/change",
    description="Whether you can open the workflow in n8n to change it now, why not "
    "in words to show, and its newest change. Where there is no practice n8n it is never offered, "
    "and the words say so.",
    responses={**SIGNED_IN, 404: NOT_FOUND, 503: error_response(NOT_HERE)},
)
async def workflow_change(
    use_case_id: str, principal: CurrentPrincipal, changes: CurrentChanges
) -> WorkflowChangeOut:
    found = await _here(changes).of_workflow(use_case_id, principal)
    if found is None:
        raise HTTPException(404, NO_SUCH)
    return found


@router.post(
    "/use-cases/{use_case_id}/changes",
    description="Open in n8n to change: copies the version in use into n8n, "
    "without its keys, into your own space there, and answers the copy's address in the editor. "
    "The live version keeps running until an Approver says yes. One open change for each "
    "workflow at a time. Asking again opens your own change again, as it is, to change it more. "
    "Only an Operator with n8n access can.",
    responses={**OPERATORS_ONLY, 404: NOT_FOUND, **REFUSED},
)
async def open_a_change(
    use_case_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).open(use_case_id, principal), NO_SUCH)


@router.post(
    "/use-cases/{use_case_id}/versions/{version}/change",
    description="Roll back through Deploy to live, as a version whose needs is set must: it "
    "deletes something or changes who has access, and two people never approved it (ADR 0070). "
    "Any earlier version that was live may go back this way. It opens a "
    "change that holds that earlier version as it was, tries it on practice copies, and answers "
    "it. Nothing goes live: Deploy to live then asks its Approvers, as for any change. Asking "
    "again answers the same change. 409, with words to show, while another change is open.",
    responses={**OPERATORS_ONLY, 404: NOT_FOUND, **REFUSED},
)
async def go_back_through_deploy(
    use_case_id: str, version: int, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).go_back(use_case_id, version, principal), NO_SUCH)


@router.post(
    "/use-cases/{use_case_id}/repository-renames",
    description="Use react/react (ADR 0065, amended 18 Dec 2026): opens a change that holds the "
    "version in use with each GitHub repository that moved read by its new name, and nothing "
    "else changed, tries it on practice copies, and answers it. Nothing goes live: Deploy to live "
    "then asks as for any change. Asking again answers the same change. 409, with words to show, "
    "when no repository moved, when another change is open, or when a name can't be changed "
    "here.",
    responses={**OPERATORS_ONLY, 404: NOT_FOUND, **REFUSED},
)
async def use_the_new_names(
    use_case_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).rename(use_case_id, principal), NO_SUCH)


@router.get(
    "/changes/{change_id}",
    description="A change as it stands, in one state with code's words for it, and what differs "
    "from the live version once it is read back.",
    responses={**SIGNED_IN, 404: error_response(NO_SUCH_CHANGE), 503: error_response(NOT_HERE)},
)
async def read_a_change(
    change_id: str, principal: CurrentPrincipal, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).view(change_id, principal), NO_SUCH_CHANGE)


@router.post(
    "/changes/{change_id}/done",
    description="Reads the copy back from n8n, with the platform's keys and settings "
    "put back, grades it with the safety checker and tries it on practice copies. Only the "
    "person who made the copy can. Pressing it again answers the change as it stands.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def done_with_a_change(
    change_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).done(change_id, principal), NO_SUCH_CHANGE)


@router.post(
    "/changes/{change_id}/deploy",
    description="Deploy to live (ADR 0061), once its scenarios ran and it passes the safety check. "
    "While approval is on, one Approver who isn't a party approves it: the person who made "
    "it and the person who pressed are parties. With it off, it goes at once. Either way the "
    "change goes in beside the live version, its check tries it, which writes nothing, and it "
    "goes live once that passed. The live version keeps running until then. Pressing again while "
    "it is on its way is refused with where it stands, unless approval was turned off since, "
    "when it goes at once, or a step gave up, when it is tried again.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def deploy_a_change(
    change_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).deploy(change_id, principal), NO_SUCH_CHANGE)


@router.post(
    "/changes/{change_id}/simulation",
    description="Try again: tries the change on practice copies again once its last try got no "
    "answer or didn't finish (ADR 0054). Only while it is checked: once Deploy to live was "
    "pressed, its practice result stays as it is (ADR 0061). It answers at once with the try "
    "running. 409, with words to show, when there is nothing to try again or it is being tried.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def try_a_change_again(
    change_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).try_again(change_id, principal), NO_SUCH_CHANGE)


@router.post(
    "/changes/{change_id}/discard",
    description="Drops a change nobody has decided on yet, and its copy in n8n. The live version "
    "stays as it is.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def discard_a_change(
    change_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).discard(change_id, principal), NO_SUCH_CHANGE)


@router.post(
    "/changes/{change_id}/refinements",
    description="Fix it for me on practice copies (ADR 0055, amended 9 Dec 2026), once the "
    "change's checked candidate failed a case there. The coordinator of Fix it for me drafts a "
    "fix of the blocks where a case failed, and code decides when it is done. A fix that every "
    "case passed becomes the change's next read-back, which is checked again and goes live only "
    "through Deploy to live. Nothing turns on and nothing is written. Only where Simulation "
    "mode's model is on and a model is connected. It answers at once with the fix under way. "
    "409, with words to show, when there is nothing to fix, one is under way, this candidate "
    "was fixed already, or the AI service didn't start it, when nothing was tried and Fix it "
    "for me stays offered.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def fix_a_change(change_id: str, principal: WorkflowOperator, request: Request) -> ChangeView:
    refinements = getattr(request.app.state, "change_refinements", None)
    if refinements is None:
        raise HTTPException(409, FIX_OFF)
    return _answered(await refinements.start(change_id, principal), NO_SUCH_CHANGE)
