"""The card a new team request puts in the team's Teams channel (ADR 0038).

It is a nudge. It names who asked and what kind of request it is, and has one button that opens
the app. It does not hold the person's words, because a note may hold something that should
stay in the app, and nothing can be answered in Teams. The channel is the one the approval card
uses, or TEAMS_REQUESTS_WEBHOOK_URL when that is set.
"""

import logging
from dataclasses import dataclass
from typing import Literal

from platform_api.orchestration.teams import (
    AdaptiveCard,
    TextBlock,
    TextRun,
    _plain,  # pyright: ignore[reportPrivateUsage]
    _runs,  # pyright: ignore[reportPrivateUsage]
    header,
    open_in,
)

logger = logging.getLogger(__name__)

type RequestKind = Literal["ask_the_team", "support"]
type TeamsPost = Literal["posted", "no_channel", "failed", "not_confirmed"]
"""How a team request's card went: posted, no channel set up, refused or never sent (failed), or
sent with no answer in time (not_confirmed), so it may have reached the channel."""

FALLBACK = "A new request for the team is waiting in AI Workflow Builder."


@dataclass(frozen=True)
class RequestNotice:
    kind: RequestKind
    asked_by_name: str
    open_url: str
    practice: bool = False


def request_card(notice: RequestNotice) -> AdaptiveCard:
    if notice.kind == "support":
        title, what = "Platform problem reported", " reported a problem with the platform."
    else:
        title, what = "New request for the team", " asked the team for something."
    if notice.practice:
        title = "Practice request"
    return AdaptiveCard(
        fallbackText=FALLBACK,
        body=[
            header("Team request", "New", "emphasis"),
            TextBlock(text=title, weight="bolder", size="large", spacing="medium"),
            _runs(
                _plain(notice.asked_by_name, weight="bolder", page="request"),
                TextRun(text=what),
            ),
            TextBlock(text="Open the request to read it. Nothing can be answered in Teams."),
        ],
        actions=[open_in(notice.open_url)],
    )


__all__ = ["RequestKind", "RequestNotice", "TeamsPost", "request_card"]
