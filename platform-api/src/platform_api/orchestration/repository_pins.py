"""A live workflow reads the GitHub repository that was approved, by the id GitHub gives it
(ADR 0065). The deploy record keeps, for each repository its version reads, the id the name led to
at the press, and a run reads a repository only while its name still leads to that id."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from pydantic import BaseModel, TypeAdapter

from platform_api.orchestration.system_github import GitHubNotRead, SystemGitHub


@dataclass(frozen=True)
class RepositoryPin:
    id: int | None
    """GitHub's id for the repository the name led to at the press. None when it led to none, or
    to one GitHub made after the press, which is not the one approved."""
    moved_to: str | None = None
    """The name GitHub answered for at a run's read, when the repository moved since."""


type RepositoryPins = Mapping[str, RepositoryPin]
"""By the name the version reads, folded to lower case as GitHub reads names."""


def other_repository(repo: str) -> str:
    return (
        f"{repo} is now a different GitHub repository than the one approved, so I read nothing "
        "from it."
    )


def not_checked(repo: str) -> str:
    return f"{repo} wasn’t checked when this version was approved, so I read nothing from it."


def moved(repo: str, now: str) -> str:
    return f"{repo} moved to {now}."


class _Pin(BaseModel):
    id: int | None
    moved_to: str | None = None


_PINS: Final = TypeAdapter(dict[str, _Pin])


def pins_of(value: object) -> RepositoryPins | None:
    """The pins a deploy record's `repositories` column holds. None for a record they aren't
    recorded on yet."""
    if value is None:
        return None
    return {
        name: RepositoryPin(p.id, p.moved_to) for name, p in _PINS.validate_python(value).items()
    }


def pins_json(pins: RepositoryPins) -> dict[str, dict[str, object]]:
    return {
        name: {"id": pin.id, **({} if pin.moved_to is None else {"moved_to": pin.moved_to})}
        for name, pin in pins.items()
    }


UNSURE: Final = frozenset({"unavailable", "rate_limited", "refused", "no_key"})
"""What GitHub answered when the worker can't tell which repository a name leads to, so it asks
again in its next round."""


class GitHubRepositoryIds:
    """The id each name leads to now, for the deploys' worker to record (ADR 0065, 2 and 5)."""

    def __init__(self, github: SystemGitHub) -> None:
        self._github = github

    async def pins(self, names: Iterable[str], pressed_at: datetime) -> RepositoryPins | None:
        """None while GitHub can't say for one of them. A repository GitHub made after the press,
        or none at all, is not the approved one."""
        pins: dict[str, RepositoryPin] = {}
        for name in names:
            found = await self._github.found(name)
            if isinstance(found, GitHubNotRead):
                if found.failure in UNSURE:
                    return None
                pins[name.casefold()] = RepositoryPin(None)
            elif found.created_at is not None and found.created_at > pressed_at:
                pins[name.casefold()] = RepositoryPin(None)
            else:
                now = found.full_name if found.full_name.casefold() != name.casefold() else None
                pins[name.casefold()] = RepositoryPin(found.id, now)
        return pins
