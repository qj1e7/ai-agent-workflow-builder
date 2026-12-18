"""What the team's keys on Settings, Systems reach, for a draft's questions, a pasted link and
the checks before deploy (DG14). Every call only reads, and an Operator's key is called only
through the vetted transport, as the readers below already do (DG13). Whether each write still
fits is the live check's to say (ADR 0067, section 7), as the account that makes the write.

It joins the use case builder's ports to orchestration's readers, so it sits beside the wiring,
outside both contexts."""

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final
from urllib.parse import urlsplit

from platform_api.builder.checks_before_deploy import (
    WAITS,
    LiveLine,
    SystemNow,
    WriteChecks,
    WriteReading,
)
from platform_api.builder.deploys import SystemPlace
from platform_api.builder.place_links import (
    SYSTEM_OF,
    Found,
    LinkKind,
    Named,
    NotAdded,
    PlaceKind,
    Unreached,
)
from platform_api.orchestration.confluence_rest import ConfluenceError, ConfluencePages
from platform_api.orchestration.jira import JiraError
from platform_api.orchestration.live_check_lines import line_of, lines_json, write_lines
from platform_api.orchestration.live_checks import LiveChecks, outcome_of, said_before_deploy
from platform_api.orchestration.slack_channels import SlackChannels
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    NeedsSetup,
    OurForm,
    System,
    sign_in_of,
)
from platform_api.orchestration.system_github import (
    GitHubNotRead,
    SystemGitHub,
    answered,
    is_repo,
    not_read_words,
)
from platform_api.orchestration.system_jira import SystemJira
from platform_api.orchestration.system_keys import SystemKeys
from platform_api.orchestration.workflow_check import Unreadable


@dataclass(frozen=True)
class LiveWrites:
    """Checks before deploy's write lines, asked through the live check: our block's new tickets
    as the writer account, of the issue type the platform's settings name (JIRA_ISSUE_TYPE), and
    n8n's own blocks' writes with their system's key (ADR 0067, sections 2 and 7)."""

    live: LiveChecks
    issue_type: str

    def write_lines(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        """A document that isn't an n8n workflow's shape writes nothing the check can name, and
        the safety checker refuses it anyway."""
        try:
            return lines_json(write_lines(document, self.issue_type))
        except Unreadable:
            return []

    async def check_writes(
        self, lines: Sequence[LiveLine], *, fresh: bool = False
    ) -> tuple[WriteReading, ...]:
        checked = await self.live.check([line_of(line) for line in lines], fresh=fresh)
        return tuple(
            WriteReading(outcome_of(result), said_before_deploy(line, result), line.system)
            for line, result in checked.readings
        )


KEPT_FOR: Final = 30.0
"""How long a place found, or found missing, is kept, in seconds, so a card that refreshes
doesn't ask each system each time. A system that didn't answer is asked again at once."""
GITHUB_API: Final = "api.github.com"
APPROVED_ACCOUNT: Final = "the account that makes approved changes"
NO_KEY: Final = "no key"
type _ReadAt = tuple[str | None, str | None, int] | None
"""Where a system was read, and how many of its keys were removed by then, so a place one key saw
is never said to be there once that key is gone."""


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
    _lists: dict[LinkKind, tuple[float, _ReadAt, tuple[Named, ...] | NotAdded]] = field(
        default_factory=dict[LinkKind, tuple[float, _ReadAt, tuple[Named, ...] | NotAdded]]
    )
    _kept: dict[tuple[str, str], tuple[float, _ReadAt, Found]] = field(
        default_factory=dict[tuple[str, str], tuple[float, _ReadAt, Found]]
    )
    practice: Callable[[], Awaitable[frozenset[str] | None]] | None = field(
        default=None, kw_only=True
    )
    """The sandbox's practice hosts, from its gateway. None with no sandbox, so there are none."""
    writes: WriteChecks | None = field(default=None, kw_only=True)
    """Whether each write still fits (`LiveWrites`). None asks about no write."""

    async def practice_hosts(self) -> frozenset[str] | None:
        return frozenset() if self.practice is None else await self.practice()

    def write_lines(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [] if self.writes is None else self.writes.write_lines(document)

    async def check_writes(
        self, lines: Sequence[LiveLine], *, fresh: bool = False
    ) -> Sequence[WriteReading]:
        return () if self.writes is None else await self.writes.check_writes(lines, fresh=fresh)

    async def host(self, kind: LinkKind) -> str | None:
        address = await self._address(SYSTEM_OF[kind])
        if address is None:
            return "github.com" if kind == "repository" else None
        host = (urlsplit(address).hostname or "").lower()
        return "github.com" if host == GITHUB_API else host or None

    async def _address(self, said: str) -> str | None:
        """Where the platform reads the system. None when nothing connects it: a system nobody
        added may still be held, with no address, as one whose key was removed is (ADR 0080)."""
        place = (await self.held()).get(said)
        return None if place is None else place.address

    async def _read_at(self, kind: PlaceKind) -> _ReadAt:
        place = (await self.held()).get(SYSTEM_OF[kind])
        return None if place is None else (place.address, place.account, place.removals)

    async def listed(self, kind: LinkKind) -> Sequence[Named] | Unreached | NotAdded:
        now, at = self.clock(), await self._read_at(kind)
        kept = self._lists.get(kind)
        if kept is not None and now - kept[0] < KEPT_FOR and kept[1] == at:
            return kept[2]
        found = await self._list(kind)
        if not isinstance(found, Unreached):
            self._lists[kind] = (now, at, found)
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
                    if answer.failure == "no_key" and await self.github.key_now() is None:
                        return NotAdded()
                    return Unreached(not_read_words(answer))
                return tuple(Named(repo, repo) for repo in answer.repositories)
            case "confluence_page":
                if await self._address("Confluence") is None:
                    return NotAdded()
                try:
                    pages = await self.confluence.reached()
                except ConfluenceError as error:
                    return Unreached(str(error))
                return tuple(Named(page.id, page.name) for page in pages)

    async def find(self, kind: PlaceKind, value: str) -> Found:
        now, at = self.clock(), await self._read_at(kind)
        kept = self._kept.get((kind, value))
        if kept is not None and now - kept[0] < KEPT_FOR and kept[1] == at:
            return kept[2]
        found = await self._look(kind, value)
        if not isinstance(found, Unreached):
            self._kept[(kind, value)] = (now, at, found)
        return found

    async def _look(self, kind: PlaceKind, value: str) -> Found:
        match kind:
            case "jira_project":
                projects = await self.listed("jira_project")
                if not isinstance(projects, Sequence):
                    return projects
                return next((p for p in projects if p.value == value), None)
            case "confluence_page":
                if await self._address("Confluence") is None:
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
                "not_added",
                None if isinstance(system.setup, NeedsSetup) else system.id,
                None if sign_in_of(system) else _n8n_cant(system),
            )
            for system in CATALOGUE.values()
        }
        rows = () if self.systems is None else (await self.systems.view()).added
        for row in rows:
            state = "not_working" if row.state == "not_working" else "working"
            found[row.system.said] = SystemNow(
                state,
                row.system.id,
                _n8n_cant(row.system) if row.ours_only else None,
                row.site,
                row.hosted,
            )
        added = {row.system.said for row in rows}
        left = await self._reads_with_no_key_added()
        for name, place in (await self.held()).items():
            if place.address is None or name in added:
                continue
            if name in left:
                found[name] = replace(found[name], reads_with=left[name])
            else:
                found[name] = SystemNow("working", None)
        return found

    async def _reads_with_no_key_added(self) -> Mapping[str, str]:
        """What our own reads of Jira and of GitHub go on with while neither has a key (DG13):
        the write connector's account, and GitHub's public API. n8n has neither."""
        left: dict[str, str] = {}
        if await self.jira.key_now() is None:
            left["Jira"] = APPROVED_ACCOUNT
        if await self.github.key_now() is None:
            left["GitHub"] = NO_KEY
        return left


def _n8n_cant(system: System) -> str | None:
    return system.setup.n8n_cant if isinstance(system.setup, OurForm) else None
