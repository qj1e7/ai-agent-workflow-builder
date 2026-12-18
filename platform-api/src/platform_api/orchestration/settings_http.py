from datetime import datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field, model_validator

from platform_api.auth import (
    SETTINGS_EDITORS_ONLY,
    SIGNED_IN,
    ApprovalChange,
    CurrentPrincipal,
    SettingsEditor,
)
from platform_api.orchestration import nobody_answers
from platform_api.orchestration.agents import ConnectResult, ModelProblem, ModelStyle
from platform_api.orchestration.approval_control import (
    AlreadyAsked,
    ApprovalChoice,
    ApprovalControl,
    ControlNow,
    Lower,
    NotConfirmed,
    OnlyAnAdmin,
    choice_of,
)
from platform_api.orchestration.confirmations import APPROVAL_LASTS, DecideRefusal
from platform_api.orchestration.connections import (
    ConnectionCheck,
    ConnectionId,
    Connections,
    ConnectionState,
)
from platform_api.orchestration.http import current_connections
from platform_api.orchestration.model_settings import (
    KNOWN_PROVIDERS,
    AddressDecided,
    AskerGone,
    KeyNeeded,
    KnownProviderId,
    ModelSettings,
    NoLongerAnAdmin,
    NotAnAdmin,
    NothingPending,
    OwnAddress,
    PendingChanged,
    RuntimeDown,
    Saved,
    SettingsOff,
    SettingsState,
    StoredModel,
)
from platform_api.orchestration.nobody_answers import NobodyAnswers, NobodyAnswersNow
from platform_api.orchestration.reminders import RemindAfter
from platform_api.orchestration.teams_setup import Connected, TeamsSetup
from platform_api.settings import Settings
from platform_api.shared import Principal, UserId, may_change_settings
from platform_api.wire import WireIn, WireModel, error_response

router = APIRouter()

KEY_DESCRIPTION = (
    "Sent once and stored sealed. It is never sent back, only its last two characters."
)


class KnownProviderOut(WireModel):
    id: KnownProviderId
    name: str
    base_url: str


class ModelOut(WireModel):
    provider: str = Field(description="The known provider's name, or the address's host.")
    style: ModelStyle
    base_url: str
    model: str
    key_hint: str = Field(description="The key's last two characters.")
    test_seconds: float
    by: UserId
    by_name: str
    at: datetime


class PendingModelOut(ModelOut):
    digest: str = Field(description="Quote it in the decision, so it applies to this entry only.")
    you_can_decide: bool
    why_not: str | None


class ModelChangeOut(WireModel):
    at: datetime
    by: UserId = Field(description="Whose change it is: the person who made it, or who asked.")
    confirmed_by: UserId | None = Field(
        default=None, description="The Admin who decided it, when a second Admin was needed."
    )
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


class ModelSettingsView(WireModel):
    available: bool
    unavailable_message: str | None
    you_can_change: bool
    active: ModelOut | None
    pending: PendingModelOut | None
    providers: list[KnownProviderOut]
    changes: list[ModelChangeOut]


class ConnectionOut(WireModel):
    id: ConnectionId
    name: str
    practice: bool = Field(description="True while it is the practice copy, not the real system.")
    state: ConnectionState
    checked_at: datetime | None = Field(
        description="When the result shown was found. Null while nothing has been tried with "
        "the address and key in use now, and for the AI model, which is read, not checked."
    )
    last_ok_at: datetime | None = Field(description="The last time a check found it working.")
    problem: str | None = Field(description="Plain words, never the system's own error text.")
    key_ends_in: str | None = Field(description="The key's last two characters, when it has one.")
    expires_at: datetime | None = Field(
        description="When the system says the key runs out. Null when it does not say."
    )
    fix: str | None


class TellSetupOut(WireModel):
    flow_set: bool = Field(
        description="Whether the address that posts a Tell to Teams and emails it is set. The "
        "address is a secret and is "
        "never shown."
    )
    channel: str = Field(description="The Teams channel every Tell posts in.")
    email_to: list[str] = Field(
        description="The team's fixed list that every Tell emails. It is a plain setting, not a "
        "secret, and anyone signed in sees it here."
    )


class ConnectionsView(WireModel):
    connections: list[ConnectionOut]
    you_can_check: bool = Field(description="True for an Admin.")
    tell: TellSetupOut = Field(
        description="Where every Tell goes, as Settings, Teams posts holds it now (ADR 0063)."
    )


class ConnectIn(WireIn):
    provider_id: KnownProviderId | None = None
    base_url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(
        default=None, max_length=4096, repr=False, description=KEY_DESCRIPTION
    )
    use_saved_key: bool = False

    @model_validator(mode="after")
    def _one_address_and_a_key(self) -> Self:
        if (self.provider_id is None) == (self.base_url is None):
            raise ValueError("Give provider_id or base_url, not both.")
        if not self.use_saved_key and not self.api_key:
            raise ValueError("Paste the key, or set use_saved_key.")
        return self


class SaveIn(WireIn):
    style: ModelStyle
    base_url: str = Field(max_length=2048)
    model: str = Field(min_length=1, max_length=200)
    api_key: str | None = Field(
        default=None, max_length=4096, repr=False, description=KEY_DESCRIPTION
    )
    use_saved_key: bool = False

    @model_validator(mode="after")
    def _a_key(self) -> Self:
        if not self.use_saved_key and not self.api_key:
            raise ValueError("Paste the key, or set use_saved_key.")
        return self


class SavedOut(WireModel):
    status: Literal["saved"] = "saved"
    seconds: float
    text: str


class AwaitingConfirmationOut(WireModel):
    status: Literal["awaiting_confirmation"] = "awaiting_confirmation"
    seconds: float
    text: str


type SaveOut = Annotated[
    SavedOut | AwaitingConfirmationOut | ModelProblem, Field(discriminator="status")
]


class AddressDecisionIn(WireIn):
    verdict: Literal["confirm", "decline"]
    digest: str = Field(description="The digest of the waiting entry the Admin looked at.")


def current_model_settings(request: Request) -> ModelSettings:
    settings: ModelSettings = request.app.state.model_settings
    return settings


CurrentConnections = Annotated[Connections, Depends(current_connections)]
CurrentModelSettings = Annotated[ModelSettings, Depends(current_model_settings)]

SETTINGS_OFF = error_response(
    "AI model settings are off: the platform has no SETTINGS_ENCRYPTION_KEY"
)
RUNTIME_DOWN = error_response("The agent runtime did not answer, so nothing was checked")
WRONG_SAVED_KEY = error_response("The saved key belongs to another address, or no longer opens")
SAVE_REFUSED = error_response(
    "The saved key belongs to another address or no longer opens, or the person saving is no "
    "longer an Admin"
)


def _model_out(model: StoredModel) -> ModelOut:
    return ModelOut(
        provider=model.provider,
        style=model.style,
        base_url=model.base_url,
        model=model.model,
        key_hint=model.key_hint,
        test_seconds=model.test_seconds,
        by=model.by,
        by_name=model.by_name,
        at=model.at,
    )


def view_of(state: SettingsState, principal: Principal) -> ModelSettingsView:
    pending = None
    if state.pending is not None:
        own = state.pending.by == principal.user_id
        why_not = None
        if own:
            why_not = OwnAddress().message
        elif not may_change_settings(principal.roles):
            why_not = "Only an Admin can confirm an address."
        pending = PendingModelOut(
            **_model_out(state.pending).model_dump(),
            digest=state.pending.digest,
            you_can_decide=why_not is None,
            why_not=why_not,
        )
    return ModelSettingsView(
        available=state.available,
        unavailable_message=None if state.available else SettingsOff().message,
        you_can_change=state.available and may_change_settings(principal.roles),
        active=_model_out(state.active) if state.active is not None else None,
        pending=pending,
        providers=[
            KnownProviderOut(id=p.id, name=p.name, base_url=p.base_url) for p in KNOWN_PROVIDERS
        ],
        changes=[
            ModelChangeOut(
                at=c.at,
                by=c.by,
                confirmed_by=c.confirmed_by,
                summary=c.summary,
                by_real=c.by_real,
                confirmed_by_real=c.confirmed_by_real,
            )
            for c in state.changes
        ],
    )


@router.get("/api/v1/settings/model", tags=["settings"], responses=SIGNED_IN)
async def get_model_settings(
    principal: CurrentPrincipal, settings: CurrentModelSettings
) -> ModelSettingsView:
    return view_of(await settings.view(), principal)


@router.post(
    "/api/v1/settings/model/connect",
    tags=["settings"],
    responses={**SETTINGS_EDITORS_ONLY, 409: WRONG_SAVED_KEY, 502: RUNTIME_DOWN, 503: SETTINGS_OFF},
)
async def connect_model(
    body: ConnectIn, principal: SettingsEditor, settings: CurrentModelSettings
) -> ConnectResult:
    result = await settings.connect(
        principal, body.provider_id, body.base_url, body.api_key, body.use_saved_key
    )
    match result:
        case SettingsOff(message):
            raise HTTPException(status_code=503, detail=message)
        case KeyNeeded(message):
            raise HTTPException(status_code=409, detail=message)
        case RuntimeDown(message):
            raise HTTPException(status_code=502, detail=message)
        case _:
            return result


@router.put(
    "/api/v1/settings/model",
    tags=["settings"],
    responses={**SETTINGS_EDITORS_ONLY, 409: SAVE_REFUSED, 502: RUNTIME_DOWN, 503: SETTINGS_OFF},
)
async def save_model(
    body: SaveIn, principal: SettingsEditor, settings: CurrentModelSettings
) -> SaveOut:
    result = await settings.save(
        principal, body.style, body.base_url, body.model, body.api_key, body.use_saved_key
    )
    match result:
        case Saved(test, awaiting_confirmation=True):
            return AwaitingConfirmationOut(seconds=test.seconds, text=test.text)
        case Saved(test):
            return SavedOut(seconds=test.seconds, text=test.text)
        case SettingsOff(message):
            raise HTTPException(status_code=503, detail=message)
        case KeyNeeded(message) | NoLongerAnAdmin(message):
            raise HTTPException(status_code=409, detail=message)
        case RuntimeDown(message):
            raise HTTPException(status_code=502, detail=message)
        case ModelProblem():
            return result


@router.delete(
    "/api/v1/settings/model",
    status_code=204,
    tags=["settings"],
    responses={**SETTINGS_EDITORS_ONLY, 503: SETTINGS_OFF},
)
async def turn_model_off(principal: SettingsEditor, settings: CurrentModelSettings) -> Response:
    match await settings.turn_off(principal):
        case SettingsOff(message):
            raise HTTPException(status_code=503, detail=message)
        case NoLongerAnAdmin(message):
            # The role ended after the request was read: the 403 every Settings editor declares.
            raise HTTPException(status_code=403, detail=message)
        case None:
            return Response(status_code=204)


@router.post(
    "/api/v1/settings/model/address-decision",
    tags=["settings"],
    description="A second Admin confirms or declines a new AI model address (ADR 0069, section "
    "3). The Admin who entered it may not, and the asker must still be an Admin: either answers "
    "403 with the reason in `detail`.",
    responses={
        **SETTINGS_EDITORS_ONLY,
        404: error_response("No address is waiting for confirmation"),
        409: error_response("The waiting address changed after it was seen"),
        503: SETTINGS_OFF,
    },
)
async def decide_address(
    body: AddressDecisionIn, principal: SettingsEditor, settings: CurrentModelSettings
) -> ModelSettingsView:
    result = await settings.decide(principal, body.verdict == "confirm", body.digest)
    match result:
        case AddressDecided():
            return view_of(await settings.view(), principal)
        case OwnAddress(message) | NotAnAdmin(message) | AskerGone(message):
            raise HTTPException(status_code=403, detail=message)
        case PendingChanged(message):
            raise HTTPException(status_code=409, detail=message)
        case NothingPending():
            raise HTTPException(status_code=404, detail="No address is waiting for confirmation")
        case SettingsOff(message):
            raise HTTPException(status_code=503, detail=message)


def connection_out(check: ConnectionCheck) -> ConnectionOut:
    return ConnectionOut(
        id=check.id,
        name=check.name,
        practice=check.practice,
        state=check.state,
        checked_at=check.checked_at,
        last_ok_at=check.last_ok_at,
        problem=check.problem,
        key_ends_in=check.key_ends_in,
        expires_at=check.expires_at,
        fix=check.fix,
    )


async def tell_out(settings: Settings, setup: TeamsSetup | None) -> TellSetupOut:
    """Read when asked, since an Admin sets it on Settings, Teams posts (ADR 0063)."""
    if setup is None:
        return TellSetupOut(
            flow_set=settings.teams_tell_webhook_url is not None,
            channel=settings.teams_channel,
            email_to=list(settings.tell_email_to),
        )
    tell = (await setup.now()).tell
    return TellSetupOut(
        flow_set=isinstance(tell, Connected),
        channel=tell.channel or settings.teams_channel,
        email_to=list(tell.email_to),
    )


def current_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("/api/v1/settings/connections", tags=["settings"], responses=SIGNED_IN)
async def get_connections(
    request: Request,
    principal: CurrentPrincipal,
    connections: CurrentConnections,
    settings: Annotated[Settings, Depends(current_settings)],
) -> ConnectionsView:
    setup: TeamsSetup | None = getattr(request.app.state, "teams_setup", None)
    return ConnectionsView(
        connections=[connection_out(c) for c in await connections.view()],
        you_can_check=may_change_settings(principal.roles),
        tell=await tell_out(settings, setup),
    )


@router.post(
    "/api/v1/settings/connections/{connection}/check",
    tags=["settings"],
    description=(
        "Checks one connection now and keeps the result. A check only reads: it never writes "
        "to Jira, GitHub or Teams."
    ),
    responses={**SETTINGS_EDITORS_ONLY, 404: error_response("No such connection")},
)
async def check_connection(
    connection: str, principal: SettingsEditor, connections: CurrentConnections
) -> ConnectionOut:
    checked = await connections.check_now(connection)
    if checked is None:
        raise HTTPException(status_code=404, detail="No such connection")
    return connection_out(checked)


class ApprovalAskOut(WireModel):
    to: Lower = Field(description="The choice it asks for.")
    confirmation_id: str
    digest: str = Field(description="Quote it in the decision, so it applies to this request only.")
    asked_by: UserId
    asked_by_name: str
    asked_at: datetime
    ends_at: datetime = Field(
        description="When the request ends, if no second Admin has confirmed it by then: 24 "
        "hours after it was asked."
    )
    you_can_decide: bool
    why_not: DecideRefusal | None = Field(
        description="Why you may not decide it, such as you_asked. Null when you may."
    )


class ApprovalControlView(WireModel):
    choice: ApprovalChoice = Field(
        description="always_ask: every Deploy to live waits for an Approver. ask_by_risk: one that "
        "only reads and reports doesn't. off: none does (ADR 0070, section 1)."
    )
    last_change: ApprovalChange | None = Field(
        description="Who last changed it, and when. Under ask_by_risk and off, also the Admin who "
        "confirmed it. Null while it is as the platform was set up."
    )
    you_can_change: bool = Field(description="True for an Admin.")
    waiting: ApprovalAskOut | None = Field(
        default=None,
        description="A request for ask_by_risk or off, while it waits for a second Admin. The "
        "choice stays as it is until one confirms it.",
    )


class AskedApproverOut(WireModel):
    id: UserId
    display: str
    backup: bool = Field(
        description="A backup: the reminder asks them by name when nobody else has answered. They "
        "may decide from the first minute, as any Approver may."
    )


class NobodyAnswersView(WireModel):
    """What happens when nobody answers a request (ADR 0076, section 7)."""

    remind_after: RemindAfter = Field(
        description="How long a request waits with no answer before its first reminder, in working "
        "hours. A change counts from the next request."
    )
    approvers: list[AskedApproverOut] = Field(description="Everyone who is an Approver now.")
    you_can_change: bool = Field(description="True for an Admin.")


class RemindAfterIn(WireIn):
    remind_after: RemindAfter


class BackupIn(WireIn):
    backup: bool


class ApprovalChoiceIn(WireIn):
    choice: ApprovalChoice
    confirmed: bool = Field(
        default=False,
        description="Asking for ask_by_risk or off needs true, sent once the person confirmed. "
        "always_ask needs nothing.",
    )


def current_approval_control(request: Request) -> ApprovalControl:
    control: ApprovalControl = request.app.state.approval_control
    return control


CurrentApprovalControl = Annotated[ApprovalControl, Depends(current_approval_control)]


def current_nobody_answers(request: Request) -> NobodyAnswers:
    settings: NobodyAnswers = request.app.state.nobody_answers
    return settings


CurrentNobodyAnswers = Annotated[NobodyAnswers, Depends(current_nobody_answers)]


def approval_view(now: ControlNow, principal: Principal) -> ApprovalControlView:
    last = now.state.last
    waiting = now.waiting
    return ApprovalControlView(
        choice=choice_of(now.state),
        last_change=None
        if last is None
        else ApprovalChange(
            by=last.by,
            by_name=last.by_name,
            at=last.at,
            confirmed_by=last.confirmed_by,
            confirmed_by_name=last.confirmed_by_name,
        ),
        you_can_change=may_change_settings(principal.roles),
        waiting=None
        if waiting is None
        else ApprovalAskOut(
            to=waiting.to,
            confirmation_id=waiting.confirmation.id,
            digest=waiting.confirmation.digest,
            asked_by=waiting.confirmation.asked_by,
            asked_by_name=waiting.asked_by_name,
            asked_at=waiting.confirmation.asked_at,
            ends_at=waiting.confirmation.asked_at + APPROVAL_LASTS,
            you_can_decide=waiting.why_not is None,
            why_not=waiting.why_not,
        ),
    )


@router.get(
    "/api/v1/settings/approval",
    tags=["settings"],
    description="The approval control (ADR 0070): how many Approvers Deploy to live waits for, and "
    "a request for a lower choice while one waits for a second Admin.",
    responses=SIGNED_IN,
)
async def get_approval(
    principal: CurrentPrincipal, control: CurrentApprovalControl
) -> ApprovalControlView:
    return approval_view(await control.view(principal), principal)


@router.put(
    "/api/v1/settings/approval",
    tags=["settings"],
    description="An Admin moves to always_ask, at once, or asks for ask_by_risk or off, which "
    "waits until a second Admin confirms it with POST "
    "/api/v1/confirmations/{confirmation_id}/decisions (ADR 0070, section 1). Asking needs "
    "`confirmed`. Moving to always_ask also ends a request that waits. Each change is in the "
    "settings history, and a repeat changes nothing.",
    responses={
        **SETTINGS_EDITORS_ONLY,
        409: error_response(
            "Asking for a lower choice without the confirm, or another request already waits"
        ),
    },
)
async def set_approval(
    body: ApprovalChoiceIn, principal: SettingsEditor, control: CurrentApprovalControl
) -> ApprovalControlView:
    changed = (
        await control.always_ask(principal)
        if body.choice == "always_ask"
        else await control.ask_for(principal, body.choice, body.confirmed)
    )
    match changed:
        case OnlyAnAdmin(message):
            raise HTTPException(status_code=403, detail=message)
        case NotConfirmed() | AlreadyAsked():
            raise HTTPException(status_code=409, detail=changed.message)
        case now:
            return approval_view(now, principal)


def nobody_answers_view(now: NobodyAnswersNow, principal: Principal) -> NobodyAnswersView:
    return NobodyAnswersView(
        remind_after=now.remind_after,
        approvers=[
            AskedApproverOut(id=a.id, display=a.display, backup=a.id in now.backups)
            for a in now.approvers
        ],
        you_can_change=may_change_settings(principal.roles),
    )


@router.get(
    "/api/v1/settings/unanswered",
    tags=["settings"],
    description="When nobody answers a request: how long before its first reminder, and which "
    "Approvers are backups (ADR 0076).",
    responses=SIGNED_IN,
)
async def get_nobody_answers(
    principal: CurrentPrincipal, settings: CurrentNobodyAnswers
) -> NobodyAnswersView:
    return nobody_answers_view(await settings.view(), principal)


TOLD = (
    "It is in the settings history, the other Admins are told in Needs you, and a repeat changes "
    "nothing. It changes nothing about who may decide a request."
)


@router.put(
    "/api/v1/settings/unanswered/remind-after",
    tags=["settings"],
    description="An Admin sets how long a request waits before its first reminder. It counts from "
    f"the next request. {TOLD}",
    responses=SETTINGS_EDITORS_ONLY,
)
async def set_remind_after(
    body: RemindAfterIn, principal: SettingsEditor, settings: CurrentNobodyAnswers
) -> NobodyAnswersView:
    changed = await settings.set_remind_after(principal, body.remind_after)
    if isinstance(changed, nobody_answers.OnlyAnAdmin):
        raise HTTPException(status_code=403, detail=changed.message)
    return nobody_answers_view(changed, principal)


@router.put(
    "/api/v1/settings/unanswered/backups/{person_id}",
    tags=["settings"],
    description="An Admin marks an Approver as a backup, or takes the mark off. It counts from "
    f"the next message of any request. {TOLD}",
    responses={
        **SETTINGS_EDITORS_ONLY,
        404: error_response("No such person on the list"),
        409: error_response("They aren't an Approver"),
    },
)
async def set_backup(
    person_id: str, body: BackupIn, principal: SettingsEditor, settings: CurrentNobodyAnswers
) -> NobodyAnswersView:
    match await settings.set_backup(principal, person_id, body.backup):
        case nobody_answers.OnlyAnAdmin(message):
            raise HTTPException(status_code=403, detail=message)
        case nobody_answers.NotOnTheList():
            raise HTTPException(status_code=404, detail="No such person on the list")
        case nobody_answers.NotAnApprover(message):
            raise HTTPException(status_code=409, detail=message)
        case now:
            return nobody_answers_view(now, principal)
