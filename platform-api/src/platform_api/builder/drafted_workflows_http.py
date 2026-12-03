from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.drafted_views import (
    DraftAnswerIn,
    DraftChangeIn,
    DraftedListView,
    DraftedWorkflowView,
    DraftInN8nIn,
    DraftSendIn,
    DraftSimulationIn,
    DraftWorkflowIn,
    SetUpApprovalView,
    SetUpDecisionIn,
)
from platform_api.builder.drafted_workflows import (
    DraftedWorkflows,
    Forbidden,
    NotFound,
    Refused,
    Unavailable,
)
from platform_api.builder.http import operators_only
from platform_api.builder.refinements import OFF
from platform_api.shared import Principal
from platform_api.wire import error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

DRAFT_WORKFLOWS = "Only an Operator can draft workflows. Ask an Operator on the team."
NO_SUCH_DRAFT = "No such drafted workflow"
NO_SUCH_SET_UP = "No such set-up approval"
DECLINE_NEEDS_A_REASON = "Pick a reason to decline."
APPROVE_HAS_NO_REASON = "Only a decline has a reason."

Drafter = Annotated[Principal, Depends(operators_only(DRAFT_WORKFLOWS))]


def current_drafted(request: Request) -> DraftedWorkflows:
    drafted: DraftedWorkflows = request.app.state.drafted
    return drafted


CurrentDrafted = Annotated[DraftedWorkflows, Depends(current_drafted)]


def _refused(answer: object) -> None:
    match answer:
        case NotFound():
            raise HTTPException(404, NO_SUCH_DRAFT)
        case Refused(words):
            raise HTTPException(409, words)
        case Forbidden(words):
            raise HTTPException(403, words)
        case Unavailable(words):
            raise HTTPException(503, words)
        case _:
            pass


@router.post(
    "/drafted-workflows",
    status_code=202,
    description="Starts the workflow drafter on an Operator's words, unchanged (ADR 0051). It "
    "answers at once with the drafted workflow drafting its first revision. Read it again to see "
    "the plan laid out, checked and reported. Words shaped like a key are refused, and nothing is "
    "kept or sent. The same Idempotency-Key answers the drafted workflow it started.",
    responses={
        **OPERATORS_ONLY,
        409: error_response("Don't paste keys here. An Operator adds keys in Settings."),
    },
)
async def start_drafting(
    body: DraftWorkflowIn,
    principal: Drafter,
    drafted: CurrentDrafted,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> DraftedWorkflowView:
    answer = await drafted.start(principal, body.words, idempotency_key)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/in-sandbox",
    status_code=201,
    description="Build it in the sandbox (ADR 0058, point 6): makes a drafted workflow from "
    "nothing, with one Manual Trigger, and opens it at once in your own space in the sandbox "
    "n8n, as Edit in n8n opens a draft. It answers where it is in the sandbox n8n's editor. "
    "Done in n8n reads it back as a new revision, checked and tried on practice systems as any "
    "drafted workflow is, and it is sent for the same set-up approval. Only an Operator with n8n "
    "access and a ready account in the sandbox n8n can. The same Idempotency-Key answers the "
    "drafted workflow it made, opened again. 403 without n8n access, 409 while your account "
    "there isn't ready, n8n's error workflow isn't loaded, or there is no sandbox n8n here, 503 "
    "when the sandbox n8n didn't answer. The platform's own n8n never takes it.",
    responses={
        **OPERATORS_ONLY,
        503: error_response("The sandbox n8n didn't answer"),
    },
)
async def build_in_sandbox(
    principal: Drafter,
    drafted: CurrentDrafted,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> DraftedWorkflowView:
    answer = await drafted.build_in_sandbox(principal, idempotency_key)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.get(
    "/drafted-workflows",
    description="Drafted workflows not set up yet, the newest saved first, so a draft can be "
    "found again once the chat that made it is gone: the ones you described, or with "
    "use_case_id the one that becomes that workflow once set up, whoever described it, as anyone "
    "on the team who is signed in may read a drafted workflow. Its Sticky Note in n8n links to "
    "/workflows/{use_case_id}. One that couldn't be drafted is left out, and one set up is a "
    "workflow on GET /api/v1/use-cases.",
    responses={**SIGNED_IN},
)
async def list_drafted(
    principal: CurrentPrincipal,
    drafted: CurrentDrafted,
    use_case_id: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> DraftedListView:
    return await drafted.listed(principal, use_case_id)


@router.get(
    "/drafted-workflows/{drafted_id}",
    description="A drafted workflow's newest revision: its state, steps, code's report, the "
    "settings still needed, the flags, whether it can be sent for approval and why not, and its "
    "set-up approval and set-up once there are. Anyone on the team who is signed in may read it, "
    "as anyone may read a workflow's report.",
    responses={**SIGNED_IN, 404: error_response(NO_SUCH_DRAFT)},
)
async def read_drafted(
    drafted_id: str, principal: CurrentPrincipal, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    view = await drafted.view(drafted_id, principal)
    if view is None:
        raise HTTPException(404, NO_SUCH_DRAFT)
    return view


@router.post(
    "/drafted-workflows/{drafted_id}/changes",
    status_code=202,
    description="A change asked for in the chat. The drafter gets the plan as it stands and these "
    "words, and its whole new plan becomes the next revision, drafting now. A setting with the "
    "same id and kind keeps its value unless the words change it. A set-up approval still waiting "
    "is replaced. Any Operator may ask for a change, and so becomes a party to its set-up "
    "approval. 409 when the revision named is not the newest, it is still drafting, or its "
    "approval is set up or being set up. A set-up that was refused or given up leaves it a draft "
    "to change.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT)},
)
async def change_drafted(
    drafted_id: str, body: DraftChangeIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.change(drafted_id, principal, body.revision, body.words)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/send",
    description="Sends the newest revision for a set-up approval, to any Approver who is not a "
    "party: the person who described it, everyone who changed it, and the sender. It goes to the "
    "Teams channel with a link to the approval page. 409, with the words the card shows, while "
    "any setting is still needed, when the check found a flag, or when it changes someone's "
    "access, until those steps are built.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT)},
)
async def send_drafted(
    drafted_id: str, body: DraftSendIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.send(drafted_id, principal, body.revision)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/answers",
    description="An answer to the drafted workflow's question, or a guessed setting changed: one "
    "of the question's choices, or what the person typed (ADR 0051, section 5). Code reads it and "
    "lays out the next revision, with no model. A run time, a Jira project, a channel, an "
    "address, the Approvers and a write key are never guessed: a typed one counts only when code "
    "reads it and finds it in the team's own data. 409, with the words the card shows, when code "
    "reads nothing in it, when it is shaped like a key, when the revision named is not the newest, "
    "or while it is open in n8n or isn't a draft. The person who answers becomes a party to its "
    "set-up approval.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT)},
)
async def answer_drafted(
    drafted_id: str, body: DraftAnswerIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.answer(drafted_id, principal, body)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/n8n",
    description="Edit in n8n: opens the newest revision's copy in the sandbox n8n, in your own "
    "space there, without the platform's keys, and answers where it is in the sandbox n8n's "
    "editor (ADR 0058, decision 3). The copy is made, or changed back to the revision should "
    "anyone have changed it since. Only an Operator with n8n access and a ready account in the "
    "sandbox n8n can. Nothing else changes it until Done in n8n reads it back or you stop "
    "editing. Opening it again "
    "changes nothing. 403 without n8n access, 409 while it isn't a draft, the sandbox refused "
    "it, your account there isn't ready, or there is no sandbox n8n here, 503 when the sandbox "
    "n8n didn't answer. The platform's own n8n never takes a draft.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_DRAFT),
        503: error_response("The sandbox n8n didn't answer"),
    },
)
async def edit_drafted_in_n8n(
    drafted_id: str, body: DraftInN8nIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.open_in_n8n(drafted_id, principal, body.revision)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/n8n/done",
    description="Done in n8n: reads the copy you edited in the sandbox n8n back as a new "
    "revision, laid out again with the platform's keys and checked again, and tries it on "
    "practice systems again. Your copy becomes the new revision's copy. A value typed there "
    "counts as filled once it passes the same check as in the chat, and a placeholder left there "
    "is still needed. Only the person who opened it can. 409, with what the copy holds that the "
    "platform can't read back, such as something shaped like a key, and it stays open to put "
    "right. 503 when the sandbox n8n didn't show it.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_DRAFT),
        503: error_response("The sandbox n8n didn't show it"),
    },
)
async def done_drafted_in_n8n(
    drafted_id: str, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.done_in_n8n(drafted_id, principal)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/n8n/stop",
    description="Stop editing in n8n: what you changed in the sandbox n8n is not kept. Your copy "
    "is changed back to the revision and leaves your space there, and the drafted workflow can "
    "be changed, opened again or turned on. Only the person who opened it can. Stopping one "
    "nobody has open changes nothing. 503 when the sandbox n8n didn't take the copy back, and it "
    "stays open.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_DRAFT),
        503: error_response("The sandbox n8n didn't take the copy back"),
    },
)
async def stop_drafted_in_n8n(
    drafted_id: str, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.stop_in_n8n(drafted_id, principal)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/discard",
    description="Discard: the drafted workflow leaves Workflows and Home for good, and its "
    "copies in the sandbox n8n are removed. A set-up approval still waiting is withdrawn, so no "
    "Approver can approve it, and its Teams card says so. The record stays, with who discarded "
    "it and when. Only the Operator who drafted it can. 409, with words to show, while it is "
    "drafting, open in the sandbox, approved or set up. Discarding it again changes nothing.",
    responses={
        **OPERATORS_ONLY,
        403: error_response("Only the Operator who drafted it can discard it"),
        404: error_response(NO_SUCH_DRAFT),
    },
)
async def discard_drafted(
    drafted_id: str, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.discard(drafted_id, principal)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/simulation",
    description="Tries the newest revision on practice systems again (ADR 0054, PR 7), once its "
    "last try wasn't run or didn't finish. It answers at once with the simulation running. A "
    "simulation is not a run: it is never in Recent runs or the activity log, and never stands "
    "in for the test run Turn on starts. 409, with words to show, where there is no simulation "
    "n8n, while it is being tried, or when the revision named is not the newest.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT)},
)
async def simulate_drafted_again(
    drafted_id: str, body: DraftSimulationIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.simulate_again(drafted_id, principal, body.revision)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/refinements",
    description="Starts refining the newest revision's Check on practice systems (ADR 0054, "
    "section 7), once its simulation failed a case or no case reached a block. The coordinator "
    "of Fix it for me drafts a change, and code decides when it is done. A refined draft is a new "
    "revision that goes through the normal Check. Nothing turns on and nothing is written. Only "
    "where Simulation mode's model is on and a model is connected. It answers at once with the "
    "refinement under way. 409, with words to show, when there is nothing to refine, one is "
    "under way, this revision was refined already, or the revision named is not the newest.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT)},
)
async def refine_drafted(
    drafted_id: str, body: DraftSimulationIn, principal: Drafter, request: Request
) -> DraftedWorkflowView:
    refinements = getattr(request.app.state, "refinements", None)
    if refinements is None:
        raise HTTPException(409, OFF)
    answer = await refinements.start(drafted_id, principal, body.revision)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows/{drafted_id}/set-up",
    description="Tries the set-up of an approved revision again, after n8n didn't take it.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT)},
)
async def set_up_drafted_again(
    drafted_id: str, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView:
    answer = await drafted.set_up_again(drafted_id, principal)
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.get(
    "/setup-approvals/{approval_id}",
    description="A set-up approval as its page shows it: code's report of the exact revision "
    "its digest binds, and whether the signed-in person may decide it now. A party to it never "
    "may, and nobody may while today's rules find a flag in it, a setting still needed, or a "
    "change to someone's access. Anyone on the team who is signed in may read it.",
    responses={**SIGNED_IN, 404: error_response(NO_SUCH_SET_UP)},
)
async def read_set_up_approval(
    approval_id: str,
    principal: CurrentPrincipal,
    drafted: CurrentDrafted,
    reworded: Annotated[
        bool,
        Query(
            description="For a fix, also ask the AI model to smooth the report's in-short. It "
            "is help for the reader, never the check, and stays null when any check fails."
        ),
    ] = False,
) -> SetUpApprovalView:
    view = await drafted.approval(approval_id, principal, reworded)
    if view is None:
        raise HTTPException(404, NO_SUCH_SET_UP)
    return view


@router.post(
    "/setup-approvals/{approval_id}/decisions",
    status_code=201,
    description="An Approver's approve or decline to set up the revision with this digest. One "
    "Approver who is not a party decides. A decline needs a reason from the short list. Once "
    "approved, the platform sets it up as a Draft in n8n, read back and compared by digest. "
    "Approval is refused while today's rules find a flag in the revision, a setting still needed, "
    "or a change to someone's access. 200 when the same decision was recorded before.",
    responses={
        **SIGNED_IN,
        200: {"model": SetUpApprovalView, "description": "Recorded before"},
        403: error_response("This person can't decide it now, with why"),
        404: error_response(NO_SUCH_SET_UP),
        422: error_response(DECLINE_NEEDS_A_REASON),
    },
)
async def decide_set_up(
    approval_id: str,
    body: SetUpDecisionIn,
    principal: CurrentPrincipal,
    drafted: CurrentDrafted,
    response: Response,
) -> SetUpApprovalView:
    if body.verdict == "decline" and body.reason is None:
        raise HTTPException(422, DECLINE_NEEDS_A_REASON)
    if body.verdict == "approve" and body.reason is not None:
        raise HTTPException(422, APPROVE_HAS_NO_REASON)
    match await drafted.decide(approval_id, principal, body):
        case Forbidden(words=words):
            raise HTTPException(403, words)
        case NotFound():
            raise HTTPException(404, NO_SUCH_SET_UP)
        case (view, recorded_now):
            response.status_code = 201 if recorded_now else 200
            return view
