from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.deploys import NotCarried
from platform_api.builder.held_before import HeldBefore
from platform_api.builder.http import Operator
from platform_api.builder.lifecycle import TooLate
from platform_api.builder.lifecycle_http import (
    CHANGED_IN_N8N,
    CHANGED_SINCE_OPENED,
    N8N_NOT_READY,
    refused_in_n8n,
)
from platform_api.builder.models import (
    EXPECTED_VERSION,
    AddressIn,
    AddSoftware,
    FindIn,
    FindOut,
    ScheduleSaveIn,
    WatchlistOut,
    WatchlistView,
)
from platform_api.builder.n8n_draft import DraftRefused, N8nNotReady
from platform_api.builder.versions import ChangedSince
from platform_api.builder.watchlist import (
    LAST_ONE_NEEDED,
    LastOneNeeded,
    NeverAtThatAddress,
    NoMoveReported,
    NoSuchSoftware,
    NoWatchlist,
    RepoAddedAgainSinceRemoval,
    RepoAlreadyWatched,
    ScheduleRefused,
    Watchlist,
    WatchlistFull,
)
from platform_api.orchestration import ChangedInN8n
from platform_api.shared import SoftwareId
from platform_api.wire import error_response


def current_watchlist(request: Request) -> Watchlist:
    watchlist: Watchlist = request.app.state.watchlist
    return watchlist


CurrentWatchlist = Annotated[Watchlist, Depends(current_watchlist)]

router = APIRouter(prefix="/api/v1", tags=["builder"])


@router.get(
    "/watchlist",
    description="The team's watchlist, or null until the first software is added.",
    responses=SIGNED_IN,
)
async def get_watchlist(principal: CurrentPrincipal, watchlist: CurrentWatchlist) -> WatchlistOut:
    return WatchlistOut(watchlist=await watchlist.view())


def _full(limit: int) -> HTTPException:
    problem = {
        "type": "watchlist_full",
        "loc": ["body"],
        "msg": f"The watchlist holds {limit} software at most",
    }
    return HTTPException(422, [problem])


@router.post(
    "/watchlist/find",
    description=(
        "Finds where a software's plain name is published. The agent runtime looks the name "
        "up in a reviewed list, never through a model. When the list has no such name, it "
        "searches GitHub's public repositories through the platform's GitHub connection and "
        "offers at most 3 (found_by github_search, with stars). It asks GitHub about each match "
        "with the watchlist's own tag rule before offering it. Nothing is saved: the person "
        "picks a match, then adds it with POST /watchlist/software. Only a single match from "
        "the reviewed list may be confirmed as it is; a search match is always a choice. A "
        "match that is already watched says so."
    ),
    responses=OPERATORS_ONLY,
)
async def find_software(body: FindIn, principal: Operator, watchlist: CurrentWatchlist) -> FindOut:
    return await watchlist.find(body.name)


@router.post(
    "/watchlist/software",
    status_code=201,
    description="Adds software to the watchlist, making the watchlist on the first add.",
    responses={**OPERATORS_ONLY, 409: error_response("This repository is already watched")},
)
async def add_software(
    body: AddSoftware, principal: Operator, watchlist: CurrentWatchlist
) -> WatchlistView:
    match await watchlist.add(principal, body):
        case WatchlistView() as added:
            return added
        case RepoAlreadyWatched(ref):
            raise HTTPException(409, f"{ref} is already watched")
        case WatchlistFull(limit):
            raise _full(limit)


@router.delete(
    "/watchlist/software/{software_id}",
    responses={
        **OPERATORS_ONLY,
        404: error_response("No such watched software"),
        409: error_response(LAST_ONE_NEEDED),
    },
)
async def remove_software(
    software_id: str, principal: Operator, watchlist: CurrentWatchlist
) -> WatchlistView:
    match await watchlist.remove(principal, SoftwareId(software_id)):
        case WatchlistView() as left:
            return left
        case NoSuchSoftware():
            raise HTTPException(404, "No such watched software")
        case LastOneNeeded():
            raise HTTPException(409, LAST_ONE_NEEDED)


@router.post(
    "/watchlist/software/{software_id}/restore",
    description=(
        "Puts removed software back on the watchlist as it was, with the same id, so what the "
        "platform learned about it comes back too, within a day of the removal. Software "
        "already on the list stays as it is."
    ),
    responses={
        **OPERATORS_ONLY,
        404: error_response("This software was never on the watchlist"),
        409: error_response("The repository was added again after it was removed"),
        410: error_response("The software was removed more than a day ago"),
    },
)
async def restore_software(
    software_id: str, principal: Operator, watchlist: CurrentWatchlist
) -> WatchlistView:
    match await watchlist.restore(principal, SoftwareId(software_id)):
        case WatchlistView() as restored:
            return restored
        case NoSuchSoftware():
            raise HTTPException(404, "This software was never on the watchlist")
        case TooLate():
            raise HTTPException(
                410, "This software was removed more than a day ago, so it can’t be put back."
            )
        case RepoAddedAgainSinceRemoval(ref):
            raise HTTPException(
                409,
                f"{ref} was added again after it was removed, so the removed entry cannot come "
                "back",
            )
        case WatchlistFull(limit):
            raise _full(limit)


@router.post(
    "/watchlist/software/{software_id}/address",
    description=(
        "Replaces the saved repository of one software with the one GitHub reported at the "
        "latest check (moved_to on the row), after the person confirmed it. The body names the "
        "address the person saw. A new version of the list is saved, so every later check reads "
        "the new address. Only the watchlist changes: nothing is written to GitHub or Jira. "
        "Asking again for the address already saved changes nothing."
    ),
    responses={
        **OPERATORS_ONLY,
        404: error_response("No such watched software"),
        409: error_response(
            "GitHub has not reported that address for this software, or the list already watches it"
        ),
    },
)
async def use_new_address(
    software_id: str, body: AddressIn, principal: Operator, watchlist: CurrentWatchlist
) -> WatchlistView:
    match await watchlist.use_new_address(principal, SoftwareId(software_id), body.repo):
        case WatchlistView() as switched:
            return switched
        case NoSuchSoftware():
            raise HTTPException(404, "No such watched software")
        case NoMoveReported():
            raise HTTPException(
                409, "GitHub has not reported that address for this software at the latest check"
            )
        case RepoAlreadyWatched(ref):
            raise HTTPException(409, f"{ref} is already watched")


@router.post(
    "/watchlist/software/{software_id}/address/undo",
    description=(
        "Puts back the address a software had before the new one was used, within a day of the "
        "switch, as the restore of a removal does. The body names the address to put back. "
        "Asking for the address already saved changes nothing."
    ),
    responses={
        **OPERATORS_ONLY,
        404: error_response("No such watched software"),
        409: error_response("The software never had that address, or the list now watches it"),
        410: error_response("The address was switched more than a day ago"),
    },
)
async def put_address_back(
    software_id: str, body: AddressIn, principal: Operator, watchlist: CurrentWatchlist
) -> WatchlistView:
    match await watchlist.put_address_back(principal, SoftwareId(software_id), body.repo):
        case WatchlistView() as back:
            return back
        case NoSuchSoftware():
            raise HTTPException(404, "No such watched software")
        case NeverAtThatAddress(ref):
            raise HTTPException(409, f"This software was never at {ref}")
        case RepoAlreadyWatched(ref):
            raise HTTPException(409, f"{ref} is already watched")
        case TooLate():
            raise HTTPException(
                410, "The address was changed more than a day ago, so it can’t be put back."
            )


SCHEDULE_REFUSED = {
    **OPERATORS_ONLY,
    404: error_response("The watchlist does not exist yet"),
    409: error_response(f"{CHANGED_SINCE_OPENED} Or: {CHANGED_IN_N8N}"),
    503: N8N_NOT_READY,
}


@router.put(
    "/watchlist/schedule",
    description=(
        "Saves when the watchlist is checked on its own. The caller becomes the schedule "
        "owner, who can never approve a scheduled check. On its own n8n workflow, the Schedule "
        "Trigger changes first, under the version compare, and nothing is saved when n8n does "
        "not take it. A save made from a version of the watchlist that is no longer in use "
        "saves nothing."
    ),
    responses=SCHEDULE_REFUSED,
)
async def save_schedule(
    body: ScheduleSaveIn, principal: Operator, watchlist: CurrentWatchlist
) -> WatchlistView:
    return _scheduled(await watchlist.save_schedule(principal, body))


@router.delete(
    "/watchlist/schedule",
    description="Turns the schedule off. Checks then start only when an Operator starts one. "
    "Turning it off from a version of the watchlist that is no longer in use changes nothing.",
    responses=SCHEDULE_REFUSED,
)
async def turn_off_schedule(
    principal: Operator,
    watchlist: CurrentWatchlist,
    expected_version: Annotated[int, Query(description=EXPECTED_VERSION)],
) -> WatchlistView:
    return _scheduled(await watchlist.turn_off_schedule(principal, expected_version))


def _scheduled(
    saved: WatchlistView | NoWatchlist | ScheduleRefused,
) -> WatchlistView:
    match saved:
        case WatchlistView():
            return saved
        case NoWatchlist():
            raise HTTPException(404, "Add software first, then set the schedule")
        case ChangedSince():
            raise HTTPException(409, CHANGED_SINCE_OPENED)
        case N8nNotReady() | DraftRefused() | ChangedInN8n() | HeldBefore() | NotCarried():
            raise refused_in_n8n(saved)
