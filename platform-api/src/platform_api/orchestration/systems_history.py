"""Each line the settings history keeps about a system's key or the team's Teams posts. One table
holds its words, which both write the line and read it back for a stopped run's page (#516), so a
line with new words can't pass unread. A line never holds a key or a flow's address."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from string import Formatter
from typing import Final, Literal, Self

from platform_api.orchestration.system_catalogue import CATALOGUE, CONFLUENCE_CLOUD

type PostsKind = Literal["approvals", "tell", "requests"]
LABELS: Final[Mapping[PostsKind, str]] = {
    "approvals": "approval requests",
    "tell": "Tell posts",
    "requests": "team requests",
}


class LineKind(Enum):
    KEY_ADDED = "{system} was added at {now}."
    KEY_RENEWED = "{system}’s key was renewed. Before: {was}. Now: {now}."
    SIGN_IN_ADDED = "{system} was connected at {now}{access}."
    SIGN_IN_RENEWED = "{system}’s sign-in was renewed. Before: {was}{had}. Now: {now}{access}."
    SIGN_IN_REFUSED = "{system}’s sign-in at {now}, {way}, wasn’t accepted. Nothing changed."
    SIGN_IN_ENDED = "{system} no longer accepts the sign-in at {now}, {way}."
    SIGN_IN_APP_SET_UP = "{system}’s sign-in app was set up."
    SIGN_IN_APP_CHANGED = "{system}’s sign-in app was changed."
    KEY_GIVEN = "{system}’s key was added in the platform’s settings."
    KEY_RENEWED_IN_SETTINGS = "{system}’s key was renewed in the platform’s settings."
    KEY_REMOVED = "{system}’s key was removed from the platform’s settings."
    KEY_REMOVED_BY_ADMIN = "{system}’s key was removed. It was at {was}.{then}"
    KEY_UNSURE = (
        "{system}’s key was made again. We can’t tell if the platform’s settings renewed it."
    )
    FLOW_CONNECTED = "{who} connected {posts} through flow …{end}{where}."
    FLOW_CHANGED = "{who} changed {posts} from {was} to …{end}.{effect}"
    FLOW_RENEWED = "{who} renewed the address of flow …{end}."
    FLOW_DISCONNECTED = "{who} disconnected {posts}."
    CHANNEL_RENAMED = "{who} changed the channel name of {posts} to {channel}."
    EMAILS_CHANGED = "{who} changed the email list. {emails}"


@dataclass(frozen=True)
class SystemsLine:
    kind: LineKind
    said: Mapping[str, str]
    """What fills each field of the kind's words."""

    @property
    def words(self) -> str:
        return self.kind.value.format_map(self.said)


def systems_line(kind: LineKind, **said: str) -> SystemsLine:
    return SystemsLine(kind, said)


def signed_in_to(way: str, can: str) -> str:
    """The way a sign-in connects and what it may do, for the `had` and `access` of its lines."""
    return f", {way} that can {can}"


def read_systems_line(words: str) -> SystemsLine | None:
    """None for words no kind of line has now."""
    for kind, pattern in _PATTERNS.items():
        if (found := pattern.fullmatch(words)) is not None:
            return SystemsLine(kind, found.groupdict())
    return None


def _one_of(names: Iterable[str]) -> str:
    return "|".join(re.escape(name) for name in names)


SETTINGS_KEY_AGAIN: Final = " The platform’s settings’ key is used again."
_WAY: Final = "with a (?:service account|person’s sign-in)"
_FIELDS: Final[Mapping[str, str]] = {
    "system": _one_of(system.name for system in CATALOGUE.values()),
    "posts": _one_of(LABELS.values()),
    "where": "(?:, in .+)?",
    "effect": "(?: .+)?",
    "way": _WAY,
    "access": f", {_WAY} that can .+",
    "then": f"(?:{re.escape(SETTINGS_KEY_AGAIN)})?",
    "had": f"(?:, {_WAY} that can .+?)?",
}


def _pattern(kind: LineKind) -> re.Pattern[str]:
    parts = (
        re.escape(words) + (f"(?P<{field}>{_FIELDS.get(field, '.+?')})" if field else "")
        for words, field, _, _ in Formatter().parse(kind.value)
    )
    return re.compile("".join(parts), re.DOTALL)


_PATTERNS: Final = {kind: _pattern(kind) for kind in LineKind}

_NO_ADDRESS: Final = "no address set"
_AS: Final = ", as "
_NAMED: Final = re.compile(r"(?P<name>.+) \((?:user key|account ID) (?P<id>[^()]+)\)", re.DOTALL)
"""An account the system names by an id, with the name people know it by."""


@dataclass(frozen=True)
class PointsTo:
    """Where a connection points and as whom. For Teams posts, the address is the end of the
    flow's id. With no address, nothing says where."""

    address: str | None
    account: str | None = None
    account_name: str | None = field(default=None, compare=False)
    """What people call the account, where `account` is only its id. A new name moves nothing."""

    @property
    def words(self) -> str:
        where = self.address or _NO_ADDRESS
        if self.account is None:
            return where
        if self.account_name is None:
            return f"{where}{_AS}{self.account}"
        # A server a company hosts names a user by a key. Each place that signs in names an
        # account, at a site of its provider's or a directory, which is no web address.
        signs_in = where.endswith(f".{CONFLUENCE_CLOUD.at}") or "://" not in where
        id_is = "account ID" if signs_in else "user key"
        return f"{where}{_AS}{self.account_name} ({id_is} {self.account})"

    @classmethod
    def read(cls, words: str) -> Self:
        where, as_, account = words.partition(_AS)
        address = None if where == _NO_ADDRESS else where
        if (named := _NAMED.fullmatch(account)) is not None:
            return cls(address, named["id"], named["name"])
        return cls(address, account if as_ else None)
