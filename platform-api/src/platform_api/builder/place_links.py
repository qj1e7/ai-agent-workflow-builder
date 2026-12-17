"""Paste a link (DG14): a link a person pastes for a place question becomes the place it names,
by the name the system holds for it, or is refused in words.

A link is read by code, never a model. It must point at the system the team's key reaches, so a
link to another Jira site names nothing here. What it names is then looked up through that key,
read only: a project, a page or a repository the system doesn't hold is refused.

Pure, but for the Reach port the platform fills in."""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol
from urllib.parse import parse_qs, urlsplit

type LinkKind = Literal["jira_project", "confluence_page", "repository"]
type PlaceKind = LinkKind | Literal["channel"]

SYSTEM_OF: Final[Mapping[PlaceKind, str]] = {
    "jira_project": "Jira",
    "confluence_page": "Confluence",
    "repository": "GitHub",
    "channel": "Slack",
}
"""The system that holds each kind of place, by the name the workflow report gives it."""
NOUN: Final[Mapping[PlaceKind, str]] = {
    "jira_project": "Jira project",
    "confluence_page": "Confluence page",
    "repository": "GitHub repository",
    "channel": "Slack channel",
}
LINKED: Final[frozenset[str]] = frozenset({"jira_project", "confluence_page", "repository"})
"""The kinds a link can name. A Slack link holds an id, not a name, so it is left out."""

_JIRA: Final = re.compile(r"/(?:projects|browse)/([A-Z][A-Z0-9_]{1,9})(?:-\d+)?(?:[/?#]|$)")
_PAGE: Final = re.compile(r"/pages/(?:viewpage\.action)?(\d{1,20})?(?:[/?#]|$)")
_REPO: Final = re.compile(
    r"^/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100}?)(?:\.git)?(?:/|$)"
)
LINK_LIMIT: Final = 2000


@dataclass(frozen=True)
class Named:
    value: str
    """As the platform writes it: a project's key, a page's id, owner/name, or "#channel"."""
    name: str
    """As the system names it: Operations, Release notes."""


@dataclass(frozen=True)
class Unreached:
    """The system didn't answer, or refused the key, so nothing was looked up."""

    words: str
    answered: bool = False
    """The system did answer, or was never asked, and `words` say which, so it is never said not
    to have answered."""


@dataclass(frozen=True)
class NotAdded:
    """The platform holds no key it can read the system with."""


type Found = Named | None | Unreached | NotAdded
"""None when the system answered and holds no such place."""


class Reach(Protocol):
    """What the team's key on Settings, Systems reaches, read only, through the vetted transport
    for an Operator's key (DG13)."""

    async def host(self, kind: LinkKind) -> str | None:
        """The host a link must name, as the system's key reaches it. None when there is none."""
        ...

    async def find(self, kind: PlaceKind, value: str) -> Found: ...

    async def listed(self, kind: LinkKind) -> Sequence[Named] | Unreached | NotAdded:
        """Every place of the kind the system's key can see, for a pick list: Jira's projects,
        GitHub's repositories or Confluence's pages."""
        ...


def ours_first(
    ours: Iterable[Named], listed: Sequence[Named] | Unreached | NotAdded
) -> tuple[tuple[Named, ...], str | None]:
    """A pick list: the team's own places first, then each other one the system's key can see,
    each by the system's own name when it gives one, and why some may be missing. A system
    nobody added gives only the team's own, with no words. One that didn't answer gives them
    with its own words."""
    mine = {named.value: named for named in ours}
    match listed:
        case Unreached(words):
            return tuple(mine.values()), words
        case NotAdded():
            return tuple(mine.values()), None
        case _:
            reached = {named.value: named for named in listed}
            return tuple({**mine, **reached}.values()), None


@dataclass(frozen=True)
class FromLink:
    value: str
    host: str


def read_link(kind: LinkKind, link: str) -> FromLink | None:
    """The place a link names, and the host it names it on. None when it names no place of the
    kind, as a board's link with no project in it."""
    parts = urlsplit(link.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.lower()
    match kind:
        case "jira_project":
            found = _JIRA.search(parts.path)
            return None if found is None else FromLink(found.group(1), host)
        case "confluence_page":
            found = _PAGE.search(parts.path)
            page = found.group(1) if found is not None else None
            page = page or next(iter(parse_qs(parts.query).get("pageId", [])), None)
            return FromLink(page, host) if page is not None and page.isdigit() else None
        case "repository":
            found = _REPO.match(parts.path)
            if found is None:
                return None
            return FromLink(f"{found.group(1)}/{found.group(2)}", host)


def not_named(kind: PlaceKind) -> str:
    return f"I couldn’t find a {NOUN[kind].lower()} in that link."


def other_site(kind: PlaceKind, host: str, ours: str) -> str:
    return f"That link is to {host}, not the team’s {SYSTEM_OF[kind]} at {ours}."


def no_such(kind: PlaceKind, value: str) -> str:
    return f"{SYSTEM_OF[kind]} has no {NOUN[kind].lower()} called {value}."


def no_key(kind: PlaceKind) -> str:
    return f"{SYSTEM_OF[kind]} isn’t added yet, so I can’t look up that link."


async def named_by(reach: Reach, kind: LinkKind, link: str) -> Named | str:
    """The place a pasted link names, as the system holds it, or why not in words."""
    read = read_link(kind, link)
    if read is None:
        return not_named(kind)
    ours = await reach.host(kind)
    if ours is None:
        return no_key(kind)
    if read.host != ours.lower():
        return other_site(kind, read.host, ours)
    match await reach.find(kind, read.value):
        case Named() as named:
            return named
        case Unreached(words):
            return words
        case NotAdded():
            return no_key(kind)
        case None:
            return no_such(kind, read.value)
