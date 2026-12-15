"""Fix it for me's routes (ADR 0055, PR 6): an Operator asks for a fix on a stopped run, anyone on
the team reads it, an Operator turns it back on after an Approver's yes, and answers the question
a handed-back fix asks. The Portal's button comes with PR 7."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.drafted_workflows import NotFound, Refused
from platform_api.builder.fixes import YES_FIRST, FixAnswerIn, Fixes, FixView
from platform_api.builder.http import operators_only
from platform_api.shared import Principal, RunId
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

ASK_FOR_FIXES = "Only an Operator can ask for a fix. Ask an Operator on the team."
NO_SUCH_FIX = "No such fix"
NO_SUCH_RUN = "No such run"
NOT_HERE = "Fix it for me isn’t set up here."

FixAsker = Annotated[Principal, Depends(operators_only(ASK_FOR_FIXES))]


def current_fixes(request: Request) -> Fixes | None:
    return getattr(request.app.state, "fixes", None)


CurrentFixes = Annotated[Fixes | None, Depends(current_fixes)]


def _here(fixes: Fixes | None) -> Fixes:
    """The fixes, once the request is valid and authorized. An app the wiring never set up
    answers 503."""
    if fixes is None:
        raise HTTPException(503, NOT_HERE)
    return fixes


def _answered(answer: FixView | Refused | NotFound, missing: str = NO_SUCH_FIX) -> FixView:
    match answer:
        case Refused(words):
            raise HTTPException(409, words)
        case NotFound():
            raise HTTPException(404, missing)
        case _:
            return answer


@router.post(
    "/runs/{run_id}/fixes",
    status_code=202,
    description="Starts Fix it for me on a stopped run (ADR 0055). platform-api writes the fix's "
    "start with who asked, from the session, mints its token only once the log took the start, "
    "and asks the agent runtime to run the coordinator. It answers at once, while the fix "
    "drafts. Only for a drafted workflow, set up as it was approved and still that version, "
    "one fix at a time, and only while FIX_MODEL is on.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_RUN),
        409: error_response("Why no fix can start on this run now"),
        503: error_response(NOT_HERE),
    },
)
async def ask_for_a_fix(run_id: RunId, principal: FixAsker, fixes: CurrentFixes) -> FixView:
    return _answered(await _here(fixes).start(run_id, principal), NO_SUCH_RUN)


@router.get(
    "/fixes/{fix_id}",
    description="A fix as it stands, in one state with code's words for it. A handed-back fix "
    "asks for the one setting a fix never changes itself. Anyone on the team who is signed in "
    "may read it.",
    responses={**SIGNED_IN, 404: error_response(NO_SUCH_FIX), 503: error_response(NOT_HERE)},
)
async def read_a_fix(fix_id: str, principal: CurrentPrincipal, fixes: CurrentFixes) -> FixView:
    return _answered(await _here(fixes).view(fix_id, principal))


@router.post(
    "/fixes/{fix_id}/deploy",
    status_code=202,
    description="Deploy to live (ADR 0061), once the fix is ready. With the approval switch on, "
    "one Approver who isn't a party approves it first: whoever asked for the fix, answered its "
    "question or wrote the stopped version, and the person who pressed. A fix approved before "
    "Deploy to live needs no new approval. With the switch off, it goes at once. Either way the "
    "fix goes in beside the version in use, its check tries it, which writes nothing, and the "
    "workflow goes back on with it only once that passed. Pressing again while it is on its way "
    "is refused with where it stands, unless approval was turned off since or a step gave up. "
    "A fix an Approver said no to never goes live.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_FIX),
        409: error_response(YES_FIRST),
        503: error_response(NOT_HERE),
    },
)
async def deploy_a_fix(fix_id: str, principal: FixAsker, fixes: CurrentFixes) -> FixView:
    return _answered(await _here(fixes).deploy(fix_id, principal))


@router.post(
    "/fixes/{fix_id}/discard",
    description="Discard: drops a fix nobody has decided on yet, as a change's discard does. A "
    "deploy approval still waiting is withdrawn, so no Approver can approve it, and the fix and "
    "its deploy keep who discarded it. 409, with words to show, while it is being drafted, once "
    "an Approver decided on it, or while it is being deployed. Discarding one that is over "
    "answers it as it is. The workflow stays as it was.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_FIX),
        409: error_response("Why the fix can't be discarded now"),
        503: error_response(NOT_HERE),
    },
)
async def discard_a_fix(fix_id: str, principal: FixAsker, fixes: CurrentFixes) -> FixView:
    return _answered(await _here(fixes).discard(fix_id, principal))


@router.post(
    "/fixes/{fix_id}/answers",
    description="The answer to the question a handed-back fix asks: the one setting a fix never "
    "changes itself. Code puts it in the stopped version, with no model, and the version it makes "
    "goes live only through Deploy to live, as any fix does. The person who answers is a party "
    "to it.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_FIX),
        409: error_response("There's no question to answer for this fix."),
        503: error_response(NOT_HERE),
    },
)
async def answer_a_fix(
    fix_id: str, body: FixAnswerIn, principal: FixAsker, fixes: CurrentFixes
) -> FixView:
    return _answered(await _here(fixes).answer(fix_id, principal, body))
