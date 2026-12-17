"""Reading GitHub for a workflow's agents (DG13, ADR 0061 section 4). They read through the
platform, which reads with GitHub's System key, so the place a deploy record names is the place
they read, and the agent holds no GitHub key. The runtime's own GITHUB_API_BASE is read, with no
token, only for the Planner's software search and the GitHub connection check."""

from typing import Annotated, Final, Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from agent_runtime.contract import TaskRequest
from agent_runtime.jira import MAX_ANSWER_BYTES, TIMEOUT_SECONDS, TOKEN_HEADER
from agent_runtime.release_source import (
    TOO_LARGE,
    Fetched,
    MovableSource,
    Release,
    SourceRejected,
    SourceUnavailable,
    SourceUnreadable,
)
from agent_runtime.request_cause import OutsideClient

NOT_FOR_THIS_RUN: Final = "is read only for a repository the card or the watchlist names"
NO_KEY: Final = "has a key on Settings, Systems that the platform can’t use now"
NOT_SET_UP: Final = "is read through the platform, and this runtime has no platform address"


class _Release(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tag: str
    name: str | None = None
    published_at: str | None = None
    prerelease: bool = False
    draft: bool = False
    notes: str | None = None


class _Releases(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["read"]
    releases: list[_Release]
    moved: bool


class _Repository(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["found"]
    full_name: str
    moved: bool


class _NotRead(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["not_read"]
    failure: Literal["not_found", "rate_limited", "refused", "unavailable", "no_key"]
    code: int | None = None


_RELEASES = TypeAdapter(Annotated[_Releases | _NotRead, Field(discriminator="status")])
_REPOSITORY = TypeAdapter(Annotated[_Repository | _NotRead, Field(discriminator="status")])


class PlatformGitHub:
    """One task's GitHub, read through the platform. The task's callback token goes only to the
    platform address it was set up with, no redirect is followed, and every call times out."""

    def __init__(
        self,
        base_url: str,
        run_id: str,
        task_id: str,
        card: str | None,
        token: str,
        client: httpx.Client,
    ) -> None:
        self._base = f"{base_url.rstrip('/')}/internal/v1/runs/{quote(run_id, safe='')}/github"
        self._asks = {"task": task_id} | ({} if card is None else {"card": card})
        """The task, and the card that reads, or none for the watchlist. The platform reads only
        the repositories that card or the watchlist names."""
        self._headers = {TOKEN_HEADER: token}
        self._client = client

    def fetch(self, repo: str) -> list[Release]:
        return self.fetch_noting_move(repo).releases

    def fetch_noting_move(self, repo: str) -> Fetched:
        match self._ask(repo, "/releases", _RELEASES):
            case _NotRead() as failed:
                raise _failure(failed)
            case _Releases(releases=found, moved=moved):
                releases = [
                    Release(
                        r.tag,
                        prerelease=r.prerelease,
                        draft=r.draft,
                        name=r.name,
                        published_at=r.published_at,
                        notes=r.notes,
                    )
                    for r in found
                ]
                return Fetched(releases, redirected=moved)

    def current_name(self, repo: str) -> str:
        match self._ask(repo, "", _REPOSITORY):
            case _NotRead() as failed:
                raise _failure(failed)
            case _Repository(full_name=name):
                return name

    def _ask[T](self, repo: str, tail: str, shape: TypeAdapter[T]) -> T:
        parts = repo.split("/", 1)
        if len(parts) != 2 or any(part in {"", ".", ".."} for part in parts):
            raise SourceRejected(400)
        owner, name = (quote(part, safe="") for part in parts)
        try:
            response = self._client.get(
                f"{self._base}/repos/{owner}/{name}{tail}",
                params=self._asks,
                headers=self._headers,
                follow_redirects=False,
                timeout=TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as error:
            raise SourceUnavailable(None) from error
        if response.status_code >= 500:
            raise SourceUnavailable(None)
        if response.status_code != 200:
            raise SourceUnreadable(NOT_FOR_THIS_RUN)
        if len(response.content) > MAX_ANSWER_BYTES:
            raise SourceUnreadable(TOO_LARGE)
        try:
            return shape.validate_json(response.content)
        except ValidationError as error:
            raise SourceUnavailable(None) from error


def _failure(failed: _NotRead) -> Exception:
    """GitHub's answer as the platform gave it, as the runtime's own GitHub reader raised it."""
    match failed.failure:
        case "unavailable":
            return SourceUnavailable(failed.code)
        case "rate_limited":
            return SourceRejected(failed.code or 403, limited=True)
        case "not_found" | "refused":
            return SourceRejected(failed.code or 400)
        case "no_key":
            return SourceUnreadable(NO_KEY)


class NoGitHub:
    """A runtime with no platform address reads no workflow's GitHub."""

    def fetch(self, repo: str) -> list[Release]:
        raise SourceUnreadable(NOT_SET_UP)

    def fetch_noting_move(self, repo: str) -> Fetched:
        raise SourceUnreadable(NOT_SET_UP)

    def current_name(self, repo: str) -> str:
        raise SourceUnreadable(NOT_SET_UP)


def no_github(request: TaskRequest, card: str | None) -> MovableSource:
    return NoGitHub()


class PlatformGitHubFor:
    def __init__(self, base_url: str, client: httpx.Client | None = None) -> None:
        self._base_url = base_url
        self._client = client or OutsideClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)

    def __call__(self, request: TaskRequest, card: str | None) -> MovableSource:
        return PlatformGitHub(
            self._base_url,
            request.run_id,
            request.task_id,
            card,
            request.callback.token,
            self._client,
        )
