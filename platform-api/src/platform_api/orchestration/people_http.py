from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field

from platform_api.auth import SETTINGS_EDITORS_ONLY, SIGNED_IN, CurrentPrincipal, SettingsEditor
from platform_api.orchestration.approval_control import ApprovalControl, NothingWaiting
from platform_api.orchestration.confirmations import (
    HISTORY_SHOWN,
    Confirmation,
    ConfirmationDecision,
    ConfirmationKind,
    DecideRefusal,
    DecideRefused,
    confirmation_summary,
)
from platform_api.orchestration.model_settings import (
    AddressDecided,
    AskerGone,
    NotAnAdmin,
    NothingPending,
    OwnAddress,
    PendingChanged,
    SettingsOff,
)
from platform_api.orchestration.people import (
    MAX_DISPLAY_CHARS,
    MAX_EMAIL_CHARS,
    PeopleRefusal,
    Person,
    Refused,
)
from platform_api.orchestration.people_store import (
    ChoiceAsked,
    ConfirmationRow,
    Decided,
    HistoryLine,
    ModelAddress,
    NotFound,
    People,
    PersonRow,
)
from platform_api.orchestration.sandbox_staff import AccountState, SandboxStaff
from platform_api.orchestration.settings_http import CurrentApprovalControl, CurrentModelSettings
from platform_api.shared import Principal, Role, UserId
from platform_api.wire import ErrorBody, WireIn, WireModel, error_response

router = APIRouter()

type SettingsArea = Literal["people", "model", "approval", "systems", "downloads"]
type N8nAccountState = Literal["none", "invited", "ready"]


class PendingRoleOut(WireModel):
    role: Role
    on: bool = Field(description="True when it gives the role, false when it ends it.")
    confirmation_id: str
    asked_by: UserId
    asked_at: datetime


class PersonOut(WireModel):
    id: UserId
    display: str
    email: str
    operator: bool
    approver: bool
    admin: bool = Field(
        description="Whether this person holds the Admin role, which owns Settings (ADR 0069)."
    )
    pending_roles: list[PendingRoleOut] = Field(
        description="Each change to this person's roles that waits for a second Admin: giving "
        "the Approver or Admin role, or any change someone asked for their own roles (ADR 0069, "
        "section 3). Until it is confirmed, the person's roles stay as they are."
    )
    signed_in: bool = Field(description="Whether this person has signed in at least once.")
    n8n_access: bool = Field(
        description="Whether this person may open workflows in n8n's editor. Only an Operator "
        "who is no Approver holds it, and gaining the Approver role ends it."
    )
    n8n_account: N8nAccountState = Field(
        description="This person's account in n8n, where people edit (ADR 0058), as "
        "n8n last answered. invited: they have not set its password yet. none: there is "
        "none, as without n8n access, where no practice n8n is linked, or before they first look "
        "at their n8n access."
    )
    added_by: UserId
    added_at: datetime


class PeopleOut(WireModel):
    people: list[PersonOut]


class AddPersonIn(WireIn):
    email: str = Field(min_length=3, max_length=MAX_EMAIL_CHARS)
    display: str = Field(min_length=1, max_length=MAX_DISPLAY_CHARS)
    operator: bool = False
    approver: bool = Field(
        default=False, description="Asks for the role. Another Admin confirms it."
    )
    admin: bool = Field(default=False, description="Asks for the role. Another Admin confirms it.")


class OperatorIn(WireIn):
    operator: bool


class N8nAccessIn(WireIn):
    n8n_access: bool


class PeopleRefusalOut(WireModel):
    refusal: PeopleRefusal
    message: str


class AboutPersonOut(WireModel):
    id: UserId
    display: str
    email: str


class ConfirmationOut(WireModel):
    confirmation_id: str
    kind: ConfirmationKind
    summary: str
    about: AboutPersonOut | None = Field(description="The person a role change is about.")
    role: Role | None = Field(description="The role a role change gives or ends. Null otherwise.")
    on: bool | None = Field(
        description="For a role change, true when it gives the role and false when it ends it. "
        "Null otherwise."
    )
    ends_at: datetime | None = Field(
        description="When a request for Ask by risk or Off ends unconfirmed. Null otherwise."
    )
    digest: str = Field(description="Quote it in the decision, so it applies to this entry only.")
    asked_by: UserId
    asked_by_name: str
    asked_at: datetime
    you_can_decide: bool
    why_not: DecideRefusal | None


class ConfirmationsOut(WireModel):
    confirmations: list[ConfirmationOut]


class ConfirmationDecisionIn(WireIn):
    verdict: Literal["confirm", "not_now"]
    digest: str


class ConfirmationDecidedOut(WireModel):
    confirmation_id: str
    kind: ConfirmationKind
    decision: ConfirmationDecision
    decided_by: UserId
    decided_at: datetime


class DecideRefusalOut(WireModel):
    refusal: DecideRefusal
    message: str
    rule: PeopleRefusal | None = Field(
        default=None, description="For breaks_a_rule, the rule about people and roles it breaks."
    )


class SettingsChangeOut(WireModel):
    at: datetime
    area: SettingsArea
    by: UserId = Field(description="Whose change it is: the person who made it, or who asked.")
    by_name: str | None = Field(
        description='Their name, or "Alice, acting as Carol" while someone acted as them.'
    )
    confirmed_by: UserId | None = Field(description="The Admin who decided it, if any.")
    confirmed_by_name: str | None = Field(
        description='Their name, or "Alice, acting as Carol" while someone acted as them.'
    )
    confirmation_id: str | None
    summary: str
    by_real: UserId | None = Field(
        default=None,
        description="The person really signed in while they acted as `by` on a test environment "
        "(ADR 0069, section 5). Null when nobody acted.",
    )
    confirmed_by_real: UserId | None = Field(
        default=None,
        description="The person really signed in while they acted as `confirmed_by`. Null when "
        "nobody acted.",
    )


class SettingsHistoryOut(WireModel):
    changes: list[SettingsChangeOut]


class MyN8nOut(WireModel):
    access: bool = Field(description="Whether an Admin gave you n8n access.")
    account: N8nAccountState
    set_password_url: str | None = Field(
        description="Your one link to set your n8n password, until you have used it, at the "
        "editor's own address. Shown only to you, and never sent anywhere else."
    )
    can_open: bool = Field(description="Whether you can open n8n's editor now.")
    why_not: str | None = Field(description="Why not, in words to show. Null when you can.")
    editor_url: str | None = Field(
        description="n8n's editor, while you can open it: n8n's where one is linked."
    )
    login: str | None = Field(
        description="The email you sign in to that n8n with. Null without n8n access, before "
        "your account is made, or when n8n can't say."
    )


def current_n8n_editing(request: Request) -> SandboxStaff:
    editing: SandboxStaff = request.app.state.n8n_editing
    return editing


def current_sandbox_staff(request: Request) -> SandboxStaff | None:
    """None until the platform's services are wired, when nobody edits in n8n here."""
    staff: SandboxStaff | None = getattr(request.app.state, "n8n_editing", None)
    return staff


def current_people(request: Request) -> People:
    people: People = request.app.state.people
    return people


CurrentPeople = Annotated[People, Depends(current_people)]
CurrentStaff = Annotated[SandboxStaff | None, Depends(current_sandbox_staff)]

NO_SUCH_PERSON = error_response("No such person on the list")
RULE_REFUSED = {
    "model": PeopleRefusalOut,
    "description": "A rule about people and roles refused it",
}
DECIDE_REFUSED = {"model": DecideRefusalOut, "description": "This person cannot decide this"}


def person_out(row: PersonRow, account: N8nAccountState) -> PersonOut:
    p = row.person
    return PersonOut(
        id=p.id,
        display=p.display,
        email=p.email,
        operator=p.is_operator,
        approver=p.is_approver,
        admin=p.is_admin,
        pending_roles=[
            PendingRoleOut(
                role=role,
                on=c.gives,
                confirmation_id=c.id,
                asked_by=c.asked_by,
                asked_at=c.asked_at,
            )
            for c in row.waiting
            if (role := c.role) is not None
        ],
        signed_in=p.bound_at is not None,
        n8n_access=p.n8n_access,
        n8n_account=account,
        added_by=p.added_by,
        added_at=p.added_at,
    )


def confirmation_out(row: ConfirmationRow) -> ConfirmationOut:
    c = row.confirmation
    return ConfirmationOut(
        confirmation_id=c.id,
        kind=c.kind,
        summary=confirmation_summary(c, row.about),
        about=(
            AboutPersonOut(id=row.about.id, display=row.about.display, email=row.about.email)
            if row.about is not None
            else None
        ),
        role=c.role,
        on=None if c.role is None else c.gives,
        ends_at=c.ends_at,
        digest=c.digest,
        asked_by=c.asked_by,
        asked_by_name=row.asked_by_name,
        asked_at=c.asked_at,
        you_can_decide=row.why_not is None,
        why_not=row.why_not,
    )


def history_out(lines: list[HistoryLine]) -> SettingsHistoryOut:
    return SettingsHistoryOut(
        changes=[
            SettingsChangeOut(
                at=line.change.at,
                area=line.change.area,
                by=line.change.changed_by,
                by_name=line.changed_by_name,
                confirmed_by=line.change.confirmed_by,
                confirmed_by_name=line.confirmed_by_name,
                confirmation_id=line.change.confirmation_id,
                summary=line.change.summary,
                by_real=line.change.changed_by_real,
                confirmed_by_real=line.change.confirmed_by_real,
            )
            for line in lines
        ]
    )


def _refusal(outcome: Refused | NotFound) -> JSONResponse:
    match outcome:
        case NotFound():
            raise HTTPException(status_code=404, detail="No such person on the list")
        case Refused(reason=PeopleRefusal.NOT_AN_ADMIN):
            raise HTTPException(status_code=403, detail=outcome.message)
        case Refused():
            body = PeopleRefusalOut(refusal=outcome.reason, message=outcome.message)
            return JSONResponse(status_code=409, content=body.model_dump(mode="json"))


async def _accounts(
    staff: SandboxStaff | None, viewer: UserId | None = None
) -> dict[UserId, AccountState]:
    return {} if staff is None else await staff.accounts(viewer)


async def _answer(
    outcome: PersonRow | Refused | NotFound, staff: SandboxStaff | None
) -> PersonOut | JSONResponse:
    if not isinstance(outcome, PersonRow):
        return _refusal(outcome)
    return person_out(outcome, (await _accounts(staff)).get(outcome.person.id, "none"))


@router.get(
    "/api/v1/me/n8n",
    tags=["people"],
    response_model=MyN8nOut,
    description="Your own account in the n8n where people edit, and the link to set its password "
    "while you have not used it. Where a practice n8n is linked, that is n8n, and "
    "asking makes your account there when you have none (ADR 0058, decision 3). Where none is, "
    "editing in n8n is not available, and why_not says so (decision 6). While an Admin acts as "
    "someone, it is still the Admin's own account, since n8n's editor has its own sign-in (ADR "
    "0069, section 5).",
    responses=SIGNED_IN,
)
async def my_n8n(
    principal: CurrentPrincipal, editing: Annotated[SandboxStaff, Depends(current_n8n_editing)]
) -> JSONResponse:
    # n8n's editor has its own sign-in, which stays the real person's under Act as (ADR 0069).
    me = (principal.real or principal).user_id
    mine = await editing.mine(me)
    body = MyN8nOut(
        access=mine.access,
        account=mine.account,
        set_password_url=mine.set_password_url,
        can_open=mine.can_open,
        why_not=mine.why_not,
        editor_url=mine.editor_url,
        login=await editing.login_of(me),
    )
    return JSONResponse(body.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@router.get("/api/v1/people", tags=["people"], responses=SIGNED_IN)
async def list_people(
    principal: CurrentPrincipal, people: CurrentPeople, staff: CurrentStaff
) -> PeopleOut:
    rows = await people.list_people()
    # The viewer's row waits as long as their own n8n line, which is the real person's.
    accounts = await _accounts(staff, (principal.real or principal).user_id)
    return PeopleOut(people=[person_out(row, accounts.get(row.person.id, "none")) for row in rows])


@router.post(
    "/api/v1/people",
    status_code=201,
    tags=["people"],
    response_model=PersonOut,
    description="An Admin adds a person and picks their roles. The Operator role starts at once. "
    "The Approver and Admin roles each wait until a second Admin confirms them.",
    responses={**SETTINGS_EDITORS_ONLY, 409: RULE_REFUSED},
)
async def add_person(
    body: AddPersonIn, principal: SettingsEditor, people: CurrentPeople, staff: CurrentStaff
) -> PersonOut | JSONResponse:
    added = await people.add(
        principal, body.email, body.display, body.operator, body.approver, body.admin
    )
    return await _answer(added, staff)


@router.put(
    "/api/v1/people/{person_id}/operator",
    tags=["people"],
    response_model=PersonOut,
    description="Gives or ends someone else's Operator role at once. A change to your own waits "
    "until a second Admin confirms it, and pending_roles shows it (ADR 0069, section 3).",
    responses={**SETTINGS_EDITORS_ONLY, 404: NO_SUCH_PERSON, 409: RULE_REFUSED},
)
async def set_operator(
    person_id: UserId,
    body: OperatorIn,
    principal: SettingsEditor,
    people: CurrentPeople,
    staff: CurrentStaff,
) -> PersonOut | JSONResponse:
    return await _answer(await people.set_operator(principal, person_id, body.operator), staff)


@router.put(
    "/api/v1/people/{person_id}/n8n-access",
    tags=["people"],
    response_model=PersonOut,
    description="Gives or ends n8n access, which lets an Operator edit in n8n where "
    "one is linked (ADR 0058). The platform makes their account there when they ask for it, and "
    "ends it within a minute of their access ending. It never makes one in its own n8n.",
    responses={**SETTINGS_EDITORS_ONLY, 404: NO_SUCH_PERSON, 409: RULE_REFUSED},
)
async def set_n8n_access(
    person_id: UserId,
    body: N8nAccessIn,
    principal: SettingsEditor,
    people: CurrentPeople,
    staff: CurrentStaff,
) -> PersonOut | JSONResponse:
    return await _answer(await people.set_n8n_access(principal, person_id, body.n8n_access), staff)


@router.post(
    "/api/v1/people/{person_id}/approver",
    status_code=202,
    tags=["people"],
    response_model=PersonOut,
    description="Asks to make this person an Approver. A second Admin confirms it.",
    responses={**SETTINGS_EDITORS_ONLY, 404: NO_SUCH_PERSON, 409: RULE_REFUSED},
)
async def ask_approver(
    person_id: UserId, principal: SettingsEditor, people: CurrentPeople, staff: CurrentStaff
) -> PersonOut | JSONResponse:
    return await _answer(await people.ask_approver(principal, person_id), staff)


@router.delete(
    "/api/v1/people/{person_id}/approver",
    tags=["people"],
    response_model=PersonOut,
    description="Ends someone else's Approver role at once. Ending your own waits until a "
    "second Admin confirms it. At least two Approvers stay.",
    responses={**SETTINGS_EDITORS_ONLY, 404: NO_SUCH_PERSON, 409: RULE_REFUSED},
)
async def remove_approver(
    person_id: UserId, principal: SettingsEditor, people: CurrentPeople, staff: CurrentStaff
) -> PersonOut | JSONResponse:
    return await _answer(await people.remove_approver(principal, person_id), staff)


@router.post(
    "/api/v1/people/{person_id}/admin",
    status_code=202,
    tags=["people"],
    response_model=PersonOut,
    description="Asks to make this person an Admin. A second Admin confirms it (ADR 0069).",
    responses={**SETTINGS_EDITORS_ONLY, 404: NO_SUCH_PERSON, 409: RULE_REFUSED},
)
async def ask_admin(
    person_id: UserId, principal: SettingsEditor, people: CurrentPeople, staff: CurrentStaff
) -> PersonOut | JSONResponse:
    return await _answer(await people.ask_admin(principal, person_id), staff)


@router.delete(
    "/api/v1/people/{person_id}/admin",
    tags=["people"],
    response_model=PersonOut,
    description="Ends someone else's Admin role at once, and closes what they asked for that "
    "still waits. Ending your own waits until a second Admin confirms it. At least two Admins "
    "stay.",
    responses={**SETTINGS_EDITORS_ONLY, 404: NO_SUCH_PERSON, 409: RULE_REFUSED},
)
async def remove_admin(
    person_id: UserId, principal: SettingsEditor, people: CurrentPeople, staff: CurrentStaff
) -> PersonOut | JSONResponse:
    return await _answer(await people.remove_admin(principal, person_id), staff)


@router.delete(
    "/api/v1/people/{person_id}",
    status_code=204,
    tags=["people"],
    response_class=Response,
    responses={**SETTINGS_EDITORS_ONLY, 404: NO_SUCH_PERSON, 409: RULE_REFUSED},
)
async def remove_person(
    person_id: UserId, principal: SettingsEditor, people: CurrentPeople
) -> Response:
    outcome = await people.remove(principal, person_id)
    if isinstance(outcome, Person):
        return Response(status_code=204)
    return _refusal(outcome)


@router.get(
    "/api/v1/confirmations",
    tags=["people"],
    description="The setup changes waiting for a second Admin, and whether you may decide each. "
    "A request for Ask by risk or Off that ended after 24 hours is left out.",
    responses=SIGNED_IN,
)
async def list_confirmations(
    principal: CurrentPrincipal, people: CurrentPeople
) -> ConfirmationsOut:
    return ConfirmationsOut(
        confirmations=[confirmation_out(row) for row in await people.confirmations(principal)]
    )


def _decide_refused(refused: DecideRefused) -> JSONResponse:
    conflict = refused.reason in (
        DecideRefusal.ALREADY_DECIDED,
        DecideRefusal.DIGEST_CHANGED,
        DecideRefusal.ENDED,
        DecideRefusal.BREAKS_A_RULE,
    )
    body = DecideRefusalOut(refusal=refused.reason, message=refused.message, rule=refused.rule)
    return JSONResponse(status_code=409 if conflict else 403, content=body.model_dump(mode="json"))


@router.post(
    "/api/v1/confirmations/{confirmation_id}/decisions",
    status_code=201,
    tags=["people"],
    response_model=ConfirmationDecidedOut,
    description="A second Admin confirms a setup change, or says not now: a role change, a new "
    "AI model address, or turning approval off (ADR 0069). The Admin who asked may not.",
    responses={
        **SIGNED_IN,
        403: {
            "model": DecideRefusalOut | ErrorBody,
            "description": "This person cannot decide this, or is not on the People list",
        },
        404: error_response("No such confirmation"),
        409: DECIDE_REFUSED,
        503: error_response(
            "AI model settings are off: the platform has no SETTINGS_ENCRYPTION_KEY"
        ),
    },
)
async def decide_confirmation(
    confirmation_id: str,
    body: ConfirmationDecisionIn,
    principal: CurrentPrincipal,
    people: CurrentPeople,
    model_settings: CurrentModelSettings,
    control: CurrentApprovalControl,
) -> ConfirmationDecidedOut | JSONResponse:
    decision = (
        ConfirmationDecision.CONFIRMED
        if body.verdict == "confirm"
        else ConfirmationDecision.NOT_NOW
    )
    outcome = await people.decide(principal, confirmation_id, decision, body.digest)
    match outcome:
        case Decided(confirmation):
            return decided_out(confirmation)
        case DecideRefused():
            return _decide_refused(outcome)
        case NotFound():
            raise HTTPException(status_code=404, detail="No such confirmation")
        case ModelAddress(confirmation):
            return await _decide_address(
                confirmation, principal, decision, body.digest, people, model_settings
            )
        case ChoiceAsked(confirmation):
            return await _decide_choice(confirmation, principal, decision, body.digest, control)


async def _decide_choice(
    confirmation: Confirmation,
    principal: Principal,
    decision: ConfirmationDecision,
    digest: str,
    control: ApprovalControl,
) -> ConfirmationDecidedOut | JSONResponse:
    result = await control.decide(
        principal, confirmation.id, decision is ConfirmationDecision.CONFIRMED, digest
    )
    match result:
        case DecideRefused():
            return _decide_refused(result)
        case NothingWaiting():
            raise HTTPException(status_code=404, detail="No such confirmation")
        case decided:
            return decided_out(decided)


async def _decide_address(
    confirmation: Confirmation,
    principal: Principal,
    decision: ConfirmationDecision,
    digest: str,
    people: People,
    model_settings: CurrentModelSettings,
) -> ConfirmationDecidedOut | JSONResponse:
    result = await model_settings.decide(
        principal, decision is ConfirmationDecision.CONFIRMED, digest, confirmation.id
    )
    match result:
        case AddressDecided():
            decided = await people.confirmation(confirmation.id)
            assert decided is not None
            return decided_out(decided)
        case NotAnAdmin():
            return _decide_refused(DecideRefused(DecideRefusal.NOT_AN_ADMIN))
        case AskerGone():
            return _decide_refused(DecideRefused(DecideRefusal.ASKER_GONE))
        case OwnAddress():
            return _decide_refused(DecideRefused(DecideRefusal.YOU_ASKED))
        case PendingChanged():
            return _decide_refused(DecideRefused(DecideRefusal.DIGEST_CHANGED))
        case NothingPending():
            return _decide_refused(DecideRefused(DecideRefusal.ALREADY_DECIDED))
        case SettingsOff(message):
            raise HTTPException(status_code=503, detail=message)


def decided_out(confirmation: Confirmation) -> ConfirmationDecidedOut:
    assert confirmation.decided_by is not None
    assert confirmation.decision is not None
    assert confirmation.decided_at is not None
    return ConfirmationDecidedOut(
        confirmation_id=confirmation.id,
        kind=confirmation.kind,
        decision=confirmation.decision,
        decided_by=confirmation.decided_by,
        decided_at=confirmation.decided_at,
    )


@router.get(
    "/api/v1/settings/history",
    tags=["settings"],
    description="Every change to people, roles, systems, the AI model and the approval control: "
    "who asked, and who confirmed. The area `downloads` names who took the file of who approved "
    f"what. It gives the newest {HISTORY_SHOWN} lines of each area.",
    responses=SIGNED_IN,
)
async def settings_history(
    principal: CurrentPrincipal, people: CurrentPeople
) -> SettingsHistoryOut:
    return history_out(await people.history(HISTORY_SHOWN))
