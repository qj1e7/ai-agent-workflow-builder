import asyncio
import json
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import suppress
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal, PeopleDirectory
from platform_api.builder.drafted_views import (
    DeployApprovalView,
    DeployDecisionIn,
    DraftAnswerIn,
    DraftChangeIn,
    DraftChoiceView,
    DraftDeployIn,
    DraftedListView,
    DraftedWorkflowView,
    DraftInN8nIn,
    DraftProgress,
    DraftSimulationIn,
    DraftWorkflowIn,
    NewerRevisionOut,
    PlaceChoicesOut,
)
from platform_api.builder.drafted_workflows import (
    NEWER_BELOW,
    DraftedWorkflows,
    Forbidden,
    NotFound,
    Refused,
    Unavailable,
)
from platform_api.builder.http import Operator, operators_only
from platform_api.builder.refinements import OFF
from platform_api.shared import Principal, may_act_as
from platform_api.wire import ErrorBody, Responses, error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

DRAFT_WORKFLOWS = "Only an Operator can draft workflows. Ask an Operator on the team."
NO_SUCH_DRAFT = "No such drafted workflow"
PROGRESS_POLL_SECONDS = 0.75
NO_SUCH_APPROVAL = "No such deploy approval"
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


NOT_CHANGED: Final[Responses] = {
    409: {
        "model": NewerRevisionOut | ErrorBody,
        "description": "Refused, with the words the card shows, and nothing changed. When the "
        f"revision named is not the newest, “{NEWER_BELOW}” with the newest revision's number.",
    }
}
"""The 409 of a change, a deploy, an answer, Edit in n8n, a simulation and a refinement of a
drafted workflow."""


def _answered(
    answer: DraftedWorkflowView | Refused | NotFound | Forbidden | Unavailable,
) -> DraftedWorkflowView | JSONResponse:
    """The drafted workflow, or the refusal: one for a revision that is no longer the newest names
    the newest, so the client can show it before the person asks again."""
    if isinstance(answer, Refused) and answer.newest is not None:
        body = NewerRevisionOut(detail=answer.words, revision=answer.newest)
        return JSONResponse(status_code=409, content=body.model_dump(mode="json"))
    _refused(answer)
    assert isinstance(answer, DraftedWorkflowView)
    return answer


@router.post(
    "/drafted-workflows",
    status_code=202,
    description="Starts the workflow drafter on an Operator's words, unchanged (ADR 0051). It "
    "answers at once with the drafted workflow drafting its first revision. Read it again to see "
    "the plan laid out, checked and reported. Words shaped like a key are refused, and nothing is "
    "kept or sent. The same Idempotency-Key answers the drafted workflow it started.",
    responses={
        **OPERATORS_ONLY,
        409: error_response("Don't paste keys here. An Admin adds keys in Settings."),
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
    description="Start a draft in n8n (ADR 0058, point 6): makes a drafted workflow from "
    "nothing, with one Manual Trigger, and opens it at once in your own space in n8n "
    "n8n, as Edit in n8n opens a draft. It answers where it is in n8n's editor. "
    "Done in n8n reads it back as a new revision, checked and tried on practice copies as any "
    "drafted workflow is, and it goes live through the same Deploy to live. Only an Operator with "
    "n8n "
    "access and a ready account in n8n can. The same Idempotency-Key answers the "
    "drafted workflow it made, opened again. 403 without n8n access, 409 while your account "
    "there isn't ready, n8n's error workflow isn't loaded, or there is no practice n8n here, 503 "
    "when n8n didn't answer. The platform's own n8n never takes it.",
    responses={
        **OPERATORS_ONLY,
        503: error_response("n8n didn't answer"),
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
    description="Drafted workflows not in the platform's n8n yet, the newest saved first, so a "
    "draft can be found again once the chat that made it is gone: the ones you described, or with "
    "use_case_id the one that becomes that workflow once deployed, whoever described it, as "
    "anyone on the team who is signed in may read a drafted workflow. Its Sticky Note in n8n links "
    "to /workflows/{use_case_id}. One that couldn't be drafted is left out, and one Deploy to live "
    "moved is a workflow on GET /api/v1/use-cases.",
    responses={**SIGNED_IN},
)
async def list_drafted(
    principal: CurrentPrincipal,
    drafted: CurrentDrafted,
    use_case_id: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> DraftedListView:
    return await drafted.listed(principal, use_case_id)


CARD_PLACES: Final[Mapping[str, Literal["repository", "confluence_page"]]] = {
    "github_repo": "repository",
    "confluence_page": "confluence_page",
}
"""The kind of place each set-up card input names."""


@router.get(
    "/place-choices/{kind}",
    description="A set-up card input's pick list (DG15): a GitHub repository or a Confluence "
    "page, the team's own first, then each other one the system's key on Settings, Systems can "
    "see, read only and kept half a minute. A system nobody added, or one that didn't answer, "
    "gives only the team's own, and why_short says why when it didn't answer. Operators only.",
    responses={**OPERATORS_ONLY},
)
async def read_place_choices(
    kind: Literal["github_repo", "confluence_page"],
    principal: Operator,
    drafted: CurrentDrafted,
) -> PlaceChoicesOut:
    offered, why = await drafted.choices(CARD_PLACES[kind])
    return PlaceChoicesOut(
        kind=kind,
        choices=[DraftChoiceView(value=n.value, label=n.name) for n in offered],
        why_short=why,
    )


@router.get(
    "/drafted-workflows/{drafted_id}",
    description="A drafted workflow's newest revision: its state, steps, code's report, the "
    "settings still needed, the flags, whether Deploy to live can be pressed and why not, and its "
    "deploy approval and deploy once there are. Anyone on the team who is signed in may read it, "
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


@router.get(
    "/drafted-workflows/{drafted_id}/progress",
    description="Stream the latest reached step of one draft revision. A stage event has "
    "revision, sequence and stage. A complete event only tells the caller to read the card. "
    "Reading progress never starts or retries drafting.",
    responses={
        **SIGNED_IN,
        404: error_response(NO_SUCH_DRAFT),
        200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
    },
    response_class=StreamingResponse,
)
async def draft_progress(
    request: Request,
    drafted_id: str,
    revision: Annotated[int, Query(ge=1)],
    principal: CurrentPrincipal,
    drafted: CurrentDrafted,
) -> StreamingResponse:
    first_signal = drafted.next_progress(drafted_id, revision)
    first = await drafted.progress(drafted_id, revision)
    if isinstance(first, NotFound):
        raise HTTPException(404, NO_SUCH_DRAFT)
    people: PeopleDirectory = request.app.state.people

    async def stream() -> AsyncIterator[str]:
        step = first
        signal = first_signal
        sequence = 0
        last_check = last_event = time.monotonic()
        while isinstance(step, DraftProgress):
            now = time.monotonic()
            if now - last_check >= 60:
                if await people.person(principal.user_id) is None:
                    return
                if principal.real is not None:
                    real = await people.person(principal.real.user_id)
                    if real is None or not may_act_as(real.roles):
                        return
                last_check = now
            if step.sequence > sequence:
                sequence = step.sequence
                yield f"id: {sequence}\nevent: stage\ndata: {step.model_dump_json()}\n\n"
                last_event = now
            elif now - last_event >= 15:
                yield ": keep-alive\n\n"
                last_event = now
            with suppress(TimeoutError):
                await asyncio.wait_for(signal.wait(), PROGRESS_POLL_SECONDS)
            signal = drafted.next_progress(drafted_id, revision)
            step = await drafted.progress(drafted_id, revision)
        done = json.dumps({"revision": revision})
        yield f"event: complete\ndata: {done}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/drafted-workflows/{drafted_id}/changes",
    status_code=202,
    response_model=DraftedWorkflowView,
    description="A change asked for in the chat. The drafter gets the plan as it stands and these "
    "words, and its whole new plan becomes the next revision, drafting now. A setting with the "
    "same id and kind keeps its value unless the words change it. An edit can replace a pending "
    "deploy approval only when replace_approval_id identifies that exact request. Any Operator "
    "may ask for a change, and so becomes a party to its deploy. 409 for a question, an "
    "unclear change, a missing or stale approval confirmation, "
    "when the revision named is not the newest, with the newest revision's number, when it is "
    "still drafting, or when it is being deployed or is on Workflows. A deploy that ended with "
    "nothing live leaves it a draft to change. The same Idempotency-Key from the same person on "
    "this drafted workflow answers it as it is now, with the revision that key made, and makes "
    "no other.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT), **NOT_CHANGED},
)
async def change_drafted(
    drafted_id: str,
    body: DraftChangeIn,
    principal: Drafter,
    drafted: CurrentDrafted,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> DraftedWorkflowView | JSONResponse:
    return _answered(
        await drafted.change(
            drafted_id,
            principal,
            body.revision,
            body.words,
            idempotency_key,
            from_chat=body.from_chat,
            replace_approval_id=body.replace_approval_id,
        )
    )


@router.post(
    "/drafted-workflows/{drafted_id}/deploy",
    description="Deploy to live (ADR 0061): moves the newest revision into the platform's n8n, "
    "runs the real check, which writes nothing, and turns it on once the test passes. While "
    "approval is on, it first waits for any Approver who is not a party: the person who "
    "described it, everyone who changed it or answered its questions, and the person who pressed. "
    "The request goes to the Teams channel with a link to the approval page. With the switch "
    "off, it goes at once, and a request still waiting is withdrawn. Pressing again while a "
    "deploy is on its way answers that deploy, and tries again a step n8n didn't take. From the "
    "workflow's page, it names the digest of the version the page drew, and goes only with that "
    "version. 409, with the words the card shows, while any setting is still needed or the check "
    "found a flag, and with the newest revision's number when the revision named is not the "
    "newest.",
    response_model=DraftedWorkflowView,
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT), **NOT_CHANGED},
)
async def deploy_drafted(
    drafted_id: str, body: DraftDeployIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView | JSONResponse:
    return _answered(await drafted.deploy(drafted_id, principal, body.revision, body.digest))


@router.post(
    "/drafted-workflows/{drafted_id}/answers",
    description="An answer to the drafted workflow's question, or a guessed setting changed: one "
    "of the question's choices, or what the person typed (ADR 0051, section 5). Code reads it and "
    "lays out the next revision, with no model. A run time, a Jira project, a channel, an "
    "address, the Approvers and a write key are never guessed: a typed one counts only when code "
    "reads it and finds it in the team's own data. 409, with the words the card shows, when code "
    "reads nothing in it, when it is shaped like a key, when the revision named is not the newest "
    "(with the newest revision's number), or while it is open in n8n or isn't a draft. The person "
    "who answers becomes a party to its deploy.",
    response_model=DraftedWorkflowView,
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT), **NOT_CHANGED},
)
async def answer_drafted(
    drafted_id: str, body: DraftAnswerIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView | JSONResponse:
    return _answered(await drafted.answer(drafted_id, principal, body))


@router.post(
    "/drafted-workflows/{drafted_id}/n8n",
    response_model=DraftedWorkflowView,
    description="Edit in n8n: opens the newest revision's copy in n8n, in your own "
    "space there, without the platform's keys, and answers where it is in n8n's "
    "editor (ADR 0058, decision 3). The copy is made, or changed back to the revision should "
    "anyone have changed it since. Only an Operator with n8n access and a ready account in the "
    "practice n8n can. Nothing else changes it until Done in n8n reads it back or you stop "
    "editing. Opening it again "
    "changes nothing. 403 without n8n access, 409 while it isn't a draft, n8n refused "
    "it, your account there isn't ready, or there is no practice n8n here, 503 when n8n "
    "n8n didn't answer. The platform's own n8n never takes a draft.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_DRAFT),
        **NOT_CHANGED,
        503: error_response("n8n didn't answer"),
    },
)
async def edit_drafted_in_n8n(
    drafted_id: str, body: DraftInN8nIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView | JSONResponse:
    return _answered(await drafted.open_in_n8n(drafted_id, principal, body.revision))


@router.post(
    "/drafted-workflows/{drafted_id}/n8n/done",
    description="Done in n8n: reads the copy you edited in n8n back as a new "
    "revision, laid out again with the platform's keys and checked again, and tries it on "
    "practice copies again. Your copy becomes the new revision's copy. A value typed there "
    "counts as filled once it passes the same check as in the chat, and a placeholder left there "
    "is still needed. Only the person who opened it can. 409, with what the copy holds that the "
    "platform can't read back, such as something shaped like a key, and it stays open to put "
    "right. 503 when n8n didn't show it.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_DRAFT),
        503: error_response("n8n didn't show it"),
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
    description="Stop editing in n8n: what you changed in n8n is not kept. Your copy "
    "is changed back to the revision and leaves your space there, and the drafted workflow can "
    "be changed, opened again or turned on. Only the person who opened it can. Stopping one "
    "nobody has open changes nothing. 503 when n8n didn't take the copy back, and it "
    "stays open.",
    responses={
        **OPERATORS_ONLY,
        404: error_response(NO_SUCH_DRAFT),
        503: error_response("n8n didn't take the copy back"),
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
    "copies in n8n are removed. A deploy approval still waiting is withdrawn, so no "
    "Approver can approve it, and its Teams card says so. The record stays, with who discarded "
    "it and when. Only the Operator who drafted it can. 409, with words to show, while it is "
    "drafting, open in n8n, being deployed or deployed. Discarding it again changes "
    "nothing.",
    responses={
        **OPERATORS_ONLY,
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
    response_model=DraftedWorkflowView,
    description="Tries the newest revision on practice copies again (ADR 0054, PR 7), once its "
    "last try wasn't run or didn't finish, and a draft's once its try finished too. It answers "
    "at once with the simulation running. A simulation is not a run: it is never in Recent runs "
    "or the activity log, and never stands in for the check Turn on starts. 409, with words "
    "to show, where there is no simulation n8n, while it is being tried, while a deploy of the "
    "draft is on its way or once its deploy's check failed, or when the revision named is "
    "not the newest.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT), **NOT_CHANGED},
)
async def simulate_drafted_again(
    drafted_id: str, body: DraftSimulationIn, principal: Drafter, drafted: CurrentDrafted
) -> DraftedWorkflowView | JSONResponse:
    return _answered(await drafted.simulate_again(drafted_id, principal, body.revision))


@router.post(
    "/drafted-workflows/{drafted_id}/refinements",
    response_model=DraftedWorkflowView,
    description="Starts refining the newest revision's Check on practice copies (ADR 0054, "
    "section 7), once its simulation failed a case or no case reached a block. The coordinator "
    "of Fix it for me drafts a change, and code decides when it is done. A refined draft is a new "
    "revision that goes through the normal Check. Nothing turns on and nothing is written. Only "
    "where Simulation mode's model is on and a model is connected. It answers at once with the "
    "refinement under way. 409, with words to show, when there is nothing to refine, one is "
    "under way, this revision was refined already, or the revision named is not the newest.",
    responses={**OPERATORS_ONLY, 404: error_response(NO_SUCH_DRAFT), **NOT_CHANGED},
)
async def refine_drafted(
    drafted_id: str, body: DraftSimulationIn, principal: Drafter, request: Request
) -> DraftedWorkflowView | JSONResponse:
    refinements = getattr(request.app.state, "refinements", None)
    if refinements is None:
        raise HTTPException(409, OFF)
    return _answered(await refinements.start(drafted_id, principal, body.revision))


@router.get(
    "/deploy-approvals/{approval_id}",
    description="A deploy approval as its page shows it: code's report of the exact version its "
    "digest binds, each system it uses with the address and account its deploy record keeps, "
    "whether each write waits for an Approver, and when, and whether the signed-in person may "
    "decide it now. A party to it never may, and nobody may while today's rules find a flag in "
    "it or a setting still needed. Anyone on the team who is signed in may read it.",
    responses={**SIGNED_IN, 404: error_response(NO_SUCH_APPROVAL)},
)
async def read_deploy_approval(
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
) -> DeployApprovalView:
    view = await drafted.approval(approval_id, principal, reworded)
    if view is None:
        raise HTTPException(404, NO_SUCH_APPROVAL)
    return view


@router.post(
    "/deploy-approvals/{approval_id}/decisions",
    status_code=201,
    description="An Approver's Approve and deploy, or Decline, for the version with this digest. "
    "One Approver who is not a party decides. A decline needs a reason from the short list. Once "
    "approved, the deploy goes on: the platform moves the version into n8n, read back and "
    "compared by digest, runs the real check and turns it on. Approval is refused while "
    "today's rules find a flag in the version or a setting still needed. 200 when the same "
    "decision was recorded before.",
    responses={
        **SIGNED_IN,
        200: {"model": DeployApprovalView, "description": "Recorded before"},
        403: error_response("This person can't decide it now, with why"),
        404: error_response(NO_SUCH_APPROVAL),
        422: error_response(DECLINE_NEEDS_A_REASON),
    },
)
async def decide_deploy(
    approval_id: str,
    body: DeployDecisionIn,
    principal: CurrentPrincipal,
    drafted: CurrentDrafted,
    response: Response,
) -> DeployApprovalView:
    if body.verdict == "decline" and body.reason is None:
        raise HTTPException(422, DECLINE_NEEDS_A_REASON)
    if body.verdict == "approve" and body.reason is not None:
        raise HTTPException(422, APPROVE_HAS_NO_REASON)
    match await drafted.decide(approval_id, principal, body):
        case Forbidden(words=words):
            raise HTTPException(403, words)
        case NotFound():
            raise HTTPException(404, NO_SUCH_APPROVAL)
        case (view, recorded_now):
            response.status_code = 201 if recorded_now else 200
            return view
