"""A change to a live workflow's routes (ADR 0058, decision 5): an Operator with n8n access makes a
sandbox copy of the version in use, changes it in the sandbox n8n, presses Done and sends it for
approval. Anyone on the team who is signed in may read a change. The yes goes through the set-up
approval page, which leads with what changed."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.changes import Changes, ChangeView, WorkflowChangeOut
from platform_api.builder.drafted_workflows import Forbidden, NotFound, Refused, Unavailable
from platform_api.builder.http import NO_SUCH, NOT_FOUND, WorkflowOperator
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

NO_SUCH_CHANGE = "No such change"
NOT_HERE = "Changing a workflow through the sandbox isn't set up here."
REFUSED = {
    409: error_response("Why not now, in words to show"),
    503: error_response("The sandbox n8n didn't do it, so nothing changed"),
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
    description="Whether you can make a sandbox copy of the workflow to change it now, why not "
    "in words to show, and its newest change. Where there is no sandbox n8n it is never offered, "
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
    description="Make a sandbox copy to change: copies the version in use into the sandbox n8n, "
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
    description="Reads the copy back from the sandbox n8n, with the platform's keys and settings "
    "put back, grades it with the safety checker and tries it on practice systems. Only the "
    "person who made the copy can. Pressing it again answers the change as it stands.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def done_with_a_change(
    change_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).done(change_id, principal), NO_SUCH_CHANGE)


@router.post(
    "/changes/{change_id}/send",
    description="Sends the change for a set-up approval, once its scenarios ran and it passes the "
    "safety check. The person who made it and the sender can't approve it, and a change to who "
    "can use a system needs two Approvers, one after the other. Sending again answers the same.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def send_a_change(
    change_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).send(change_id, principal), NO_SUCH_CHANGE)


@router.post(
    "/changes/{change_id}/discard",
    description="Drops a change nobody has decided on yet, and its sandbox copy. The live version "
    "stays as it is.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_CHANGE), **REFUSED},
)
async def discard_a_change(
    change_id: str, principal: WorkflowOperator, changes: CurrentChanges
) -> ChangeView:
    return _answered(await _here(changes).discard(change_id, principal), NO_SUCH_CHANGE)
