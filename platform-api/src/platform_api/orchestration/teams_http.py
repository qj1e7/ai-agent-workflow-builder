"""Settings, Systems, Teams posts (ADR 0063). Its own save and refusal path, apart from System
keys', whose history keeps addresses. The address is a secret field: it is never sent back, a
refused body never echoes it (`body_guard.SECRET_BODIES`), and no answer holds it."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, SecretStr

from platform_api.auth import SETTINGS_EDITORS_ONLY, SIGNED_IN, CurrentPrincipal, SettingsEditor
from platform_api.orchestration.teams_setup import (
    KINDS,
    AskFirst,
    Connected,
    NotConnected,
    Posting,
    PostsKind,
    Refused,
    RefusedWhy,
    Saved,
    TeamsGiven,
    TeamsNow,
    TeamsSetup,
)
from platform_api.shared import Principal
from platform_api.wire import WireIn, WireModel, error_response

router = APIRouter()

NOT_CONNECTED = "Teams posts can’t be read now."
STATUS: dict[RefusedWhy, int] = {
    "not_operator": 403,
    "cant_keep": 503,
    "no_hosts": 409,
    "refused": 422,
    "too_soon": 429,
}

type PostState = Literal["connected", "not_connected", "cant_open", "host_not_listed"]


class TeamsPostOut(WireModel):
    kind: PostsKind
    state: PostState = Field(
        description="cant_open: a saved address the platform can't open, so paste it again. "
        "host_not_listed: a saved address on a host the platform no longer lists."
    )
    from_settings: bool = Field(
        description="The address is the deploy's own, set in the platform's settings."
    )
    flow: str | None = Field(
        description="The last 4 characters of the flow's id, so two flows can be told apart. "
        "Never the address."
    )
    channel: str | None = Field(description="The channel's name. A label for people only.")
    email_to: list[str] = Field(description="Tell posts' email list, shown in full.")
    connected_by: str | None
    connected_at: datetime | None
    renewed_by: str | None
    renewed_at: datetime | None
    falls_back: bool = Field(
        description="Team requests with no address of their own go to the approval requests "
        "channel."
    )


class TeamsPostsView(WireModel):
    can_change: bool = Field(description="The person is an Operator now.")
    hosts_named: bool = Field(description="TEAMS_FLOW_HOSTS names the team's environment.")
    can_keep: bool = Field(description="SETTINGS_ENCRYPTION_KEY is set, so a save can be kept.")
    rows: list[TeamsPostOut]


class TeamsPostIn(WireIn):
    address: SecretStr | None = Field(
        default=None,
        max_length=2000,
        description="The flow's address. Write only: it is never sent back. Empty keeps the "
        "saved one.",
    )
    channel: str | None = Field(default=None, max_length=200)
    email_to: list[Annotated[str, Field(max_length=320)]] | None = Field(
        default=None, max_length=200
    )
    confirm: bool = Field(
        default=False, description="The person read what the save does first, and goes on."
    )


class TeamsSaveOut(WireModel):
    saved: bool
    said: str = Field(description="What the save did, or what it would do, in the app's words.")
    ask_first: bool = Field(description="Nothing was posted. Send again with confirm to go on.")
    paused: int
    view: TeamsPostsView


def current_teams_setup(request: Request) -> TeamsSetup:
    setup: TeamsSetup | None = getattr(request.app.state, "teams_setup", None)
    if setup is None:
        raise HTTPException(status_code=503, detail=NOT_CONNECTED)
    return setup


CurrentTeamsSetup = Annotated[TeamsSetup, Depends(current_teams_setup)]


def _row(kind: PostsKind, posting: Posting, now: TeamsNow) -> TeamsPostOut:
    falls_back = kind == "requests" and now.requests_go_to() is now.approvals
    match posting:
        case Connected() as on:
            return TeamsPostOut(
                kind=kind,
                state="connected",
                from_settings=on.from_settings,
                flow=on.flow.end,
                channel=on.channel,
                email_to=list(on.email_to),
                connected_by=on.connected_by_name,
                connected_at=on.connected_at,
                renewed_by=on.renewed_by_name,
                renewed_at=on.renewed_at,
                falls_back=False,
            )
        case NotConnected() as off:
            state: PostState = "not_connected" if off.why == "none" else off.why
            return TeamsPostOut(
                kind=kind,
                state=state,
                from_settings=False,
                flow=None,
                channel=off.channel,
                email_to=list(off.email_to),
                connected_by=None,
                connected_at=None,
                renewed_by=None,
                renewed_at=None,
                falls_back=falls_back and isinstance(now.approvals, Connected),
            )


async def teams_view(setup: TeamsSetup, principal: Principal) -> TeamsPostsView:
    now = await setup.now()
    return TeamsPostsView(
        can_change=await setup.may_change_settings_now(principal),
        hosts_named=setup.hosts_named,
        can_keep=setup.keeps,
        rows=[_row(kind, now.of(kind), now) for kind in KINDS],
    )


@router.get(
    "/api/v1/settings/teams",
    tags=["settings"],
    responses={**SIGNED_IN, 503: error_response(NOT_CONNECTED)},
)
async def get_teams_posts(principal: CurrentPrincipal, setup: CurrentTeamsSetup) -> TeamsPostsView:
    """Where approval requests, Tell posts and team requests go. Everyone signed in may see it.
    No address is ever in it."""
    return await teams_view(setup, principal)


@router.put(
    "/api/v1/settings/teams/{kind}",
    tags=["settings"],
    responses={
        **SETTINGS_EDITORS_ONLY,
        409: error_response("No host is listed for the team's environment yet"),
        422: error_response("The address, the list or the test post was refused"),
        429: error_response("One test post a minute"),
        503: error_response("The address can't be kept"),
    },
)
async def put_teams_post(
    kind: PostsKind, body: TeamsPostIn, principal: SettingsEditor, request: Request
) -> TeamsSaveOut:
    """Saves the address once the flow takes a test post, or says first what the save would
    pause or leave waiting. The route lets only an Operator in, and the save reads the person's
    roles again while it saves (ADR 0029). The setup is looked up after the body is read, so a
    bad body answers 422 whether or not Teams posts can be kept."""
    setup = current_teams_setup(request)
    given = TeamsGiven(
        None if body.address is None else body.address.get_secret_value(),
        body.channel,
        None if body.email_to is None else tuple(body.email_to),
        body.confirm,
    )
    match await setup.save(kind, given, principal):
        case Refused(words=words, why=why):
            raise HTTPException(status_code=STATUS[why], detail=words)
        case AskFirst(words):
            saved, said, ask, paused = False, words, True, 0
        case Saved(said=said, paused=paused):
            saved, ask = True, False
    view = await teams_view(setup, principal)
    return TeamsSaveOut(saved=saved, said=said, ask_first=ask, paused=paused, view=view)


@router.delete(
    "/api/v1/settings/teams/{kind}",
    tags=["settings"],
    responses={**SETTINGS_EDITORS_ONLY, 503: error_response(NOT_CONNECTED)},
)
async def disconnect_teams_post(
    kind: PostsKind, principal: SettingsEditor, request: Request
) -> TeamsPostsView:
    """Disconnect. It pauses nothing, and the deploy's own address doesn't come back."""
    setup = current_teams_setup(request)
    match await setup.disconnect(kind, principal):
        case Refused(words=words, why=why):
            raise HTTPException(status_code=STATUS[why], detail=words)
        case _:
            return await teams_view(setup, principal)
