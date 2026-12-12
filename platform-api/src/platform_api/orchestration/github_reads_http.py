"""GitHub, read by the agents while a run works (DG13, ADR 0061 section 4).

The agents read through our platform, which reads with GitHub's System key (system_github), so
they hold no GitHub key and read the place every deploy record names. Only a running task may
read: the callback token names one run and one task, as for Jira. Each read names the card that
reads, which the agent runtime's code gives, never the model, and only a repository that card
gives is read, or one of the watchlist's software for a watchlist run. Only a repository and its
newest releases are read. The routes are under /internal/, so the Portal's proxy never serves
them.
"""

from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from platform_api.db import Database
from platform_api.monitoring import verify_callback
from platform_api.orchestration.n8n_calls import Deployed
from platform_api.orchestration.repository_pins import not_checked, other_repository
from platform_api.orchestration.run_reads_http import still_deployed
from platform_api.orchestration.spec import CardsTask, Task, WatchlistTask
from platform_api.orchestration.store import Store
from platform_api.orchestration.system_github import (
    GitHubNotRead,
    GitHubReleases,
    GitHubRepository,
    OtherRepository,
    PinnedReleases,
    ReleasesAnswer,
    RepositoryAnswer,
    SystemGitHub,
)
from platform_api.settings import Settings
from platform_api.shared import RunId, TaskId
from platform_api.wire import error_response

READS_RELEASES: Final = "github.read_releases"


def repositories_read(task: Task, card: str | None) -> frozenset[str]:
    """The repositories one reader of a run may read, folded to lower case as GitHub reads names:
    the watchlist's GitHub software, read with no card, or the GitHub repositories the named card
    gives, if it reads releases. Nothing else, so a card that names no repository reads none
    with the System key (the lead's security review of DG13)."""
    match task:
        case WatchlistTask(software=software) if card is None:
            return frozenset(s.source.ref.casefold() for s in software if s.source.kind == "github")
        case CardsTask(agents=agents) if card is not None:
            return frozenset(
                run.values[i.name].casefold()
                for run in agents
                if run.card.id == card and any(b.tool == READS_RELEASES for b in run.card.blocks)
                for i in run.card.inputs
                if i.kind == "github_repo" and i.name in run.values
            )
        case _:
            return frozenset()


def current_github(request: Request) -> SystemGitHub:
    github: SystemGitHub = request.app.state.github
    return github


router = APIRouter(
    prefix="/internal/v1/runs/{run_id}/github/repos/{owner}/{name}", tags=["internal"]
)
GitHub = Annotated[SystemGitHub, Depends(current_github)]
CallbackToken = Annotated[str, Header(alias="X-Callback-Token")]
ReadingCard = Annotated[
    str | None, Query(description="The id of the card that reads, or none for the watchlist.")
]
RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    401: error_response("The callback token is not valid for this run and task"),
    403: error_response("The reading card or the watchlist names no such repository"),
    404: error_response("No such run"),
}


async def _admit(
    request: Request, run_id: RunId, task: str, card: str | None, token: str, repo: str
) -> int | None:
    """The id the run's record keeps for a repository a card reads, or None to read it by name:
    for the watchlist, whose list no approval names, and for a record with no ids recorded yet
    (ADR 0065)."""
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db
    if not verify_callback(settings.callback_signing_key, run_id, TaskId(task), token, db.clock()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    async with db.transaction("orchestration") as uow:
        record = await Store().load_run(uow, run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="No such run")
    deployed = await still_deployed(request, run_id)
    if repo.casefold() not in repositories_read(record.spec.task, card):
        raise HTTPException(
            status_code=403,
            detail="Only a repository the reading card or the watchlist names is read",
        )
    return None if card is None else _pinned(deployed, repo)


def _pinned(deployed: Deployed | None, repo: str) -> int | None:
    pins = None if deployed is None else deployed.repositories
    if pins is None:
        return None
    pin = pins.get(repo.casefold())
    if pin is None:
        raise HTTPException(status_code=403, detail=not_checked(repo))
    if pin.id is None:
        raise HTTPException(status_code=403, detail=other_repository(repo))
    return pin.id


@router.get("", responses=RESPONSES, response_model=RepositoryAnswer)
async def read_repository(
    run_id: RunId,
    owner: str,
    name: str,
    task: Annotated[str, Query()],
    token: CallbackToken,
    request: Request,
    github: GitHub,
    card: ReadingCard = None,
) -> GitHubRepository | GitHubNotRead:
    """The name GitHub answers for now, which a renamed repository's old name leads to. An
    approved repository is answered from the one read that checks its id, and isn't answered
    when that read fails."""
    repo = f"{owner}/{name}"
    pinned = await _admit(request, run_id, task, card, token, repo)
    if pinned is None:
        return await github.repository(repo)
    found = await github.found(repo)
    if isinstance(found, GitHubNotRead):
        return found
    if found.id != pinned:
        raise HTTPException(status_code=403, detail=other_repository(repo))
    return GitHubRepository(
        full_name=found.full_name, moved=found.full_name.casefold() != repo.casefold()
    )


@router.get("/releases", responses=RESPONSES, response_model=ReleasesAnswer)
async def read_releases(
    run_id: RunId,
    owner: str,
    name: str,
    task: Annotated[str, Query()],
    token: CallbackToken,
    request: Request,
    github: GitHub,
    card: ReadingCard = None,
) -> GitHubReleases | GitHubNotRead:
    """The repository's newest 30 releases, newest first, as GitHub lists them. GitHub's own
    refusal or outage is the answer too, with its status, so the agent words it."""
    repo = f"{owner}/{name}"
    pinned = await _admit(request, run_id, task, card, token, repo)
    if pinned is None:
        return await github.releases(repo)
    match await github.pinned_releases(repo, pinned):
        case OtherRepository():
            raise HTTPException(status_code=403, detail=other_repository(repo))
        case PinnedReleases(releases=read):
            return read
        case GitHubNotRead() as failed:
            return failed
