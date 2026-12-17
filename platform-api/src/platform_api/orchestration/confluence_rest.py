"""The one Confluence adapter. It reads a page Confluence's key can read (ENGINE-PLAN 2.7, D2,
DG13), and lists the pages the key can see for a pick list, by id and title (DG15). It never
writes.

The address and the key come from the settings, never from a request. A request names any page by
its id, the number in its address, or a listed page (CONFLUENCE_PAGES) by its title, and the key
decides what Confluence lets it read. Only digits go into the address of a page that isn't
listed. Confluence's REST API is the same on Atlassian Cloud and Data Center under the wiki's own
address.

For the live check (ADR 0067), it also asks whether a page a block updates still exists and the
key may update it, and whether a space a block adds pages to still exists. Atlassian Cloud answers
through REST v2 and Data Center through REST v1, and the settings say which: an email means Cloud.
Those calls are the check's own: one try, no wait, a time limit, and a typed answer that keeps none
of Confluence's words.
"""

import asyncio
import base64
import html
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final, Literal
from urllib.parse import quote

import httpx

from platform_api.jira_format import json_list, json_object
from platform_api.orchestration.dispatch import Identity, identity_of
from platform_api.orchestration.n8n_calls import (
    CONFLUENCE_PAGE,
    NodeOption,
    ReadFailed,
    ReadItems,
    ReadRefused,
    not_read,
    refuses,
)
from platform_api.request_cause import OutsideClient
from platform_api.settings import ConfluencePage, ConfluenceSettings

log = logging.getLogger(__name__)

type Sleep = Callable[[float], Awaitable[None]]
type ConfluenceReach = Literal["working", "token_refused", "not_answering"]

TIMEOUT_SECONDS: Final = 10.0
ATTEMPTS: Final = 3
WAIT_SECONDS: Final = 1.0
PAGE_LIMIT: Final = 1_000_000
"""The most of a page's storage format the platform reads, in characters."""
TEXT_LIMIT: Final = 8 * 1024
"""A page's text as a Read block gives it, at most the size of one agent input."""
_RETRY_STATUSES: Final = frozenset({429, 500, 502, 503, 504})
TOKEN_REFUSED: Final = (
    "Confluence refused the token. Replace the Confluence token (CONFLUENCE_API_TOKEN), then retry."
)
NOT_CONNECTED: Final = "Confluence is not connected. Ask whoever set up the platform to connect it."
NAME_IT_BY_ID: Final = (
    "Only a listed Confluence page can be named by its title. Name the page by its id, the "
    "number in its address."
)
PAGE_ID: Final = re.compile(r"[0-9]{1,20}")
LISTED: Final = 50
"""The most pages a pick list reads, those changed last first."""
LIST_QUERY: Final = "type = page order by lastmodified desc"


CHECK_SECONDS: Final = 3.0
"""The longest one live check call may take (ADR 0067)."""


@dataclass(frozen=True)
class PageFound:
    """The page exists for the key, which may update it or not."""

    may_update: bool


@dataclass(frozen=True)
class SpaceFound:
    """The space exists for the key. Whether it may add pages there isn't asked."""


@dataclass(frozen=True)
class SpaceNotAsked:
    """A Data Center space named by a number, which its REST API can't look up."""


@dataclass(frozen=True)
class ConfluenceGone:
    """Confluence can't find the page or the space for this key (400, 404 or 410)."""

    status: int


@dataclass(frozen=True)
class ConfluenceKeyRefused:
    """Confluence refused the key (401)."""


@dataclass(frozen=True)
class ConfluenceForbidden:
    """Confluence answered 403: the key may not see it."""


@dataclass(frozen=True)
class ConfluenceNoAnswer:
    """No answer that can be read in time: a timeout, no connection, a 429, a 5xx, or an answer
    that isn't the page or the space."""

    status: int | None = None


type PageAccess = (
    PageFound | ConfluenceGone | ConfluenceKeyRefused | ConfluenceForbidden | ConfluenceNoAnswer
)
type SpaceAccess = (
    SpaceFound
    | SpaceNotAsked
    | ConfluenceGone
    | ConfluenceKeyRefused
    | ConfluenceForbidden
    | ConfluenceNoAnswer
)


class ConfluenceError(Exception):
    """What went wrong, in plain words that never quote the address or the key."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ConfluenceRefused(ConfluenceError):
    """Confluence said no. Asking again is refused the same way until someone fixes the
    connection or the page, so this is not an outage."""


class ConfluenceUnavailable(ConfluenceError):
    """Confluence could not be reached, or was busy or down. Asking again later may work."""


class ConfluenceUnreached(ConfluenceUnavailable):
    """No answer came from Confluence at all."""


@dataclass(frozen=True)
class PageRead:
    id: str
    title: str
    version: int
    url: str
    storage: str
    """The page's body in Confluence's storage format, its own HTML."""

    @property
    def text(self) -> str:
        return page_text(self.storage)


_TIME: Final = re.compile(r'<time[^>]*datetime="([^"]+)"[^>]*>', re.IGNORECASE)
_ROW: Final = re.compile(r"<tr[^>]*>([\s\S]*?)</tr\s*>", re.IGNORECASE)
_CELL: Final = re.compile(r"<t[hd][^>]*>([\s\S]*?)</t[hd]\s*>", re.IGNORECASE)
_LINE_END: Final = re.compile(r"<br\s*/?>|</(?:p|h[1-6]|li|div)\s*>", re.IGNORECASE)
_TAG: Final = re.compile(r"<[^>]+>")
_SPACES: Final = re.compile(r"[^\S\n]+")


def _row_line(row: re.Match[str]) -> str:
    """A table row on a line of its own, with its cells split by |, whatever a cell holds."""
    cells = (_SPACES.sub(" ", _TAG.sub(" ", cell[1])).strip() for cell in _CELL.finditer(row[1]))
    return "\n" + " | ".join(cells) + "\n"


def page_text(storage: str) -> str:
    """A page as plain lines: a table row on one line with its cells split by |, and a date
    macro as its date."""
    rows = _ROW.sub(_row_line, _TIME.sub(r" \1 ", storage))
    plain = html.unescape(_TAG.sub(" ", _LINE_END.sub("\n", rows)))
    lines = (_SPACES.sub(" ", line).strip() for line in plain.splitlines())
    return "\n".join(line for line in lines if line)


def auth_header(settings: ConfluenceSettings) -> str:
    """Atlassian Cloud signs in with an email and an API token, Data Center with a personal
    access token alone."""
    token = settings.token or ""
    if settings.email is None:
        return f"Bearer {token}"
    return "Basic " + base64.b64encode(f"{settings.email}:{token}".encode()).decode()


def confluence_identity(settings: ConfluenceSettings) -> Identity:
    return identity_of(
        "confluence", settings.base_url or "", settings.email or "", settings.token or ""
    )


def _status_failure(status: int, doing: str) -> ConfluenceError:
    """A 403 on a page is the page, which the key may not read, not the key itself."""
    if status == 401:
        return ConfluenceRefused(TOKEN_REFUSED, status)
    if 400 <= status < 500 and status != 429:
        return ConfluenceRefused(f"Confluence refused to {doing}.", status)
    return ConfluenceUnavailable(f"Confluence could not {doing}.", status)


class ConfluenceRest:
    """Confluence's REST API under the wiki's address, such as https://site.atlassian.net/wiki."""

    def __init__(
        self,
        base_url: str,
        auth: str,
        client: httpx.AsyncClient,
        sleep: Sleep = asyncio.sleep,
        *,
        cloud: bool = False,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": auth, "Accept": "application/json"}
        self._client = client
        self._sleep = sleep
        self.cloud = cloud
        """Atlassian Cloud, which the live check asks through REST v2, or Data Center."""

    async def check(self) -> ConfluenceReach:
        """Asks Confluence who the key is, once and with no retry. It reads no page."""
        try:
            response = await self._client.get(
                f"{self._base}/rest/api/user/current",
                headers=self._headers,
                follow_redirects=False,
            )
        except httpx.HTTPError, httpx.InvalidURL:
            return "not_answering"
        if response.status_code in {401, 403}:
            return "token_refused"
        if response.status_code != 200:
            return "not_answering"
        # Confluence answers a key it does not take as the anonymous user.
        match _body(response).get("type"):
            case "known":
                return "working"
            case "anonymous":
                return "token_refused"
            case _:
                return "not_answering"

    async def read_page(self, page_id: str) -> PageRead | None:
        """The page with its body and version, or None when Confluence has no such page."""
        response = await self._get(
            f"/rest/api/content/{quote(page_id, safe='')}", {"expand": "body.storage,version"}
        )
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise _status_failure(response.status_code, "read the page")
        body = _body(response)
        version = json_object(body.get("version")).get("number")
        storage = json_object(json_object(body.get("body")).get("storage")).get("value")
        title = body.get("title")
        if not (isinstance(title, str) and isinstance(version, int) and isinstance(storage, str)):
            raise ConfluenceUnavailable("Confluence gave a page that could not be read.")
        if len(storage) > PAGE_LIMIT:
            raise ConfluenceRefused("The page is larger than 1 MB, so it was not read.")
        url = f"{self._base}/pages/viewpage.action?pageId={quote(page_id, safe='')}"
        return PageRead(page_id, title, version, url, storage)

    async def pages(self) -> list[NodeOption]:
        """The pages the key can see, changed last first, by id and title. It reads no page's
        text."""
        response = await self._get(
            "/rest/api/content/search", {"cql": LIST_QUERY, "limit": str(LISTED)}
        )
        if response.status_code != 200:
            raise _status_failure(response.status_code, "list the pages")
        found = [json_object(r) for r in json_list(_body(response).get("results"))]
        return [
            NodeOption(page_id, title)
            for page in found[:LISTED]
            if isinstance(page_id := page.get("id"), str)
            and PAGE_ID.fullmatch(page_id)
            and isinstance(title := page.get("title"), str)
        ]

    async def page_access(self, page_id: str, *, timeout: float = CHECK_SECONDS) -> PageAccess:
        """Whether the page exists for the key, and whether the key may update it."""
        quoted = quote(page_id, safe="")
        if self.cloud:
            path, params = f"/api/v2/pages/{quoted}", {"include-operations": "true"}
        else:
            path, params = f"/rest/api/content/{quoted}", {"expand": "operations"}
        answer = await self._check_call(path, params, timeout)
        if not isinstance(answer, dict):
            return answer
        listed = answer.get("operations")
        if self.cloud:
            listed = json_object(listed).get("results")
        operations = (json_object(op) for op in json_list(listed))
        return PageFound(any(op.get("operation") == "update" for op in operations))

    async def space_access(self, space: str, *, timeout: float = CHECK_SECONDS) -> SpaceAccess:
        """Whether the space, by its id or its key, exists for the key."""
        quoted = quote(space, safe="")
        by_id = PAGE_ID.fullmatch(space) is not None
        if self.cloud and by_id:
            answer = await self._check_call(f"/api/v2/spaces/{quoted}", {}, timeout)
        elif self.cloud:
            answer = await self._check_call("/api/v2/spaces", {"keys": space}, timeout)
            if isinstance(answer, dict) and not json_list(answer.get("results")):
                return ConfluenceGone(404)
        elif by_id:
            return SpaceNotAsked()
        else:
            answer = await self._check_call(f"/rest/api/space/{quoted}", {}, timeout)
        return answer if not isinstance(answer, dict) else SpaceFound()

    async def _check_call(
        self, path: str, params: dict[str, str], timeout: float
    ) -> (
        dict[str, object]
        | ConfluenceGone
        | ConfluenceKeyRefused
        | ConfluenceForbidden
        | ConfluenceNoAnswer
    ):
        """One read for the live check: one try, no wait, at most `timeout` seconds."""
        try:
            async with asyncio.timeout(timeout):
                response = await self._client.get(
                    f"{self._base}{path}",
                    params=params,
                    headers=self._headers,
                    follow_redirects=False,
                    timeout=timeout,
                )
        except TimeoutError, httpx.HTTPError, httpx.InvalidURL:
            return ConfluenceNoAnswer()
        status = response.status_code
        if status == 200:
            try:
                body: object = response.json()
            except ValueError:
                return ConfluenceNoAnswer(status)
            answer = json_object(body)
            return dict(answer) if isinstance(body, dict) else ConfluenceNoAnswer(200)
        if status == 401:
            return ConfluenceKeyRefused()
        if status == 403:
            return ConfluenceForbidden()
        if status in {400, 404, 410}:
            return ConfluenceGone(status)
        return ConfluenceNoAnswer(status)

    async def _get(self, path: str, params: dict[str, str]) -> httpx.Response:
        """A read, so a busy or failing Confluence is tried again, three times at most."""
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = await self._client.get(
                    f"{self._base}{path}",
                    params=params,
                    headers=self._headers,
                    follow_redirects=False,
                )
            except httpx.HTTPError as error:
                if attempt == ATTEMPTS:
                    raise ConfluenceUnreached(
                        f"Confluence could not be reached: {type(error).__name__}."
                    ) from error
            else:
                if response.status_code not in _RETRY_STATUSES or attempt == ATTEMPTS:
                    return response
            await self._sleep(WAIT_SECONDS)
        raise AssertionError("the last attempt returns or raises")


def _body(response: httpx.Response) -> dict[str, object]:
    try:
        return dict(json_object(response.json()))
    except ValueError:
        return {}


def _named(text: str) -> str:
    return " ".join(text.split()).casefold()


class ConfluencePages:
    """The listed pages, and the one way to read a page. While Confluence is not connected it
    lists no page and reads none.

    It is also where a Read block reads a Confluence page. The editor offers the listed pages,
    and a run reads any page its block names by id (DG13)."""

    def __init__(
        self,
        listed: Sequence[ConfluencePage],
        rest: ConfluenceRest | None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._listed = tuple(listed) if rest is not None else ()
        self._rest = rest
        self._client = client

    @property
    def connected(self) -> bool:
        return self._rest is not None

    @property
    def rest(self) -> ConfluenceRest | None:
        """The adapter while Confluence is set up, for the live check's reads."""
        return self._rest

    def find(self, named: str) -> str | None:
        """The id of the page named: a listed page by its id or its title, in any case and
        spacing, or any page by its id. None for a title nobody listed."""
        wanted = _named(named)
        listed = next((page for page in self._listed if page.id == named), None) or next(
            (page for page in self._listed if _named(page.title) == wanted), None
        )
        if listed is not None:
            return listed.id
        return named if PAGE_ID.fullmatch(named) else None

    async def check(self) -> ConfluenceReach:
        return "not_answering" if self._rest is None else await self._rest.check()

    async def read_page(self, page_id: str) -> PageRead | None:
        if self._rest is None:
            raise ConfluenceRefused(NOT_CONNECTED)
        return await self._rest.read_page(page_id)

    async def reached(self) -> list[NodeOption]:
        """Every page Confluence's key can see, for a pick list."""
        if self._rest is None:
            raise ConfluenceRefused(NOT_CONNECTED)
        return await self._rest.pages()

    async def places(self, source: str) -> Sequence[NodeOption]:
        if source != CONFLUENCE_PAGE:
            return []
        return [NodeOption(page.id, page.title) for page in self._listed]

    async def read(
        self, source: str, place: str, query: str | None
    ) -> ReadItems | ReadFailed | ReadRefused:
        page_id = self.find(place) if source == CONFLUENCE_PAGE else None
        if page_id is None:
            return ReadRefused(NAME_IT_BY_ID)
        try:
            read = await self.read_page(page_id)
        except ConfluenceError as error:
            if refuses(error.status):
                return ReadRefused(str(error))
            log.warning("Confluence did not answer a Read block for page %s: %s", page_id, error)
            said = None if isinstance(error, ConfluenceUnreached) else str(error)
            return not_read("Confluence", error.status, said)
        if read is None:
            return ReadRefused(f"Confluence has no page {page_id} now.")
        return [
            {
                "kind": "page",
                "id": read.id,
                "title": read.title,
                "version": read.version,
                "url": read.url,
                "text": read.text[:TEXT_LIMIT],
            }
        ]

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()


def confluence_pages(settings: ConfluenceSettings) -> ConfluencePages:
    """The pages, with an adapter of their own while Confluence is set up."""
    if settings.base_url is None:
        return ConfluencePages((), None)
    client = OutsideClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)
    cloud = settings.email is not None
    rest = ConfluenceRest(settings.base_url, auth_header(settings), client, cloud=cloud)
    return ConfluencePages(settings.pages, rest, client)
