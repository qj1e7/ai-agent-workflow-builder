"""Jira, read by the agents while a card run works (ADR 0023, ADR 0035).

The agents read through our platform, never from Jira itself, so they hold no Jira key. Only a
running task may read: the callback token names one run and one task, and the agent runtime holds
it for that task alone. Each read names the card that reads, which the agent runtime's code gives,
never the model, and only the projects that card names are read, as for Confluence. The routes
are under /internal/, so the Portal's proxy never serves them.
"""

import re
from datetime import date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from platform_api.db import Database
from platform_api.monitoring import verify_callback
from platform_api.orchestration.cards import read_projects
from platform_api.orchestration.jira import (
    IssueSearch,
    JiraError,
    JiraIssue,
    JiraPort,
    JiraRefused,
    TicketStatus,
)
from platform_api.orchestration.run_reads_http import still_deployed
from platform_api.orchestration.spec import CardsTask
from platform_api.orchestration.store import Store
from platform_api.settings import Settings
from platform_api.shared import (
    STORED_JIRA_KEY_PATTERN,
    STORED_JIRA_PROJECT_PATTERN,
    RunId,
    TaskId,
    day_start,
)
from platform_api.wire import WireModel, error_response

MIN_WORD = 3
_WORD = re.compile(r"[A-Za-z0-9]{3,}")


class PracticeTicketSummary(WireModel):
    key: str
    project: str
    title: str
    status: TicketStatus
    created_at: datetime
    done_at: datetime | None
    updated_at: datetime
    issue_type: str
    assignee: str | None


class PracticeTicket(PracticeTicketSummary):
    body: str


class PracticeTickets(WireModel):
    tickets: list[PracticeTicketSummary]
    cut_off: bool = False
    """True when more tickets matched than the search returns, so older ones are missing. When the
    Jira account has no time zone, it can be true even when every ticket that matches was
    returned."""


def _summary(ticket: JiraIssue) -> PracticeTicketSummary:
    return PracticeTicketSummary(
        key=ticket.key,
        project=ticket.project,
        title=ticket.title,
        status=ticket.status,
        created_at=ticket.created_at,
        done_at=ticket.done_at,
        updated_at=ticket.updated_at,
        issue_type=ticket.issue_type,
        assignee=ticket.assignee,
    )


def _start(name: str, text: str, zone: ZoneInfo, days_later: int = 0) -> datetime | None:
    if not text:
        return None
    try:
        return day_start(date.fromisoformat(text) + timedelta(days=days_later), zone)
    except ValueError, OverflowError:
        raise HTTPException(422, f"{name} is a day, YYYY-MM-DD") from None


def _words(text: str) -> list[str]:
    """The words a search matches on: letters and digits, at least 3 of them, each once."""
    return list(dict.fromkeys(word.lower() for word in _WORD.findall(text)))


def current_jira(request: Request) -> JiraPort:
    jira: JiraPort = request.app.state.jira
    return jira


router = APIRouter(prefix="/internal/v1/runs/{run_id}/jira", tags=["internal"])
Jira = Annotated[JiraPort, Depends(current_jira)]
CallbackToken = Annotated[str, Header(alias="X-Callback-Token")]
ReadingCard = Annotated[str, Query(description="The id of the card that reads.")]
UNAUTHORIZED = error_response("The callback token is not valid for this run and task")
FORBIDDEN = error_response("The run does not read Jira, or the reading card names no such project")
NO_RUN = error_response("No such run, or no such ticket")
JIRA_DOWN = error_response("Jira could not answer")
JIRA_REFUSED = error_response("Jira refused the request")
# A refusal is not an outage: asking again is refused the same way until the Jira connection is
# fixed. 424 keeps it apart from 503, which an agent may retry.
JIRA_REFUSED_STATUS = 424
# A 401 or 403 from Jira is a refused sign-in or permission, so it is a refusal too, however the
# REST adapter classes it (it keeps a 401 retryable for the write connector).
JIRA_SIGN_IN_STATUSES = frozenset({401, 403})


def _jira_failed(error: JiraError) -> HTTPException:
    if isinstance(error, JiraRefused) or error.status in JIRA_SIGN_IN_STATUSES:
        return HTTPException(status_code=JIRA_REFUSED_STATUS, detail="Jira refused the request")
    return HTTPException(status_code=503, detail="Jira could not answer")


async def _admit(
    request: Request, run_id: RunId, task: str, card: str, token: str
) -> frozenset[str]:
    """Checks the token, then answers the Jira projects the reading card may read. Only a run of
    agent cards may read at all, and only the projects on that card."""
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db
    if not verify_callback(settings.callback_signing_key, run_id, TaskId(task), token, db.clock()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    async with db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="No such run")
    await still_deployed(request, run_id)
    spec = record.spec
    if not isinstance(spec.task, CardsTask):
        raise HTTPException(status_code=403, detail="This run does not read Jira")
    return read_projects(spec.task, card)


@router.get(
    "/tickets",
    responses={401: UNAUTHORIZED, 403: FORBIDDEN, 404: NO_RUN, 424: JIRA_REFUSED, 503: JIRA_DOWN},
)
async def search_tickets(
    run_id: RunId,
    task: Annotated[str, Query()],
    card: ReadingCard,
    token: CallbackToken,
    request: Request,
    jira: Jira,
    project: str = "",
    text: str = "",
    status: str = "",
    done_since: str = "",
    created_since: str = "",
    updated_before: str = "",
    issue_type: str = "",
) -> PracticeTickets:
    """At most 50 tickets, newest first, and `cut_off` says when more matched. An empty filter is
    not applied.

    Days are written YYYY-MM-DD and are days in the team's time zone (TEAM_TIME_ZONE, Singapore
    unless set), the zone of the agents' today and of the last run's day. `done_since` and
    `created_since` mean on or after that day, and `updated_before` means last updated on or
    before that day. `issue_type` is one type or a comma-separated list, such as `Bug,Task`.
    Words of `text` shorter than 3 characters are ignored, and text with no word left matches
    nothing."""
    allowed = await _admit(request, run_id, task, card, token)
    if project and STORED_JIRA_PROJECT_PATTERN.match(project) is None:
        raise HTTPException(422, "project is not a Jira project key")
    wanted: dict[str, TicketStatus | None] = {"": None, "To Do": "To Do", "Done": "Done"}
    if status not in wanted:
        raise HTTPException(422, "status is To Do or Done")
    settings: Settings = request.app.state.settings
    zone = settings.team_time_zone
    since = _start("done_since", done_since, zone)
    created = _start("created_since", created_since, zone)
    updated = _start("updated_before", updated_before, zone, days_later=1)
    kinds = tuple(dict.fromkeys(name.strip() for name in issue_type.split(",") if name.strip()))
    if not allowed or (project and project not in allowed):
        raise HTTPException(403, "The reading card names no such Jira project")
    words = _words(text)
    if text.strip() and not words:
        return PracticeTickets(tickets=[])
    query = IssueSearch(
        tuple([project] if project else sorted(allowed)),
        tuple(words),
        wanted[status],
        since,
        created,
        updated,
        kinds,
    )
    try:
        found = await jira.search(query)
    except JiraError as error:
        raise _jira_failed(error) from error
    return PracticeTickets(
        tickets=[_summary(t) for t in found.issues if t.project in allowed],
        cut_off=found.cut_off,
    )


@router.get(
    "/tickets/{key}",
    responses={401: UNAUTHORIZED, 403: FORBIDDEN, 404: NO_RUN, 424: JIRA_REFUSED, 503: JIRA_DOWN},
)
async def read_ticket(
    run_id: RunId,
    key: str,
    task: Annotated[str, Query()],
    card: ReadingCard,
    token: CallbackToken,
    request: Request,
    jira: Jira,
) -> PracticeTicket:
    allowed = await _admit(request, run_id, task, card, token)
    if STORED_JIRA_KEY_PATTERN.match(key) is None or key.rsplit("-", 1)[0] not in allowed:
        raise HTTPException(status_code=404, detail="No such ticket")
    try:
        ticket = await jira.get_issue(key)
    except JiraError as error:
        raise _jira_failed(error) from error
    if ticket is None or ticket.project not in allowed:
        raise HTTPException(status_code=404, detail="No such ticket")
    return PracticeTicket(**_summary(ticket).model_dump(), body=ticket.body)
