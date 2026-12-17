"""GitHub, as the platform's own Read block and the agents read it: with GitHub's System key, read
at each call (DG13, ADR 0061 section 4).

Each read takes the key GitHub has on Settings, Systems now (keys_in_use), so it goes to the
address that row names: the place every deploy record names and the place n8n's GitHub key
reaches. With no row it reads GitHub's public API with no key, the place wiring.deploy_systems
names for GitHub then. A key the platform can't use reads nothing. An Operator's key is called
through the vetted transport (platform_addresses.VettedTransport), so a name that answers with
one of the platform's own addresses reaches nothing.

There are three reads: a repository, its newest releases, and the repositories the key can see,
for a pick list (DG15). Home's GitHub check asks GitHub's rate limit the same way, with the same
key and client. GitHub answers a renamed repository
with a redirect to its id, on the same host. A redirect is followed only there, over https and for
HOPS hops, so the key goes to no other host and no other host is read in GitHub's place (I10). The
platform team chose only the first address, so every hop after it goes through the vetted
transport, whatever the key (the Fable review of DG13, minor 4). The answer says the read moved.
A redirect the platform doesn't follow, or can't, keeps GitHub's redirect status, since GitHub did
answer.

A live workflow reads the repository its deploy record names by GitHub's id (ADR 0065):
`pinned_releases` asks which repository the name leads to now, and reads the releases by the
id only when it is the approved one."""

import asyncio
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated, Final, Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from platform_api.monitoring import limited_words
from platform_api.orchestration.keys_in_use import KeyInUse, KeysNow, KeyUnusable
from platform_api.orchestration.platform_addresses import AddressRefused
from platform_api.settings import GITHUB_API
from platform_api.wire import REPO_PATTERN, WireModel

PAGE_SIZE: Final = 30
LISTED: Final = 50
"""The most repositories a pick list reads, those changed last first."""
HOPS: Final = 3
"""The most redirects one read follows. GitHub sends a renamed repository's read on once."""
FOLLOWS_FOR: Final = 2
"""How many times as long a moved repository's new address gets to answer as the first read got."""
NOTES_LENGTH: Final = 400
"""How much of a release's notes an agent reads."""
RETRY_STATUSES: Final = frozenset({408, 429})
REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})
NO_KEY: Final = "GitHub has a key on Settings, Systems that the platform can’t use now."
LIMITED: Final = limited_words("GitHub")
EXPIRY_HEADER: Final = "github-authentication-token-expiration"
EXPIRY_FORMATS: Final = ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S %z")
HEADERS: Final = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "ai-workflow-builder",
}

type Failure = Literal["not_found", "rate_limited", "refused", "unavailable", "no_key"]


class GitHubRelease(WireModel):
    tag: str
    name: str | None
    published_at: str | None
    prerelease: bool
    draft: bool
    notes: str | None = Field(description="The start of the release's notes, as GitHub has them.")


class GitHubReleases(WireModel):
    status: Literal["read"] = "read"
    releases: list[GitHubRelease] = Field(
        max_length=PAGE_SIZE, description="The newest releases, newest first, as GitHub lists them."
    )
    moved: bool = Field(
        description="GitHub sent the read on to another address, as it does for a "
        "renamed repository."
    )


class GitHubRepository(WireModel):
    status: Literal["found"] = "found"
    full_name: str = Field(description="The name GitHub answers for now, as owner/name.")
    moved: bool


@dataclass(frozen=True)
class FoundRepository:
    """The repository a name leads to now, as GitHub answers it."""

    id: int
    full_name: str
    created_at: datetime | None


@dataclass(frozen=True)
class PinnedReleases:
    """The approved repository's releases, read by its id."""

    releases: GitHubReleases
    moved_to: str | None
    """The name GitHub answers for now, when it isn't the approved one."""


@dataclass(frozen=True)
class OtherRepository:
    """The approved name leads to a repository with another id now. Nothing was read from it."""


class GitHubNotRead(WireModel):
    status: Literal["not_read"] = "not_read"
    failure: Failure
    code: int | None = Field(description="GitHub's HTTP status, or null when none came.")


@dataclass(frozen=True)
class GitHubReached:
    """GitHub answered the check with the key in use."""

    expires_at: datetime | None
    """When the key runs out, as GitHub says, or None for no key or one that never does."""


class GitHubRepositories(WireModel):
    status: Literal["listed"] = "listed"
    repositories: list[str] = Field(
        max_length=LISTED,
        description="Each repository the key can see, as owner/name, those changed last first.",
    )


type ReleasesAnswer = Annotated[GitHubReleases | GitHubNotRead, Field(discriminator="status")]
type RepositoryAnswer = Annotated[GitHubRepository | GitHubNotRead, Field(discriminator="status")]


class _Release(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tag_name: str
    prerelease: bool = False
    draft: bool = False
    name: str | None = None
    published_at: str | None = None
    body: str | None = None


class _Repository(BaseModel):
    model_config = ConfigDict(extra="ignore")

    full_name: str
    id: int | None = None
    created_at: datetime | None = None


_RELEASES = TypeAdapter(list[_Release])
_REPOSITORY = TypeAdapter(_Repository)
_REPOSITORIES = TypeAdapter(list[_Repository])
_REPO = re.compile(REPO_PATTERN)


class SystemGitHub:
    def __init__(self, keys: KeysNow, client: httpx.AsyncClient, vetted: httpx.AsyncClient) -> None:
        self._keys = keys
        self._client = client
        """For a key from the platform's settings, or none, whose address the platform team
        chose."""
        self._vetted = vetted
        """For an Operator's key (platform_addresses.VettedTransport)."""

    async def releases(self, repo: str) -> GitHubReleases | GitHubNotRead:
        return await self._releases(_repo_path(repo, "/releases"))

    async def pinned_releases(
        self, repo: str, pinned: int
    ) -> PinnedReleases | OtherRepository | GitHubNotRead:
        """The releases of the repository GitHub gives the id `pinned`, while the approved name
        `repo` still leads to it, at that name or after a move. They are read at the id's own
        address, so a name taken between the two calls changes nothing that is read."""
        found = await self.found(repo)
        if isinstance(found, GitHubNotRead):
            return found
        if found.id != pinned:
            return OtherRepository()
        read = await self._releases(f"/repositories/{pinned}/releases")
        if isinstance(read, GitHubNotRead):
            return read
        moved = found.full_name if found.full_name.casefold() != repo.casefold() else None
        return PinnedReleases(read, moved)

    async def found(self, repo: str) -> FoundRepository | GitHubNotRead:
        """The repository the name leads to now, with GitHub's id for it."""
        answer = await self._get(_repo_path(repo, ""), {})
        if isinstance(answer, GitHubNotRead):
            return answer
        try:
            found = _REPOSITORY.validate_json(answer.content)
        except ValidationError:
            return GitHubNotRead(failure="unavailable", code=None)
        if found.id is None:
            return GitHubNotRead(failure="unavailable", code=None)
        return FoundRepository(found.id, found.full_name, found.created_at)

    async def _releases(self, path: str | None) -> GitHubReleases | GitHubNotRead:
        answer = await self._get(path, {"per_page": PAGE_SIZE})
        if isinstance(answer, GitHubNotRead):
            return answer
        try:
            found = _RELEASES.validate_json(answer.content)
        except ValidationError:
            return GitHubNotRead(failure="unavailable", code=None)
        releases = [
            GitHubRelease(
                tag=r.tag_name,
                name=r.name,
                published_at=r.published_at,
                prerelease=r.prerelease,
                draft=r.draft,
                notes=(r.body or "")[:NOTES_LENGTH] or None,
            )
            for r in found[:PAGE_SIZE]
        ]
        return GitHubReleases(releases=releases, moved=bool(answer.history))

    async def repository(
        self, repo: str, waits: float | None = None
    ) -> GitHubRepository | GitHubNotRead:
        """The repository GitHub answers for now. `waits` is the longest GitHub gets to answer, in
        seconds, and a repository that moved gets FOLLOWS_FOR times as long to be read again."""
        answer = await self._get(_repo_path(repo, ""), {}, waits)
        if isinstance(answer, GitHubNotRead):
            return answer
        try:
            found = _REPOSITORY.validate_json(answer.content)
        except ValidationError:
            return GitHubNotRead(failure="unavailable", code=None)
        return GitHubRepository(full_name=found.full_name, moved=bool(answer.history))

    async def check(self) -> GitHubReached | GitHubNotRead:
        """Home's GitHub check: GitHub's rate limit, which counts against no limit."""
        answer = await self._call("/rate_limit", {})
        if isinstance(answer, GitHubNotRead):
            return answer
        return GitHubReached(_expiry(answer))

    async def key_now(self) -> KeyInUse | KeyUnusable | None:
        return await self._keys.key_now("github")

    async def repositories(self) -> GitHubRepositories | GitHubNotRead:
        """Every repository GitHub's key can see, for a pick list. With no key there is nobody
        to list them for, so GitHub is not asked."""
        answer = await self._call(
            "/user/repos", {"per_page": LISTED, "sort": "updated"}, needs_key=True
        )
        if isinstance(answer, GitHubNotRead):
            return answer
        try:
            found = _REPOSITORIES.validate_json(answer.content)
        except ValidationError:
            return GitHubNotRead(failure="unavailable", code=None)
        named = [r.full_name for r in found if is_repo(r.full_name)]
        return GitHubRepositories(repositories=named[:LISTED])

    async def close(self) -> None:
        await self._client.aclose()
        await self._vetted.aclose()

    async def _get(
        self, path: str | None, params: Mapping[str, int | str], waits: float | None = None
    ) -> httpx.Response | GitHubNotRead:
        """A repository's read, by the path `_repo_path` gives, which is None for a name that
        isn't owner/name."""
        if path is None:
            return GitHubNotRead(failure="refused", code=400)
        return await self._call(path, params, waits=waits)

    async def _call(
        self,
        path: str,
        params: Mapping[str, int | str],
        needs_key: bool = False,
        waits: float | None = None,
    ) -> httpx.Response | GitHubNotRead:
        match await self.key_now():
            case KeyUnusable():
                return GitHubNotRead(failure="no_key", code=None)
            case None if needs_key:
                return GitHubNotRead(failure="no_key", code=None)
            case None:
                address, token, client = GITHUB_API, None, self._client
            case KeyInUse() as key:
                token = token_of(key)
                address = key.address
                client = self._client if key.from_settings else self._vetted
        headers = dict(HEADERS) | ({} if token is None else {"Authorization": f"Bearer {token}"})
        try:
            async with asyncio.timeout(waits):
                first = await client.get(
                    f"{address.rstrip('/')}{path}", params=dict(params), headers=headers
                )
        except AddressRefused:
            return GitHubNotRead(failure="no_key", code=None)
        except httpx.HTTPError, TimeoutError:
            return GitHubNotRead(failure="unavailable", code=None)
        response = await self._followed(first, None if waits is None else waits * FOLLOWS_FOR)
        if isinstance(response, GitHubNotRead):
            return response
        return _refused(response) or response

    async def _followed(
        self, first: httpx.Response, waits: float | None
    ) -> httpx.Response | GitHubNotRead:
        """GitHub's answer once its redirects are followed, or that GitHub answered with a move the
        platform didn't read: it leaves GitHub's host or https, never ends, or its hop failed."""
        response, passed = first, list[httpx.Response]()
        unread = GitHubNotRead(failure="unavailable", code=first.status_code)
        try:
            async with asyncio.timeout(waits):
                while (onward := response.next_request) is not None:
                    if len(passed) == HOPS or not _same_host(response.url, onward.url):
                        return unread
                    passed.append(response)
                    response = await self._vetted.send(onward, follow_redirects=False)
        except httpx.HTTPError, TimeoutError:
            return unread
        response.history = passed
        return response


def token_of(key: KeyInUse) -> str | None:
    return str(key.data.get("accessToken") or "") or None


def _expiry(response: httpx.Response) -> datetime | None:
    text = response.headers.get(EXPIRY_HEADER, "").strip()
    for shape in EXPIRY_FORMATS:
        try:
            parsed = datetime.strptime(text, shape)
        except ValueError:
            continue
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def is_repo(repo: str) -> bool:
    return _REPO.match(repo) is not None and repo.split("/")[-1] not in {".", ".."}


def _repo_path(repo: str, tail: str) -> str | None:
    """The path of a repository's read, or None for a name that isn't owner/name."""
    if not is_repo(repo):
        return None
    owner, name = (quote(part, safe="") for part in repo.split("/"))
    return f"/repos/{owner}/{name}{tail}"


def _same_host(here: httpx.URL, onward: httpx.URL) -> bool:
    """Whether a redirect stays on the GitHub API host that gave it, over https. An address saved
    as plain http may stay as it is or move up to https. Nothing moves down to http."""
    if here.host != onward.host:
        return False
    at, to = (here.scheme, here.port), (onward.scheme, onward.port)
    return at == to or (at, to) == (("http", None), ("https", None))


def _refused(response: httpx.Response) -> GitHubNotRead | None:
    """What a refusal or an outage means, as the agent runtime's GitHub reader read it before
    DG13: GitHub refuses with a 403 or 429 when asked too often, and only its headers or its
    message say so."""
    status = response.status_code
    if status < HTTPStatus.MULTIPLE_CHOICES:
        return None
    limited = _rate_limited(response)
    if status >= HTTPStatus.INTERNAL_SERVER_ERROR or (status in RETRY_STATUSES and not limited):
        return GitHubNotRead(failure="unavailable", code=status)
    if limited:
        return GitHubNotRead(failure="rate_limited", code=status)
    if status == HTTPStatus.NOT_FOUND:
        return GitHubNotRead(failure="not_found", code=status)
    return GitHubNotRead(failure="refused", code=status)


def _rate_limited(response: httpx.Response) -> bool:
    headers = response.headers
    if headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers:
        return True
    return "rate limit" in response.text.lower()


def counted(releases: Sequence[GitHubRelease], tag_pattern: str) -> list[GitHubRelease]:
    """The stable releases whose tag the tag rule takes, in GitHub's order, newest first."""
    pattern = re.compile(tag_pattern)
    return [r for r in releases if not (r.draft or r.prerelease) and pattern.search(r.tag)]


NOT_FOUND: Final = "GitHub couldn’t find that repository, or its key can’t see it."
REFUSED: Final = "GitHub refused the read. Check GitHub’s key on Settings, Systems."
PROBLEM: Final = "GitHub had a problem."
UNREACHED: Final = "GitHub could not be reached."
MOVED_UNREAD: Final = "GitHub says that repository moved, but its new address couldn’t be read."


def answered(failed: GitHubNotRead) -> bool:
    """Whether GitHub gave an answer, so nobody is told it didn't: it refused, limited how often it
    is asked, or said the repository moved. A key the platform can't use counts too, as GitHub was
    never asked. An outage is GitHub not answering, whatever its code."""
    return failed.failure in ("refused", "rate_limited", "no_key") or failed.code in REDIRECTS


def not_read_words(failed: GitHubNotRead) -> str:
    """Why a read failed, in the words every screen, answer and Teams line uses (W16g). The HTTP
    code stays on `GitHubNotRead.code` for the logs and is never said to a person."""
    match failed.failure:
        case "rate_limited":
            return LIMITED
        case "no_key":
            return NO_KEY
        case "unavailable" if failed.code is None:
            return UNREACHED
        case "unavailable" if failed.code in REDIRECTS:
            return MOVED_UNREAD
        case "not_found":
            return NOT_FOUND
        case "refused" if failed.code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            return REFUSED
        case _:
            return PROBLEM
