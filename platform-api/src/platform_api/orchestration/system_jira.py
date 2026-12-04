"""Jira, as the platform's own blocks read it: with Jira's System key, read at each call (DG13).

Our Read block's Jira tickets and the agents' Jira reads call Jira through this adapter. Each call
reads the key Jira has on Settings, Systems now (keys_in_use), so it reads at the address and as
the account that row names: the place a deploy record names for Jira, and the place n8n's Jira
key reaches. That key is a read identity: N8N_KEY_JIRA_, the practice Jira's browse-only account,
or an Operator's key. An Operator's key is called through the vetted transport, so a name that
answers with one of the platform's own addresses later reaches nothing
(platform_addresses.VettedTransport).

Approved changes never go through here. They go through the write connector, which holds the
JIRA_ writer account, and the record names where they go apart (deploys.APPROVED_JIRA). With no
Jira key at all, reads stay in platform-api as that writer account, as they did before DG13, and
the record names that account for Jira too (wiring.deploy_systems)."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

import httpx

from platform_api.orchestration.jira import (
    IssueSearch,
    JiraFlavor,
    JiraIssue,
    JiraProject,
    JiraUnavailable,
    SearchResult,
)
from platform_api.orchestration.jira_rest import JiraAuth, JiraReach, JiraRestAdapter
from platform_api.orchestration.keys_in_use import KeyInUse, KeysNow, KeyUnusable

CANT_READ: Final = "Jira's key on Settings, Systems can't be read with now. Add it again there."
CLOUD: Final = "jiraSoftwareCloudApi"
DATA_CENTER: Final = "jiraSoftwareServerPatApi"
FLAVOR_OF: Final[Mapping[str, JiraFlavor]] = {CLOUD: "cloud", DATA_CENTER: "datacenter"}
"""The n8n credential types a Jira key may be, and the REST API each speaks."""


@dataclass(frozen=True)
class SettingsJira:
    """What the platform's settings say of whichever Jira our blocks read."""

    issue_type: str
    address: str
    """The Jira the settings name: JIRA_BASE_URL's, or the practice Jira's."""
    browse_url: str
    """Where people open a ticket of that Jira, with {key} in it."""


class SystemJira:
    def __init__(
        self,
        keys: KeysNow,
        settings: SettingsJira,
        client: httpx.AsyncClient,
        vetted: httpx.AsyncClient,
        writer: JiraRestAdapter,
    ) -> None:
        self._keys = keys
        self._settings = settings
        self._client = client
        """For a key at an address the platform team chose: a key from the platform's settings,
        or an Operator's at the Jira the settings name, such as the practice Jira."""
        self._vetted = vetted
        """For an Operator's key (platform_addresses.VettedTransport)."""
        self._writer = writer
        """The write connector's own adapter, read with only while Jira has no key."""
        self._last: tuple[str, JiraRestAdapter] = ("", writer)
        """The last key read, by a digest of it, so an unchanged key keeps its adapter, which
        remembers who it signs in as."""

    async def now(self) -> JiraRestAdapter:
        """The adapter for Jira's key now. A key the platform can't use reads nothing, since its
        row still names Jira's place on the record: never the writer somewhere else."""
        key = await self.key_now()
        if key is None:
            return self._writer
        if isinstance(key, KeyUnusable) or key.kind not in FLAVOR_OF:
            raise JiraUnavailable(CANT_READ)
        digest = _digest(key)
        if digest != self._last[0]:
            chosen = key.from_settings or key.address == self._settings.address
            client = self._client if chosen else self._vetted
            self._last = (digest, reading(key, self._settings, client))
        return self._last[1]

    async def key_now(self) -> KeyInUse | KeyUnusable | None:
        return await self._keys.key_now("jira")

    def browse_url(self, key: str) -> str:
        return self._last[1].browse_url(key)

    async def check(self) -> JiraReach:
        try:
            jira = await self.now()
        except JiraUnavailable:
            return "not_answering"
        return await jira.check()

    async def get_issue(self, key: str) -> JiraIssue | None:
        return await (await self.now()).get_issue(key)

    async def search(self, query: IssueSearch) -> SearchResult:
        return await (await self.now()).search(query)

    async def jql(self, jql: str, limit: int) -> SearchResult:
        return await (await self.now()).jql(jql, limit)

    async def projects(self) -> list[JiraProject]:
        return await (await self.now()).projects()

    async def whoami(self) -> str:
        return await (await self.now()).whoami()

    async def close(self) -> None:
        await self._client.aclose()
        await self._vetted.aclose()


def reading(key: KeyInUse, settings: SettingsJira, client: httpx.AsyncClient) -> JiraRestAdapter:
    """The adapter for one Jira key. A ticket of the Jira the settings name opens at the settings'
    browse address, and any other Jira's at its own address."""
    flavor = FLAVOR_OF[key.kind]
    if flavor == "cloud":
        auth = JiraAuth.basic(str(key.data.get("email") or ""), secret_of(key))
    else:
        auth = JiraAuth.bearer(secret_of(key))
    browse = settings.browse_url if key.address == settings.address else None
    return JiraRestAdapter(
        key.address, flavor, auth, client, issue_type=settings.issue_type, browse_url=browse
    )


def secret_of(key: KeyInUse) -> str:
    """The key's secret: a Cloud Jira's API token, or a Data Center Jira's personal token."""
    field = "apiToken" if FLAVOR_OF.get(key.kind) == "cloud" else "personalAccessToken"
    return str(key.data.get(field) or "")


def _digest(key: KeyInUse) -> str:
    body = json.dumps(
        [key.kind, key.address, key.from_settings, dict(key.data)], sort_keys=True, default=str
    )
    return hashlib.sha256(body.encode()).hexdigest()
