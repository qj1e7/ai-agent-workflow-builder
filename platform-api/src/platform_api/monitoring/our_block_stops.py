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

_REFUSED_READ: Final = re.compile(r"(?P<who>[A-Z]\w+) refused to read (?P<place>.+)\.")
"""A refused read says who refused and what, then the block: "Jira refused to read MOCK in “Read
stale open tickets”." No status code reaches a page."""

_REFUSED_HEADLINE: Final = re.compile(
    rf"(?:{re.escape(NOTHING_READ_YET)} )?(?P<who>[A-Z]\w+) refused to read (?P<place>.+?) "
    r"in “(?P<block>[^”]+)”\.(?: (?P<rest>.*))?",
    re.DOTALL,
)
"""The same stop read back in its new words. Older runs keep "In “block”, Jira refused to read
MOCK (400).", which `_OURS` still reads."""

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


_CODE: Final = re.compile(r"\s*\(\d{3}\)$")
"""An HTTP code that older stored words end a place with: "MOCK (400)". No code reaches a page."""


def _place(place: str) -> str:
    return _CODE.sub("", place)


def _headline(block: str, first: str) -> str:
    refused = _REFUSED_READ.fullmatch(first)
    if refused is not None:
        return (
            f"{refused.group('who')} refused to read {_place(refused.group('place'))} in “{block}”."
        )
    return f"In “{block}”, {_goes_on(first)}"


def _goes_on(said: str) -> str:
    first, _, after = said.partition(" ")
    return f"{first.lower()} {after}".rstrip() if first in GOES_ON_LOWER else said


def our_block_words(block: str, said: str) -> str:
    """The stop's words, from our platform's words for the block's error."""
    first, rest = _split(said.strip())
    headline = _headline(block, first)
    return f"{headline} {rest}" if rest else headline


_MISSING_FIELD: Final = re.compile(
    r"(?P<headline>In “(?P<block>[^”]+)”, the field “[^”]+” is missing from what “[^”]+” passed "
    r"on\.)(?: (?P<rest>.*))?",
    re.DOTALL,
)
"""Read whole, since a block or a field may have a full stop in its name."""


def missing_field_words(block: str, field: str, source: str) -> str:
    """The stop of a step that named a field its data didn't have, whichever block it is."""
    return f"In “{block}”, the field “{field}” is missing from what “{source}” passed on."


def says_a_field_is_missing(stop: OurBlockStop) -> bool:
    return _MISSING_FIELD.fullmatch(stop.headline) is not None


def a_field_is_missing(message: str, block: str | None) -> bool:
    """Whether the stop is of this block, for a field its data didn't have."""
    stop = read_our_block_stop(message, block)
    return stop is not None and says_a_field_is_missing(stop)


def read_our_block_stop(message: str, block: str | None) -> OurBlockStop | None:
    """The headline and the rest, when the stop's words are ours for this block."""
    missing = _MISSING_FIELD.fullmatch(message)
    if missing is not None and missing.group("block") == block:
        return OurBlockStop(missing.group("headline"), missing.group("rest") or "")
    refused = _REFUSED_HEADLINE.fullmatch(message)
    if refused is not None and block is not None and refused.group("block") == block:
        who, place = refused.group("who"), _place(refused.group("place"))
        headline = f"{who} refused to read {place} in “{block}”."
        return OurBlockStop(headline, refused.group("rest") or "")
    found = _OURS.fullmatch(message)
    if found is None or block is None or found.group("block") != block:
        return None
    first, rest = _split(found.group("said"))
    return OurBlockStop(_headline(block, first), rest)
