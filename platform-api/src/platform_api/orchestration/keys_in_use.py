"""The System key each system has now, as the platform's own blocks use it (DG13, ADR 0061,
section 4).

Our Read, Propose a change and Make the approved changes blocks call a system through platform-api,
and n8n's own blocks call it with the key the platform made in n8n. Both use the one System key the
system has on Settings, Systems: its row in orchestration.system_keys. So the place a deploy record
names (the Systems port reads the same row), the place n8n's key reaches and the place our blocks
call are one place, read from one row at the moment of each call.

Pure."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Protocol

type SignInOver = Literal["refused", "no_answer", "not_lent"]
"""Why a step in n8n would find no key that works for a system that signs in: the provider refused
the sign-in, it gave no new token before the last one ended, or it did and n8n doesn't have it."""


@dataclass(frozen=True)
class TokenEnd:
    """When an Admin said a token ends (ADR 0071, build step 6). Nobody guesses it."""

    said: Literal["day", "never", "unknown"]
    on: date | None = None
    """The day, for `day` alone."""


@dataclass(frozen=True)
class KeyRefusal:
    """What platform-api found when it tried the sign-in itself, after its system refused the
    lent token in the middle of a run (ADR 0071, section 7)."""

    system: str
    """As a deploy record names it."""
    found: Literal["over", "works", "cant_tell"]
    may_change: bool = True
    """The access of a sign-in that works lets it change something."""


class KeyRefusals(Protocol):
    async def why_refused(self, keys: Collection[str]) -> KeyRefusal | None:
        """Why one of these keys in n8n, by its id, was refused. None when none of them is a
        sign-in's. It asks the provider, so call it with no database connection held."""
        ...


@dataclass(frozen=True)
class SignedInAt:
    api: str
    """Where the system is called with the token. Its address only names the site (ADR 0071)."""
    may_change: bool
    """The access the provider gave lets it change something."""


@dataclass(frozen=True)
class KeyInUse:
    system: str
    kind: str
    """n8n's credential type, which says how the key signs in."""
    data: Mapping[str, Any] = field(repr=False)
    """The key's fields, the secret included."""
    address: str
    """Where platform-api calls the system, and the address the record and Settings, Systems
    name."""
    account: str | None
    from_settings: bool
    """Key Vault gives it through the platform's settings, so the platform team chose the address.
    An Operator's key is called only through the vetted transport (platform_addresses), unless it
    keeps the address the settings give its system."""
    signs_in: SignedInAt | None = None
    """For a system that signs in, whose key is a token that changes within the hour."""
    ends_on: date | None = None
    """The day an Admin said the key ends."""


class KeysInUse(Protocol):
    async def in_use(self, system: str) -> KeyInUse | None:
        """The system's key now, or None when it has none the platform can open."""
        ...


@dataclass(frozen=True)
class KeyUnusable:
    """The system has a System key the platform can't use now: one it can't open, one whose
    secret the settings no longer give, until the key sweep removes its row, or a sign-in with no
    token to give. Its row still names a place, so a read that must go where records name reads
    nothing rather than go elsewhere."""

    system: str
    why: Literal["cant_open", "refused", "no_answer"] = "cant_open"
    """`refused` and `no_answer` are what the provider of a sign-in said when asked for a token."""


class KeysNow(Protocol):
    async def key_now(self, system: str) -> KeyInUse | KeyUnusable | None:
        """The system's key now, KeyUnusable when it has one the platform can't use, or None when
        it has no System key."""
        ...


@dataclass(frozen=True)
class SettingsKeys:
    """The keys the platform's settings give, for a stack with no n8n, where no System key can be
    made and none added (wiring.HeldNow names the same places)."""

    keys: Mapping[str, KeyInUse]

    async def in_use(self, system: str) -> KeyInUse | None:
        return self.keys.get(system)

    async def key_now(self, system: str) -> KeyInUse | KeyUnusable | None:
        return self.keys.get(system)
