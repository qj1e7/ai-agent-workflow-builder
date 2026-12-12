"""What the team's keys on Settings, Systems reach, for a draft's questions, a pasted link and
the checks before deploy (DG14). Every call only reads, and an Operator's key is called only
through the vetted transport, as the readers below already do (DG13).

It joins the use case builder's ports to orchestration's readers, so it sits beside the wiring,
outside both contexts."""

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final
from urllib.parse import urlsplit

from platform_api.builder.checks_before_deploy import WAITS, SystemNow
from platform_api.builder.deploys import SystemPlace
from platform_api.builder.place_links import Found, LinkKind, Named, NotAdded, PlaceKind, Unreached
from platform_api.orchestration.confluence_rest import ConfluenceError, ConfluencePages
from platform_api.orchestration.jira import JiraError
from platform_api.orchestration.slack_channels import SlackChannels
from platform_api.orchestration.system_catalogue import CATALOGUE, NeedsSetup
from platform_api.orchestration.system_github import (
    GitHubNotRead,
    SystemGitHub,
    answered,
    is_repo,
    not_read_words,
)
from platform_api.orchestration.system_jira import SystemJira
from platform_api.orchestration.system_keys import SystemKeys

KEPT_FOR: Final = 30.0
"""How long a place found, or found missing, is kept, in seconds, so a card that refreshes
doesn't ask each system each time. A system that didn't answer is asked again at once."""
GITHUB_API: Final = "api.github.com"


@dataclass
class KeyPlaces:
    jira: SystemJira
    confluence: ConfluencePages
    github: SystemGitHub
    slack: SlackChannels
    systems: SystemKeys | None
    held: Callable[[], Awaitable[Mapping[str, SystemPlace]]]
    """Each system's address as the deploy record names it, keys from the settings included."""
    clock: Callable[[], float] = time.monotonic
    _lists: dict[LinkKind, tuple[float, tuple[Named, ...] | NotAdded]] = field(
        default_factory=dict[LinkKind, tuple[float, tuple[Named, ...] | NotAdded]]
    )
    _kept: dict[tuple[str, str], tuple[float, Found]] = field(
        default_factory=dict[tuple[str, str], tuple[float, Found]]
    )
    practice: Callable[[], Awaitable[frozenset[str] | None]] | None = field(
        default=None, kw_only=True
    )
    """The sandbox's practice hosts, from its gateway. None with no sandbox, so there are none."""

    async def practice_hosts(self) -> frozenset[str] | None:
        return frozenset() if self.practice is None else await self.practice()

    async def host(self, kind: LinkKind) -> str | None:
        name = {"jira_project": "Jira", "confluence_page": "Confluence", "repository": "GitHub"}
        place = (await self.held()).get(name[kind])
        if kind == "repository" and (place is None or place.address is None):
            return "github.com"
        if place is None or place.address is None:
            return None
        host = (urlsplit(place.address).hostname or "").lower()
        return "github.com" if host == GITHUB_API else host or None

    async def listed(self, kind: LinkKind) -> Sequence[Named] | Unreached | NotAdded:
        now = self.clock()
        kept = self._lists.get(kind)
        if kept is not None and now - kept[0] < KEPT_FOR:
            return kept[1]
        found = await self._list(kind)
        if not isinstance(found, Unreached):
            self._lists[kind] = (now, found)
        return found

    async def _list(self, kind: LinkKind) -> tuple[Named, ...] | Unreached | NotAdded:
        match kind:
            case "jira_project":
                try:
                    projects = await self.jira.projects()
                except JiraError as error:
                    return Unreached(str(error))
                return tuple(Named(p.key, p.name) for p in projects)
            case "repository":
                answer = await self.github.repositories()
                if isinstance(answer, GitHubNotRead):
                    no_key = answer.failure == "no_key"
                    return NotAdded() if no_key else Unreached(not_read_words(answer))
                return tuple(Named(repo, repo) for repo in answer.repositories)
            case "confluence_page":
                if "Confluence" not in await self.held():
                    return NotAdded()
                try:
                    pages = await self.confluence.reached()
                except ConfluenceError as error:
                    return Unreached(str(error))
                return tuple(Named(page.id, page.name) for page in pages)

    async def find(self, kind: PlaceKind, value: str) -> Found:
        now = self.clock()
        kept = self._kept.get((kind, value))
        if kept is not None and now - kept[0] < KEPT_FOR:
            return kept[1]
        found = await self._look(kind, value)
        if not isinstance(found, Unreached):
            self._kept[(kind, value)] = (now, found)
        return found

    async def _look(self, kind: PlaceKind, value: str) -> Found:
        match kind:
            case "jira_project":
                projects = await self.listed("jira_project")
                if not isinstance(projects, Sequence):
                    return projects
                return next((p for p in projects if p.value == value), None)
            case "confluence_page":
                if "Confluence" not in await self.held():
                    return NotAdded()
                try:
                    page = await self.confluence.read_page(value)
                except ConfluenceError as error:
                    return Unreached(str(error))
                return None if page is None else Named(page.id, page.title)
            case "repository":
                answer = await self.github.repository(value, WAITS)
                if not isinstance(answer, GitHubNotRead):
                    return Named(value, answer.full_name if is_repo(answer.full_name) else value)
                match answer.failure:
                    case "not_found":
                        return None
                    case "no_key":
                        return NotAdded()
                    case _:
                        return Unreached(not_read_words(answer), answered(answer))
            case "channel":
                match await self.slack.added():
                    case "none":
                        return NotAdded()
                    case "unusable":
                        return Unreached("Slack’s key can’t be used to list its channels.")
                    case "usable":
                        pass
                listed = await self.slack.listed()
                if value in listed.channels:
                    return Named(value, value)
                return Unreached("Slack didn’t answer.") if listed.stale else None

    async def now(self) -> Mapping[str, SystemNow]:
        """Each system Settings, Systems offers, by the name the workflow report gives it, and
        each one the platform's settings hold a key for."""
        found: dict[str, SystemNow] = {
            system.said: SystemNow(
                "not_added", None if isinstance(system.setup, NeedsSetup) else system.id
            )
            for system in CATALOGUE.values()
        }
        rows = () if self.systems is None else (await self.systems.view()).added
        for row in rows:
            state = "not_working" if row.state == "not_working" else "working"
            found[row.system.said] = SystemNow(state, row.system.id)
        added = {row.system.said for row in rows}
        for name, place in (await self.held()).items():
            if place.address is not None and name not in added:
                found[name] = SystemNow("working", None)
        return found
