"""The words for a run that stopped at one of our own blocks (W16c). Our blocks call only our
platform, which refuses in plain words that the block shows in n8n. orchestration writes the
stop from them with the block's name, and the troubleshooter reads them back, so the headline is
the first sentence of our words and the rest says what to do.
"""

import re
from dataclasses import dataclass
from typing import Final

from platform_api.monitoring.source_stops import NOTHING_READ_YET

GOES_ON_LOWER: Final = frozenset(
    {"A", "An", "Each", "It", "No", "Nothing", "Only", "Our", "That", "The", "This", "There"}
)
"""The first words of our platform's refusals that go on in lower case after the block's name.
Any other word, such as a system's name (Jira, GitHub), keeps its capitals."""

_SENTENCE: Final = re.compile(r"(?P<first>.*?[.!?…])(?:\s+(?P<rest>.*))?", re.DOTALL)
_OURS: Final = re.compile(
    rf"(?:{re.escape(NOTHING_READ_YET)} )?In “(?P<block>[^”]+)”, (?P<said>.+)", re.DOTALL
)


@dataclass(frozen=True)
class OurBlockStop:
    headline: str
    """One sentence: the block and what our platform said went wrong."""
    rest: str
    """The rest of our platform's words, which say what to do. Empty when it said no more."""


def _split(said: str) -> tuple[str, str]:
    found = _SENTENCE.fullmatch(said)
    if found is None:
        return f"{said}.", ""
    return found.group("first"), found.group("rest") or ""


def _goes_on(said: str) -> str:
    first, _, after = said.partition(" ")
    return f"{first.lower()} {after}".rstrip() if first in GOES_ON_LOWER else said


def our_block_words(block: str, said: str) -> str:
    """The stop's words, from our platform's words for the block's error."""
    first, rest = _split(said.strip())
    headline = f"In “{block}”, {_goes_on(first)}"
    return f"{headline} {rest}" if rest else headline


def read_our_block_stop(message: str, block: str | None) -> OurBlockStop | None:
    """The headline and the rest, when the stop's words are ours for this block."""
    found = _OURS.fullmatch(message)
    if found is None or block is None or found.group("block") != block:
        return None
    first, rest = _split(found.group("said"))
    return OurBlockStop(f"In “{block}”, {first}", rest)
