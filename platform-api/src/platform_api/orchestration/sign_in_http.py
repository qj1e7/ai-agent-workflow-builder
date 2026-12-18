"""Signing in to a system over HTTP (ADR 0071, section 4). Only an Admin may call any of it, and
while signing in isn't offered each route answers as if it weren't there."""

from datetime import date, datetime
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field

from platform_api.auth import SETTINGS_EDITORS_ONLY, SettingsEditor
from platform_api.orchestration.asks_first import AsksFirst
from platform_api.orchestration.key_tests import NotPassed, TryLater
from platform_api.orchestration.keys_in_use import TokenEnd
from platform_api.orchestration.sign_in_attempts import (
    AppNow,
    CantUse,
    Connected,
    SignInAttempts,
    Started,
)
from platform_api.orchestration.sign_in_provider import Provider, SignInApp
from platform_api.orchestration.sign_ins import PROVIDERS
from platform_api.orchestration.system_catalogue import Refused
from platform_api.orchestration.system_keys import CantKeep, NotAnAdmin
from platform_api.orchestration.systems_http import (
    CurrentSystemKeys,
    MoveOut,
    SystemOut,
    move_out,
    offered_attempts,
    system_out,
)
from platform_api.wire import Responses, WireIn, WireModel, error_response

NOT_OFFERED: Final = "No such sign-in"
PATH: Final = "/api/v1/settings/sign-in/{provider}"
_ANSWERS: Final[Responses] = {
    **SETTINGS_EDITORS_ONLY,
    404: error_response("No such provider, or signing in isn't offered yet"),
    422: error_response("What was sent, or the provider, says it won't work"),
    503: error_response("It couldn't be done now, or the platform can't keep it"),
}

type State = Annotated[str, Field(min_length=1, max_length=200)]


def current_attempts(request: Request) -> SignInAttempts:
    if (attempts := offered_attempts(request)) is None:
        raise HTTPException(status_code=404, detail=NOT_OFFERED)
    return attempts


def current_provider(provider: str) -> Provider:
    if (found := PROVIDERS.get(provider)) is None:
        raise HTTPException(status_code=404, detail=NOT_OFFERED)
    return found


CurrentAttempts = Annotated[SignInAttempts, Depends(current_attempts)]
CurrentProvider = Annotated[Provider, Depends(current_provider)]

router = APIRouter(prefix=PATH, tags=["settings"], responses=_ANSWERS)


class SignInAppIn(WireIn):
    client_id: str = Field(max_length=500)
    client_secret: str = Field(max_length=4000, description="Sent once, and never sent back.")
    secret_ends: Literal["day", "unknown"] | None = Field(
        default=None,
        description="What the Admin said about the day the secret ends, where the form asks.",
    )
    secret_ends_on: date | None = Field(default=None, description="That day, when they gave one.")


class SignInAppOut(WireModel):
    set_by: str
    set_at: datetime


class StartIn(WireIn):
    address: str = Field(
        max_length=2000, description="The site or the directory to use, as the Admin typed it."
    )
    access: Literal["read", "read_and_change"] = Field(
        default="read",
        description="What the Admin picked for workflows to do. The provider is asked for no more.",
    )


class StartedOut(WireModel):
    address: str = Field(
        description="The provider's page to open in a new tab. Its state names this attempt."
    )


class FinishIn(WireIn):
    state: State
    code: str = Field(min_length=1, max_length=4000)


class AttemptIn(WireIn):
    state: State


class FinishedOut(WireModel):
    system: SystemOut | None = Field(description="The system, once the sign-in is in use.")
    moves: MoveOut | None = Field(
        description="Asked first, with nothing changed yet: the sign-in is for another address or "
        "account than the system has now, or it may do less."
    )


def app_out(now: AppNow) -> SignInAppOut:
    return SignInAppOut(set_by=now.set_by, set_at=now.set_at)


@router.put("/app", description="Keeps the app the team registered at the provider.")
async def put_app(
    body: SignInAppIn,
    principal: SettingsEditor,
    attempts: CurrentAttempts,
    provider: CurrentProvider,
) -> SignInAppOut:
    ends = None if body.secret_ends is None else TokenEnd(body.secret_ends, body.secret_ends_on)
    app = SignInApp(body.client_id, body.client_secret, ends)
    match await attempts.set_app(provider, app, principal):
        case AppNow() as now:
            return app_out(now)
        case refusal:
            raise _refused(refusal)


@router.post(
    "/start",
    description="Starts one sign-in, which ends after 10 minutes. It ends the one this person "
    "started before for the same system.",
)
async def start(
    body: StartIn,
    principal: SettingsEditor,
    attempts: CurrentAttempts,
    provider: CurrentProvider,
) -> StartedOut:
    match await attempts.start(
        provider, body.address, principal, may_change=body.access == "read_and_change"
    ):
        case Started(address):
            return StartedOut(address=address)
        case refusal:
            raise _refused(refusal)


@router.post(
    "/finish",
    description="Takes what the provider sent back. It works once, for the person who started "
    "it. Nothing is saved unless the connection test passes.",
)
async def finish(
    body: FinishIn,
    principal: SettingsEditor,
    attempts: CurrentAttempts,
    provider: CurrentProvider,
    keys: CurrentSystemKeys,
) -> FinishedOut:
    return await _finished(await attempts.finish(provider, body.state, body.code, principal), keys)


@router.post(
    "/move", description="Says yes to moving the system to the sign-in that just finished."
)
async def move(
    body: AttemptIn,
    principal: SettingsEditor,
    attempts: CurrentAttempts,
    provider: CurrentProvider,
    keys: CurrentSystemKeys,
) -> FinishedOut:
    return await _finished(await attempts.move(provider, body.state, principal), keys)


@router.post("/cancel", status_code=204, description="Ends the sign-in, with what it holds.")
async def cancel(
    body: AttemptIn,
    principal: SettingsEditor,
    attempts: CurrentAttempts,
    provider: CurrentProvider,
) -> Response:
    await attempts.cancel(provider, body.state, principal)
    return Response(status_code=204)


type _Refusal = Refused | NotAnAdmin | CantKeep | CantUse | NotPassed | TryLater


async def _finished(
    found: Connected | AsksFirst | _Refusal, keys: CurrentSystemKeys
) -> FinishedOut:
    match found:
        case Connected(system):
            row = await keys.row(system)
            assert row is not None
            return FinishedOut(system=system_out(row), moves=None)
        case AsksFirst() as asks:
            return FinishedOut(system=None, moves=move_out(asks))
        case refusal:
            raise _refused(refusal)


def _refused(refusal: _Refusal) -> HTTPException:
    match refusal:
        case NotAnAdmin():
            status = 403
        case Refused() | CantUse() | NotPassed():
            status = 422
        case CantKeep() | TryLater():
            status = 503
    return HTTPException(status_code=status, detail=refusal.words)
