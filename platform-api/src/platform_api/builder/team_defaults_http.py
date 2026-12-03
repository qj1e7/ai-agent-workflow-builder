from datetime import datetime
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.http import operators_only
from platform_api.builder.team_defaults import (
    KEYS,
    LABELS,
    DefaultsNow,
    NotAChoice,
    NotAnOperator,
    TeamDefaults,
)
from platform_api.shared import Principal, Role
from platform_api.wire import WireIn, WireModel, error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

CHANGE_DEFAULTS: Final = "Only an Operator can change the team's defaults."
FILLED_IN: Final = "Filled in on every new draft. Each one shows there as a guess you can change."
ASKED: Final = "The Planner asks each time."
TEAMS_CHANNEL: Final = (
    "Tell posts to the one Teams channel its flow names, so there is nothing to pick yet."
)
TIME_ZONE: Final = "The platform's settings set it, and every workflow runs on it."

Changer = Annotated[Principal, Depends(operators_only(CHANGE_DEFAULTS))]


class DefaultChoiceOut(WireModel):
    value: str
    label: str = Field(description="The system's own name beside it, as OPS, Operations.")


class TeamDefaultOut(WireModel):
    key: Literal["jira_project", "approvers", "teams_channel", "time_zone"]
    label: str
    value: str | None = Field(description="Null is Ask each time.")
    words: str = Field(description="One line under the label.")
    choices: list[DefaultChoiceOut] = Field(
        description="What an Operator can set it to, besides Ask each time. Empty for a row "
        "nobody can change here."
    )
    can_change: bool
    why_short: str | None = Field(
        description="Why some choices may be missing, as when Jira can't list its projects."
    )


class DefaultChangeOut(WireModel):
    summary: str = Field(description="Who changed what, as Alice set Jira project to OPS.")
    at: datetime


class TeamDefaultsOut(WireModel):
    rows: list[TeamDefaultOut]
    you_can_change: bool = Field(description="An Operator may change them, with no approval.")
    changes: list[DefaultChangeOut] = Field(description="The newest changes first.")


class TeamDefaultIn(WireIn):
    value: str | None = Field(max_length=200, description="One of the row's choices, or null.")


def current_defaults(request: Request) -> TeamDefaults:
    defaults: TeamDefaults = request.app.state.team_defaults
    return defaults


CurrentDefaults = Annotated[TeamDefaults, Depends(current_defaults)]


async def _out(defaults: TeamDefaults, now: DefaultsNow, viewer: Principal) -> TeamDefaultsOut:
    can = Role.OPERATOR in viewer.roles
    rows: list[TeamDefaultOut] = []
    for key in KEYS:
        offered, why = await defaults.choices(key)
        value = now.values.get(key)
        named = {n.value: n.name for n in offered}
        rows.append(
            TeamDefaultOut(
                key=key,
                label=LABELS[key],
                value=value,
                words=ASKED if value is None else _named(value, named.get(value)) or FILLED_IN,
                choices=[
                    DefaultChoiceOut(value=n.value, label=_label(n.value, n.name)) for n in offered
                ],
                can_change=can,
                why_short=why,
            )
        )
    rows.append(
        TeamDefaultOut(
            key="teams_channel",
            label="Teams channel",
            value=None,
            words=TEAMS_CHANNEL,
            choices=[],
            can_change=False,
            why_short=None,
        )
    )
    rows.append(
        TeamDefaultOut(
            key="time_zone",
            label="Time zone",
            value=defaults.time_zone,
            words=TIME_ZONE,
            choices=[],
            can_change=False,
            why_short=None,
        )
    )
    changes = [DefaultChangeOut(summary=c.summary, at=c.at) for c in now.changes]
    return TeamDefaultsOut(rows=rows, you_can_change=can, changes=changes)


def _named(value: str, name: str | None) -> str | None:
    return None if name is None or name == value else name


def _label(value: str, name: str) -> str:
    return value if name == value else f"{value}, {name}"


@router.get(
    "/settings/team-defaults",
    description="The team's defaults (DG14): the Jira project and who approves, each a value or "
    "Ask each time (null), with what each can be set to, and the Teams channel and time zone, "
    "which can't be changed here yet. A new draft copies them in as guesses it shows, and nothing "
    "reads them at run time. Anyone signed in may read them.",
    responses={**SIGNED_IN},
)
async def read_team_defaults(
    principal: CurrentPrincipal, defaults: CurrentDefaults
) -> TeamDefaultsOut:
    return await _out(defaults, await defaults.now(), principal)


@router.put(
    "/settings/team-defaults/{key}",
    description="Set one default to one of its choices, or to Ask each time (null). Any Operator, "
    "with no approval. The change is kept with who made it. It changes no live workflow: only a "
    "draft made after it copies it in. 409 when the value isn't one of the row's choices.",
    responses={**OPERATORS_ONLY, 409: error_response(NotAChoice().words)},
)
async def change_team_default(
    key: Literal["jira_project", "approvers"],
    body: TeamDefaultIn,
    principal: Changer,
    defaults: CurrentDefaults,
) -> TeamDefaultsOut:
    match await defaults.change(key, body.value, principal):
        case NotAnOperator(words):
            raise HTTPException(403, words)
        case NotAChoice(words):
            raise HTTPException(409, words)
        case DefaultsNow() as now:
            return await _out(defaults, now, principal)
