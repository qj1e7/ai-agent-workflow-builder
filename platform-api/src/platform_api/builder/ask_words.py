"""When a version's Ask an Approver steps ask, as its pages say it: on each run, or only above a
number of records (ADR 0070, section 5). One place, so no two pages say it differently.

Pure."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final

from platform_api.orchestration import (
    ASK_ABOVE,
    EVERY_TIME,
    HIDDEN,
    KEY_SHAPE,
    MANY_RECORDS,
    Above,
    AsksWhen,
    EveryTime,
    NotCounted,
    number_of,
    records_words,
)

USUAL_AT_FIRST: Final = 20
"""The team's usual number until an Admin changes it under Team defaults."""
USE_A_WHOLE_NUMBER: Final = "Use a whole number from 1 to 100."
WHY_SAID: Final[Mapping[str, str]] = {MANY_RECORDS: "can change many records at once"}
"""A reason in the sketch's words, where it has its own."""


def asks_every_time(because: NotCounted) -> str:
    """Why a step asks on each run and takes no number, whether or not it has one."""
    return f"Asks every time, because {_why(because)}."


def _why(because: NotCounted) -> str:
    block = KEY_SHAPE.sub(HIDDEN, because.block)
    return f"“{block}” {WHY_SAID.get(because.why, because.why)}"


def typed_number(typed: str) -> int | None:
    """The number a person typed, or None for anything but a whole number from 1 to 100."""
    number = number_of({ASK_ABOVE: typed})
    return number if isinstance(number, int) else None


@dataclass(frozen=True)
class When:
    asks: AsksWhen = EVERY_TIME
    """When a run is sure to be asked: above the highest number where the steps differ."""
    alike: bool = True
    """Every step of the version asks at the same number, so no run at or under it is asked."""

    @property
    def above(self) -> int | None:
        """The number in use. None where a step asks on each run."""
        return _number(self.asks)

    @property
    def why_unused(self) -> str | None:
        """Why a step with a number asks on each run all the same, naming the block that is why."""
        match self.asks:
            case EveryTime(because=because) if because is not None:
                return f"The step’s number isn’t used, because {_why(because)}."
            case _:
                return None

    @property
    def words(self) -> str:
        """Follows "an Approver" or "approval"."""
        return "on each run" if self.above is None else f"above {records_words(self.above)}"

    @property
    def then(self) -> str:
        """The sentence, after a space, a page adds once it said when the step asks. Empty for a
        step with no number."""
        if self.above is None:
            return f" {self.why_unused}" if self.why_unused else ""
        return f" At {self.above} or fewer, {self._small_runs}."

    @property
    def note(self) -> str | None:
        """`then` as a sentence of its own."""
        return self.then.strip() or None

    @property
    def in_the_sentence(self) -> str:
        """Follows "after approval", with what small runs do. Empty where it asks on each run."""
        if self.above is None:
            return ""
        return f" {self.words}, and at {self.above} or fewer {self._small_runs}"

    @property
    def _small_runs(self) -> str:
        return "nobody is asked" if self.alike else "a run may go on with nobody asked"


ON_EACH_RUN: Final = When()


def when_asked(here: Iterable[AsksWhen], everywhere: Iterable[AsksWhen]) -> When:
    """What a page says of the steps `here`, such as the ones before a write, in a version whose
    steps ask as `everywhere` says."""
    return When(_least(here), len({_number(when) for when in everywhere}) <= 1)


def _least(whens: Iterable[AsksWhen]) -> AsksWhen:
    """Above the highest of the numbers in use. Every time when none is, with the first reason."""
    given = list(whens)
    above = [when for when in given if isinstance(when, Above)]
    if above:
        return max(above, key=lambda when: when.records)
    return next((w for w in given if isinstance(w, EveryTime) and w.because), EVERY_TIME)


def _number(when: AsksWhen) -> int | None:
    return when.records if isinstance(when, Above) else None
