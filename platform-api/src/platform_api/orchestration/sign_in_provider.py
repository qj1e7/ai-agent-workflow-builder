"""What every provider an Admin signs in at has in common (ADR 0071). A `Provider` says where its
pages are, what access to ask for, what its answers mean and how to test a sign-in there. `SignIns`
does the rest the same way for each of them, so there is one sign-in and not one per provider.

Only a provider's own fixed hosts are ever called. No words here quote an error or an answer,
except names the provider gave, each held to its own form."""

import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Final, Literal

from platform_api.orchestration.key_tests import LONGEST_NAME, Account, NotPassed, TryLater
from platform_api.orchestration.keys_in_use import TokenEnd
from platform_api.orchestration.system_catalogue import SystemId

log = logging.getLogger(__name__)

type ProviderId = Literal["atlassian", "microsoft"]

STAYS_SIGNED_IN: Final = "offline_access"
"""What each provider here calls the right to a refresh token. It opens nothing in a system."""
NAMES_SAID: Final = 3


@dataclass(frozen=True)
class Way:
    """How a sign-in connects, and the words its test says when it finds something wrong."""

    said: str
    """As the settings history names it (`systems_history`)."""
    access_missing: str
    ends_there: str
    """Where a person ends it at the provider, since nothing here can (ADR 0080)."""


@dataclass(frozen=True)
class ServiceAccount:
    client_id: str
    client_secret: str = field(repr=False)


@dataclass(frozen=True)
class PersonSignIn:
    """A person signed in, as a shared account should (ADR 0071, section 2)."""

    refresh_token: str = field(repr=False)
    may_change: bool = False
    """The Admin picked Read and change. A workflow may never do more than they picked."""
    answered: frozenset[str] = frozenset()
    """All the access the provider's last answer named, for showing only. The lent token carries
    it all, though no workflow may use more than the Admin picked."""


type Who = ServiceAccount | PersonSignIn


@dataclass(frozen=True)
class SignInApp:
    """The app an Admin registered at the provider (ADR 0071, section 3)."""

    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    ends: TokenEnd | None = None
    """When an Admin said its secret ends, at a provider whose secrets do."""


@dataclass(frozen=True)
class Token:
    access: str = field(repr=False)
    scopes: frozenset[str]
    """What the provider says it may do. Empty when the answer doesn't say."""
    got_at: datetime
    ends_at: datetime
    answered: frozenset[str] = field(default=frozenset(), compare=False)
    """`PersonSignIn.answered`, as it was when the platform got this token. A service account's
    isn't kept."""

    def lasts(self, now: datetime) -> bool:
        """Less than half its time is gone (ADR 0071, section 1, point 3)."""
        return self.ends_at - now > (self.ends_at - self.got_at) / 2


@dataclass(frozen=True)
class Found:
    """What the test of a sign-in found."""

    account: Account | None
    """None when the provider doesn't say whose sign-in it is."""
    scopes: frozenset[str]
    words: str
    site_id: str | None = None
    """The provider's own id of the site its API addresses name, at one that has sites."""


type Read = Callable[[str], Awaitable[tuple[int, object]]]
"""Reads a path at the provider's API host with the token under test."""


@dataclass(frozen=True)
class Provider(ABC):
    id: ProviderId
    name: str
    system: SystemId
    returns_to: str
    """The page of ours it sends people back to. Each provider has its own, so the answer of one
    can't be used as another's."""
    api: str
    """The one host a token is ever sent to, as an address."""
    reads: frozenset[str]
    """The access every sign-in needs (ADR 0071, section 6)."""
    changes: str
    """What Read and change adds. A person's sign-in asks for no other."""
    asks_there: Mapping[str, str]
    """What its sign-in page wants besides OAuth's own fields."""
    person: Way
    app_refused: str
    """No provider's words are another's, as an app set anew looks for the sign-ins its old secret
    stopped by them."""
    refusals: Mapping[str, str] = field(default_factory=dict[str, str])
    """How it refuses a sign-in with no person."""
    secret_ends: bool = False
    """An app's secret ends on a day there, so the form asks for it."""

    over: ClassVar[frozenset[str]] = frozenset({"invalid_grant"})
    """What it answers a refresh with once the sign-in is over. Any other refusal says the app's
    secret is wrong, and the sign-in works again once an Admin puts that right."""

    @abstractmethod
    def page(self, address: str) -> str:
        """Where a person signs in and agrees."""

    @abstractmethod
    def tokens(self, address: str) -> str:
        """Where a code or a refresh token is swapped."""

    @abstractmethod
    def body(self, asked: Mapping[str, str]) -> dict[str, Any]:
        """`asked` as the token address takes it, for httpx."""

    @abstractmethod
    def scopes_in(self, told: object) -> frozenset[str]:
        """The access named in an answer, without what only OAuth itself uses."""

    @abstractmethod
    async def tested(
        self, read: Read, token: Token, address: str, who: Who | None
    ) -> Found | NotPassed | TryLater:
        """Whether the token reads the system at `address`."""

    @abstractmethod
    def changes_in(self, scopes: Iterable[str]) -> frozenset[str]:
        """The access that does more than read."""

    @abstractmethod
    def can(self, scopes: Iterable[str]) -> str:
        """What a sign-in with this access may do, in plain words, for the settings history."""

    def asks(self, *, may_change: bool) -> frozenset[str]:
        return self.reads | {self.changes} if may_change else self.reads

    def way_of(self, who: Who | None) -> Way:
        return self.person

    def counted(self, who: Who | None, given: frozenset[str]) -> frozenset[str]:
        """The access of a sign-in the platform counts on: for a person's, only what the Admin
        picked, and for one with no person, all its provider gave."""
        if not isinstance(who, PersonSignIn):
            return given
        return given & self.asks(may_change=who.may_change)

    def may(self, scopes: frozenset[str], given: frozenset[str]) -> str:
        more = sorted(self.changes_in(given) - {self.changes}.intersection(scopes))
        words = f"Can {self.can(scopes)}."
        if more:
            unused = "" if self.changes_in(given) <= scopes else ", which no workflow may use"
            return f"{words} {self.name} also gave it {listed(more)}{unused}."
        return words if self.changes in scopes else f"{words} Can’t change anything."

    @property
    def no_answer(self) -> str:
        return f"{self.name} didn’t answer just now. Try again in a minute."

    @property
    def unclear(self) -> str:
        return (
            f"{self.name}’s answer didn’t say if the sign-in works, so nothing was changed. Try "
            "again in a few minutes."
        )

    @property
    def whose(self) -> str:
        return (
            f"{self.name} didn’t say which account signed in, so nothing was changed. Try again in "
            "a few minutes."
        )

    @property
    def code_refusals(self) -> Mapping[str, str]:
        not_taken = f"{self.name} didn’t take this sign-in. Start again."
        return {
            **dict.fromkeys(self.over, not_taken),
            "invalid_client": self.app_refused,
            "access_denied": self.app_refused,
            "unauthorized_client": self.app_refused,
        }

    @property
    def refresh_refusals(self) -> Mapping[str, str]:
        return {**self.code_refusals, **dict.fromkeys(self.over, SIGN_IN_AGAIN)}

    def untold(self, status: int, what: str) -> TryLater:
        if status in (408, 429) or status >= 500:
            return TryLater(self.no_answer)
        log.warning("%s's answer about %s can't be read, with status %s", self.name, what, status)
        return TryLater(self.unclear)


SIGN_IN_AGAIN: Final = "The sign-in has ended. Sign in again."


def listed(names: list[str]) -> str:
    said = names[:NAMES_SAID]
    if (left := len(names) - len(said)) > 0:
        said = [*said, f"{left} more"]
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


def shown_name(name: object) -> str | None:
    """A name a provider gave an account, in one short line."""
    return (" ".join(name.split())[:LONGEST_NAME] or None) if isinstance(name, str) else None
