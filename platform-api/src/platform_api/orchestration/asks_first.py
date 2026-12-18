"""What a save on Settings, Systems asks before it pauses anything (ADR 0061, section 4, and ADR
0071, section 7). A system that moves to another address or account, or whose sign-in may do less,
pauses live workflows until each is deployed again. So the tested save names them first, with
nothing changed."""

import hashlib
import hmac
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from platform_api.orchestration.n8n_credentials import Moves, Removing, WasUsed
from platform_api.orchestration.system_catalogue import System, SystemId


class LiveUses(Protocol):
    """The builder's deploy records, as a change on Settings, Systems needs them. Each answer names
    live workflows, and each system goes by the name the workflow report gives it."""

    async def using(self, said: str) -> list[str]:
        """The ones that use the system."""
        ...

    async def would_pause(
        self, said: str, address: str | None, account: str | None, gives: frozenset[str] | None
    ) -> list[str]:
        """The ones that pause once the system is at this address, as this account, with a
        sign-in that gives this."""
        ...


@dataclass(frozen=True)
class AsksFirst:
    """The test passed, and nothing is saved until an Admin says yes."""

    system: SystemId
    moves: Moves
    pauses: tuple[str, ...]
    """The live workflows that pause until each is deployed again."""
    yes: str
    """What a yes to this very question, and to no other, sends back."""


class Asking:
    """Asks about one tested save, unless `yes` answers this very question."""

    def __init__(
        self, uses: LiveUses | None, system: System, yes: str | None, *, any_move: bool = False
    ) -> None:
        self._uses = uses
        self._system = system
        self._yes = yes
        self._any_move = any_move
        """A person may have signed in with the wrong account, so any move is asked about, also one
        that pauses nothing."""
        self.asks: AsksFirst | None = None

    async def may_move(self, moves: Moves) -> bool:
        now = moves.now
        pauses = (
            []
            if self._uses is None
            else await self._uses.would_pause(
                self._system.said, now.address, now.account, moves.gives
            )
        )
        if not pauses and not (self._any_move and moves.was is not None):
            return True
        question = _mark(self._system.id, moves, pauses)
        if self._yes is not None and hmac.compare_digest(self._yes.encode(), question.encode()):
            return True
        self.asks = AsksFirst(self._system.id, moves, tuple(pauses), question)
        return False


@dataclass(frozen=True)
class AsksToRemove:
    """Nothing is removed until an Admin says yes (ADR 0080)."""

    pauses: tuple[str, ...]
    """The live workflows that pause until each is deployed again: every one that uses it."""
    yes: str


class AskingToRemove:
    """Asks about one key each time, unless `yes` answers this very question."""

    def __init__(self, uses: LiveUses | None, system: System, yes: str | None) -> None:
        self._uses = uses
        self._system = system
        self._yes = yes
        self.asks: AsksToRemove | None = None

    async def may_remove(self, removing: Removing) -> bool:
        pauses = [] if self._uses is None else await self._uses.using(self._system.said)
        saved = removing.saved_at.isoformat()
        question = _hashed(["remove", self._system.id, _was(removing.was), saved, pauses])
        if self._yes is not None and hmac.compare_digest(self._yes.encode(), question.encode()):
            return True
        self.asks = AsksToRemove(tuple(pauses), question)
        return False


def _mark(system: str, moves: Moves, pauses: Sequence[str]) -> str:
    was, now = moves.was, moves.now
    return _hashed(
        [
            system,
            None if was is None else _was(was),
            [now.address, now.account, None if moves.gives is None else sorted(moves.gives)],
            list(pauses),
        ]
    )


def _was(was: WasUsed) -> list[object]:
    return [was.points.address, was.points.account, sorted(was.changes)]


def _hashed(said: list[object]) -> str:
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()
