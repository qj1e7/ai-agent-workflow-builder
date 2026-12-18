from datetime import datetime
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from platform_api.auth import SETTINGS_EDITORS_ONLY, SIGNED_IN, CurrentPrincipal, SettingsEditor
from platform_api.builder.ask_words import USUAL_AT_FIRST
from platform_api.builder.team_defaults import (
    LABELS,
    DefaultKey,
    DefaultsNow,
    NotAChoice,
    NotAnAdmin,
    TeamDefaults,
)
from platform_api.shared import Principal, may_change_settings
from platform_api.wire import WireIn, WireModel, error_response

router = APIRouter(prefix="/api/v1", tags=["builder"])

FILLED_IN: Final = "Filled in on every new draft."
ASKED: Final = "The Planner asks each time."
TEAMS_CHANNEL: Final = "Workflows post to one Teams channel, so there is nothing to pick yet."
ONE_CHANNEL: Final = "The team’s channel"
"""The Teams channel row's value, which its line explains, so it never reads Ask each time."""
TIME_ZONE: Final = "The platform’s settings set it, and every workflow runs on it."
USUAL_NUMBER: Final = "The usual number for a new Ask an Approver step. A step can use another."
PICKED: Final[tuple[DefaultKey, ...]] = ("jira_project", "approvers")
"""The defaults set by picking one of the row's choices."""


class DefaultChoiceOut(WireModel):
    value: str
    label: str = Field(description="The system's own name beside it, as OPS, Operations.")


class TeamDefaultOut(WireModel):
    key: Literal["jira_project", "approvers", "teams_channel", "time_zone", "ask_above"] = Field(
        description="ask_above is a number of records, typed and never picked, so its row has no "
        "choices."
    )
    label: str
    value: str | None = Field(
        description="Null is Ask each time. For ask_above, the number, as 20, never null."
    )
    words: str = Field(description="One line under the label.")
    choices: list[DefaultChoiceOut] = Field(
        description="What an Admin can set it to, besides Ask each time. Empty for ask_above and "
        "for a row nobody can change here."
    )
    can_change: bool
    why_short: str | None = Field(
        description="Why some choices may be missing, as when Jira can't list its projects."
    )
    first_value: str | None = Field(
        default=None,
        description="For ask_above, the number the platform was set up with, for the last line "
        "of Changes. Null for every other row.",
    )


class DefaultChangeOut(WireModel):
    key: DefaultKey
    label: str = Field(description="The row's own label.")
    was: str | None = Field(
        description="The value before. Null for Ask each time, and for a change from before 16 "
        "Dec 2026, which didn't keep it. Never null for ask_above."
    )
    value: str | None = Field(description="The value it was set to. Null is Ask each time.")
    by: str = Field(
        description="Who made it, by name, as Alice, or Alice, acting as Bob while Act as is on."
    )
    summary: str = Field(description="Who changed what, as Alice set the Jira project to OPS.")
    at: datetime


class TeamDefaultsOut(WireModel):
    rows: list[TeamDefaultOut]
    you_can_change: bool = Field(description="An Admin may change them, with no approval.")
    changes: list[DefaultChangeOut] = Field(
        description="The newest changes of every default, newest first, in one list."
    )


class TeamDefaultIn(WireIn):
    value: str | None = Field(
        max_length=200,
        description="One of the row's choices, or null. For ask_above, a whole number from 1 to "
        "100 as it was typed.",
    )


def current_defaults(request: Request) -> TeamDefaults:
    defaults: TeamDefaults = request.app.state.team_defaults
    return defaults


CurrentDefaults = Annotated[TeamDefaults, Depends(current_defaults)]


async def _out(defaults: TeamDefaults, now: DefaultsNow, viewer: Principal) -> TeamDefaultsOut:
    can = may_change_settings(viewer.roles)
    rows: list[TeamDefaultOut] = []
    for key in PICKED:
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
            value=ONE_CHANNEL,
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
    rows.append(
        TeamDefaultOut(
            key="ask_above",
            label=LABELS["ask_above"],
            value=now.values["ask_above"],
            words=USUAL_NUMBER,
            choices=[],
            can_change=can,
            why_short=None,
            first_value=str(USUAL_AT_FIRST),
        )
    )
    changes = [
        DefaultChangeOut(
            key=c.key,
            label=LABELS[c.key],
            was=c.was,
            value=c.value,
            by=c.by_name,
            summary=c.summary,
            at=c.at,
        )
        for c in now.changes
    ]
    return TeamDefaultsOut(rows=rows, you_can_change=can, changes=changes)


def _named(value: str, name: str | None) -> str | None:
    return None if name is None or name == value else name


def _label(value: str, name: str) -> str:
    return value if name == value else f"{value}, {name}"


@router.get(
    "/settings/team-defaults",
    description="The team's defaults (DG14): the Jira project and who approves, each a value or "
    "Ask each time (null), with what each can be set to, the Teams channel and time zone, which "
    "can't be changed here yet, and the usual number of records above which an Ask an Approver "
    "step asks (ADR 0070). A new draft copies them in as guesses it shows, and nothing reads them "
    "at run time. Anyone signed in may read them.",
    responses={**SIGNED_IN},
)
async def read_team_defaults(
    principal: CurrentPrincipal, defaults: CurrentDefaults
) -> TeamDefaultsOut:
    return await _out(defaults, await defaults.now(), principal)


@router.put(
    "/settings/team-defaults/{key}",
    description="Set one default to one of its choices, or to Ask each time (null). ask_above "
    "takes a whole number from 1 to 100, never null. Any Admin, with no approval. The change is "
    "kept with who made it and the value before. It changes no draft already made and no live "
    "workflow: only a draft made after it copies it in. 409, with the words to show, when the "
    "value isn't one of the row's choices or such a number.",
    responses={**SETTINGS_EDITORS_ONLY, 409: error_response(NotAChoice().words)},
)
async def change_team_default(
    key: DefaultKey,
    body: TeamDefaultIn,
    principal: SettingsEditor,
    defaults: CurrentDefaults,
) -> TeamDefaultsOut:
    match await defaults.change(key, body.value, principal):
        case NotAnAdmin(words):
            raise HTTPException(403, words)
        case NotAChoice(words):
            raise HTTPException(409, words)
        case DefaultsNow() as now:
            return await _out(defaults, now, principal)
