"""Confluence, read by the agents while a card run works (ENGINE-PLAN 2.7).

The agents read through our platform, never from Confluence itself, so they hold no Confluence
key. Only a running task may read: the callback token names one run and one task, as for Jira.
Each read names the card that reads, which the agent runtime's code gives, never the model, and
only a page that card names by its id is read. The model names the page, so text the agent read
can never steer it to another page the key reaches (the security review of DG15, as DG13 did
for GitHub). The route is under /internal/, so the Portal's proxy never serves it.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import Field

from platform_api.db import Database
from platform_api.monitoring import verify_callback
from platform_api.orchestration.cards import read_pages
from platform_api.orchestration.confluence_rest import (
    NOT_CONNECTED,
    ConfluencePages,
    ConfluenceRefused,
    ConfluenceUnavailable,
)
from platform_api.orchestration.run_reads_http import still_deployed
from platform_api.orchestration.spec import CardsTask
from platform_api.orchestration.store import Store
from platform_api.settings import Settings
from platform_api.shared import RunId, TaskId
from platform_api.wire import WireModel, error_response

# A refusal is not an outage: asking again is refused the same way until someone fixes the
# connection or the page. 424 keeps it apart from 503, which an agent may retry.
REFUSED_STATUS = 424
ONLY_ITS_PAGES: Final = "Only a Confluence page the reading card names, by its id, is read."


class ConfluencePageOut(WireModel):
    id: str
    title: str
    version: int
    url: str = Field(description="Where people open the page.")
    text: str = Field(description="The page as plain lines, each table row on one line.")


def current_confluence(request: Request) -> ConfluencePages:
    pages: ConfluencePages = request.app.state.confluence
    return pages


router = APIRouter(prefix="/internal/v1/runs/{run_id}/confluence", tags=["internal"])
Pages = Annotated[ConfluencePages, Depends(current_confluence)]
CallbackToken = Annotated[str, Header(alias="X-Callback-Token")]


async def _admit(request: Request, run_id: RunId, task: str, token: str) -> CardsTask:
    """Checks the token, then that the run is a run of agent cards, the only runs that read."""
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db
    if not verify_callback(settings.callback_signing_key, run_id, TaskId(task), token, db.clock()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    async with db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="No such run")
    await still_deployed(request, run_id)
    if not isinstance(record.spec.task, CardsTask):
        raise HTTPException(status_code=403, detail="This run does not read Confluence")
    return record.spec.task


@router.get(
    "/pages/{page:path}",
    responses={
        401: error_response("The callback token is not valid for this run and task"),
        403: error_response(
            "The run does not read Confluence, or the reading card names no such page"
        ),
        404: error_response("No such run, or Confluence has no such page"),
        REFUSED_STATUS: error_response("Confluence is not connected, or refused the read"),
        503: error_response("Confluence could not answer"),
    },
)
async def read_page(
    run_id: RunId,
    page: str,
    task: Annotated[str, Query()],
    card: Annotated[str, Query(description="The id of the card that reads.")],
    token: CallbackToken,
    request: Request,
    pages: Pages,
) -> ConfluencePageOut:
    """One page the reading card names, by its id. Any other page, and any title, is refused
    before Confluence is asked."""
    cards = await _admit(request, run_id, task, token)
    if page not in read_pages(cards, card):
        raise HTTPException(status_code=403, detail=ONLY_ITS_PAGES)
    if not pages.connected:
        raise HTTPException(status_code=REFUSED_STATUS, detail=NOT_CONNECTED)
    try:
        read = await pages.read_page(page)
    except ConfluenceRefused as refused:
        raise HTTPException(status_code=REFUSED_STATUS, detail=str(refused)) from refused
    except ConfluenceUnavailable as down:
        raise HTTPException(status_code=503, detail="Confluence could not answer") from down
    if read is None:
        raise HTTPException(status_code=404, detail="Confluence has no such page")
    return ConfluencePageOut(
        id=read.id,
        title=read.title,
        version=read.version,
        url=read.url,
        text=read.text,
    )
