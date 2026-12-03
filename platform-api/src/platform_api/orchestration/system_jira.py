"""Jira, as the platform's own blocks call it: with Jira's System key, read at each call (DG13).

Our Read block's Jira tickets, Make the approved changes, the agents' Jira reads, the watchlist's
ticket checks and Home's Jira check all call Jira through this one adapter. Each call reads the key
Jira has on Settings, Systems now (keys_in_use), so it goes to the address and as the account that
row names: the place every deploy record names and the place n8n's Jira key reaches. An Operator's
key is called through the vetted transport, so a name that answers with one of the platform's own
addresses later reaches nothing (platform_addresses.VettedTransport).

A write takes the key once (`now`) and keeps it for the whole write, and the write connector
refuses it unless the key's site is the one the approved proposal names (ADR 0041), so a key
changed between the approval and the write never takes the write somewhere else."""

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final

import httpx

from platform_api.orchestration.jira import (
    PRACTICE_SITE,
    IssueSearch,
    JiraFlavor,
    JiraIssue,
    JiraProject,
    JiraUnavailable,
    NewIssue,
    SearchResult,
    Site,
    jira_site,
)
from platform_api.orchestration.jira_rest import JiraAuth, JiraReach, JiraRestAdapter
from platform_api.orchestration.keys_in_use import KeyInUse, KeysInUse

NO_KEY: Final = "Jira has no key on Settings, Systems that the platform can use now."
CLOUD: Final = "jiraSoftwareCloudApi"
DATA_CENTER: Final = "jiraSoftwareServerPatApi"
FLAVOR_OF: Final[Mapping[str, JiraFlavor]] = {CLOUD: "cloud", DATA_CENTER: "datacenter"}
"""The n8n credential types a Jira key may be, and the REST API each speaks."""


@dataclass(frozen=True)
class SettingsJira:
    """What the platform's settings say of whichever Jira our blocks call."""

    issue_type: str
    browse_url: str
    """Where people open a ticket of the Jira the settings name, with {key} in it."""
    practice: str | None
    """The practice Jira's address, while it is the one the settings name."""


@dataclass(frozen=True)
class JiraNow:
    """The Jira one call or one write uses: its adapter and its site, from one read of its key."""

    port: JiraRestAdapter
    site: Site


class SystemJira:
    def __init__(
        self,
        keys: KeysInUse,
        settings: SettingsJira,
        client: httpx.AsyncClient,
        vetted: httpx.AsyncClient,
        first: JiraNow,
    ) -> None:
        self._keys = keys
        self._settings = settings
        self._client = client
        """For a key from the platform's settings, whose address the platform team chose."""
        self._vetted = vetted
        """For an Operator's key (platform_addresses.VettedTransport)."""
        self._last: tuple[str, JiraNow] = ("", first)
        """The last key read, by a digest of it, so an unchanged key keeps its adapter, which
        remembers who it signs in as."""

    @property
    def site(self) -> Site:
        """The site of the key read last, for a proposal's target. A write checks the site of
        the key it uses (`at`)."""
        return self._last[1].site

    async def at(self) -> tuple[JiraRestAdapter, Site]:
        jira = await self.now()
        return jira.port, jira.site

    async def now(self) -> JiraNow:
        key = await self._keys.in_use("jira")
        if key is None or key.kind not in FLAVOR_OF:
            raise JiraUnavailable(NO_KEY)
        digest = _digest(key)
        if digest != self._last[0]:
            self._last = (digest, self._jira_of(key))
        return self._last[1]

    def _jira_of(self, key: KeyInUse) -> JiraNow:
        return jira_now(key, self._settings, self._client if key.from_settings else self._vetted)

    def browse_url(self, key: str) -> str:
        return self._last[1].port.browse_url(key)

    async def close(self) -> None:
        await self._client.aclose()
        await self._vetted.aclose()

    async def check(self) -> JiraReach:
        try:
            jira = await self.now()
        except JiraUnavailable:
            return "not_answering"
        return await jira.port.check()

    async def create_issue(self, issue: NewIssue) -> str:
        return await (await self.now()).port.create_issue(issue)

    async def get_issue(self, key: str) -> JiraIssue | None:
        return await (await self.now()).port.get_issue(key)

    async def search(self, query: IssueSearch) -> SearchResult:
        return await (await self.now()).port.search(query)

    async def jql(self, jql: str, limit: int) -> SearchResult:
        return await (await self.now()).port.jql(jql, limit)

    async def projects(self) -> list[JiraProject]:
        return await (await self.now()).port.projects()

    async def find_by_label(self, project: str, label: str) -> JiraIssue | None:
        return await (await self.now()).port.find_by_label(project, label)

    async def whoami(self) -> str:
        return await (await self.now()).port.whoami()

    async def done_tickets(self, keys: Collection[str]) -> Mapping[str, datetime]:
        return await (await self.now()).port.done_tickets(keys)

    async def move_to_done(self, key: str) -> None:
        await (await self.now()).port.move_to_done(key)


def jira_now(key: KeyInUse, settings: SettingsJira, client: httpx.AsyncClient) -> JiraNow:
    """The adapter and site for one Jira key. The settings' browse address goes with the key the
    settings give, and an Operator's Jira opens a ticket at its own address."""
    flavor = FLAVOR_OF[key.kind]
    if flavor == "cloud":
        auth = JiraAuth.basic(str(key.data.get("email") or ""), str(key.data.get("apiToken") or ""))
    else:
        auth = JiraAuth.bearer(str(key.data.get("personalAccessToken") or ""))
    browse = settings.browse_url if key.from_settings else None
    port = JiraRestAdapter(
        key.address, flavor, auth, client, issue_type=settings.issue_type, browse_url=browse
    )
    practice = key.from_settings and key.address == settings.practice
    return JiraNow(port, PRACTICE_SITE if practice else jira_site(key.address))


def _digest(key: KeyInUse) -> str:
    body = json.dumps(
        [key.kind, key.address, key.from_settings, dict(key.data)], sort_keys=True, default=str
    )
    return hashlib.sha256(body.encode()).hexdigest()
