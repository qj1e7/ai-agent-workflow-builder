"""The Slack channels Slack's System key can post in (ADR 0051, section 5, and DG14). A drafted
workflow's channel question offers them, and a channel typed in the chat or in n8n counts only
when it is one of them, since a channel is never guessed.

The platform's key reads the list with its channels:read scope, which ADR 0045's check of what
the key may do allows. It asks for private channels too, which need groups:read, and when Slack
answers that the key lacks that scope it lists public channels only for the next hour, then asks
again, so a key later given that scope lists them without a restart. Only channels
Slack says the key is a member of are listed, as only those take its posts.

A list is kept for a minute, so a card that refreshes doesn't ask Slack each time. When Slack
doesn't answer, that is kept for half a minute, so a card read waits on Slack at most once in that
time, and the last list Slack gave is served, marked as possibly out of date. The key is read at
each list, so a key added or changed on Settings, Systems lists at once. The key's secret goes
only in the request's header, never in a log.

An Operator's key is called only through the vetted transport, so no address it holds sends the
list, or its token, to the platform's own services (DG13). No redirect is followed. A key of a
kind other than Slack's, or one the platform can't use, reads nothing."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal, cast

import httpx

from platform_api.orchestration.keys_in_use import KeyInUse, KeysNow

log = logging.getLogger(__name__)

KEPT_FOR: Final = timedelta(minutes=1)
FAILED_FOR: Final = timedelta(seconds=30)
PRIVATE_AGAIN: Final = timedelta(hours=1)
"""How long a key Slack refused private channels lists public ones only, before it asks again,
so a key later given groups:read lists them without a restart."""
WAITS: Final = 5.0
"""The longest a card read waits on Slack, in seconds."""
PAGES: Final = 5
"""At most this many pages of 200 channels."""
SLACK_KINDS: Final = frozenset({"slackApi"})
"""The n8n credential types whose token the list reads, as accessToken."""
WITH_PRIVATE: Final = "public_channel,private_channel"
PUBLIC_ONLY: Final = "public_channel"


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class ChannelList:
    channels: list[str]
    """Each channel as "#name", sorted."""
    as_of: datetime | None
    """When Slack gave this list. None when it never has."""
    stale: bool
    """Slack didn't answer the last time it was asked, so this is the last list it gave."""


class SlackListFailed(Exception):
    """Slack answered, but not with a list."""


class SlackChannels:
    def __init__(
        self,
        keys: KeysNow,
        client: httpx.AsyncClient,
        vetted: httpx.AsyncClient,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._keys = keys
        self._held: tuple[str, str] | None = None
        """The address and token the lists below came from."""
        self._client = client
        """For a key from the platform's settings, whose address the platform team chose."""
        self._vetted = vetted
        """For an Operator's key (platform_addresses.VettedTransport)."""
        self._clock = clock
        self._good: tuple[datetime, list[str]] | None = None
        self._failed_at: datetime | None = None
        self._public_since: datetime | None = None
        """When Slack last refused this key private channels."""

    async def visible(self) -> list[str]:
        """Each channel the key can post in, as "#name"; none at all when there is no key or
        Slack has never answered."""
        return (await self.listed()).channels

    async def key(self) -> KeyInUse | None:
        """Slack's System key, or None while it has none the platform can use."""
        key = await self._keys.key_now("slack")
        if not isinstance(key, KeyInUse) or key.kind not in SLACK_KINDS:
            return None
        return key if key.data.get("accessToken") else None

    async def added(self) -> Literal["usable", "none", "unusable"]:
        """Whether Slack has a key at all, and whether the platform can list with it."""
        if await self._keys.key_now("slack") is None:
            return "none"
        return "usable" if await self.key() is not None else "unusable"

    async def listed(self) -> ChannelList:
        key = await self.key()
        if key is None:
            return ChannelList([], None, False)
        held = (key.address, str(key.data.get("accessToken", "")))
        if held != self._held:
            self._held, self._good, self._failed_at, self._public_since = held, None, None, None
        now = self._clock()
        if self._good is not None and now - self._good[0] < KEPT_FOR:
            return ChannelList(list(self._good[1]), self._good[0], False)
        if self._failed_at is not None and now - self._failed_at < FAILED_FOR:
            return self._last(stale=True)
        try:
            channels = await self._list(key, now)
        except (httpx.HTTPError, SlackListFailed, ValueError) as error:
            log.warning("Slack did not list its channels: %s", type(error).__name__)
            self._failed_at = now
            return self._last(stale=True)
        self._good, self._failed_at = (now, channels), None
        return ChannelList(list(channels), now, False)

    def _last(self, stale: bool) -> ChannelList:
        if self._good is None:
            return ChannelList([], None, stale)
        return ChannelList(list(self._good[1]), self._good[0], stale)

    async def _list(self, key: KeyInUse, now: datetime) -> list[str]:
        http = self._client if key.from_settings else self._vetted
        public = self._public_since is not None and now - self._public_since < PRIVATE_AGAIN
        try:
            return await self._pages(http, key, PUBLIC_ONLY if public else WITH_PRIVATE)
        except SlackListFailed as refused:
            if not public and str(refused) == "missing_scope":
                self._public_since = now
                return await self._pages(http, key, PUBLIC_ONLY)
            raise

    async def _pages(self, http: httpx.AsyncClient, key: KeyInUse, types: str) -> list[str]:
        names: set[str] = set()
        cursor = ""
        for _ in range(PAGES):
            response = await http.get(
                f"{key.address.rstrip('/')}/conversations.list",
                params={
                    "types": types,
                    "exclude_archived": "true",
                    "limit": "200",
                    **({"cursor": cursor} if cursor else {}),
                },
                headers={"Authorization": f"Bearer {key.data['accessToken']}"},
                timeout=WAITS,
                follow_redirects=False,
            )
            response.raise_for_status()
            answer = cast(dict[str, Any], response.json())
            if answer.get("ok") is not True:
                raise SlackListFailed(str(answer.get("error", "not_ok")))
            for channel in cast(list[dict[str, Any]], answer.get("channels") or []):
                if channel.get("is_member") is True and channel.get("name"):
                    names.add(f"#{channel['name']}")
            meta = cast(dict[str, Any], answer.get("response_metadata") or {})
            cursor = str(meta.get("next_cursor") or "")
            if not cursor:
                break
        return sorted(names)
