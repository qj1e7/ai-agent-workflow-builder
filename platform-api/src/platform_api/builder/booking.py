import re
from dataclasses import dataclass
from typing import Final, Literal

from platform_api.builder import asks
from platform_api.orchestration import CATALOGUE, NeedsSetup

_CALENDARS: Final = {
    "outlook": "Outlook",
    "outlook calendar": "Outlook",
    "microsoft outlook": "Outlook",
    "microsoft outlook calendar": "Outlook",
    "google calendar": "Google Calendar",
    "exchange": "Microsoft Exchange",
    "microsoft exchange": "Microsoft Exchange",
    "microsoft 365": "Microsoft 365",
}
_SYSTEMS: Final = {s.name.casefold(): s for s in CATALOGUE.values()}
_ANSWER = re.compile(
    r"(?:(?:actually|please|no|yes)[ ,]+)?"
    r"(?:(?:use|try|we use|i use|we have|it['’]s|it is|with|on|via|switch to) )?"
    r"(?P<name>[\w-]+(?: [\w-]+){0,4}?)(?:,? (?:instead|please))?"
)
_CAN_USE = re.compile(
    r"(?:(?:can|could|does|would) (?:you|it|we|this|the workflow) "
    r"(?:use|support|work with|connect to)|what about|how about) (?P<name>.+)"
)
_CANCEL = re.compile(
    r"(?:please )?(?:cancel(?: (?:it|that|this|the request))?|never ?mind|"
    r"stop|forget (?:it|that|this)|scratch that|start (?:over|again|from scratch))"
)
_EXCLUDE = re.compile(
    r"(?:no,? )?(?:no|not|never use|(?:(?:we|i) )?(?:do not|don['’]t) use|anything but) (.+)"
)
_NEEDS_HELP = re.compile(
    r"(?:none|maybe|no idea|idk|unsure|"
    r"(?:(?:i(?:['’]m| am) )?not sure|(?:i )?(?:do not|don['’]t) know)(?: which one)?|"
    r"(?:can you |please )?help(?: me)?|"
    r"(?P<what>what(?: is|['’]s) (?:a |the )?booking system)|"
    r"(?P<where>where (?:do|can) i find (?:it|that|the name)))"
)
_CLARIFY: Final = (
    "Which booking system do you use? You can reply with its name. "
    "Nothing has been booked or approved."
)


@dataclass(frozen=True)
class BookingAnswer:
    text: str
    action: Literal["keep", "close"] = "keep"


def _normal(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".!?")


def bare_calendar(text: str) -> str | None:
    return _CALENDARS.get(_normal(text))


def _known(name: str) -> bool:
    return name in _CALENDARS or name in _SYSTEMS


def answer_booking(text: str, request: str) -> BookingAnswer | None:
    words = _normal(text)
    if _CANCEL.fullmatch(words) and not text.rstrip().endswith("?"):
        return BookingAnswer(
            "I’ll stop asking about the booking system. Nothing was booked or changed.", "close"
        )
    if words in {"only this time", "no, only this time", "just once", "just this once"}:
        return BookingAnswer(
            "Do you want to drop the recurring request? Say “Cancel” to leave it here. "
            "For a one-time booking, use your usual booking system."
        )
    if help_request := _NEEDS_HELP.fullmatch(words):
        if help_request["where"]:
            tip = (
                "Check the sender or link in a past booking confirmation. If you don’t have "
                "one, ask your office team which app or website they use."
            )
        elif help_request["what"]:
            tip = (
                "It’s the app or website where you pick a room or desk and reserve a time. "
                "It might be a calendar or a separate booking tool."
            )
        else:
            tip = (
                "I mean the app or website your team uses to reserve rooms or desks. "
                "A past booking confirmation may show its name."
            )
        return BookingAnswer(
            f"{tip} You can reply with the name or say “Cancel”. Nothing was booked."
        )
    if asks.POLITE_ONLY.fullmatch(words) or words in {
        "yes",
        "yep",
        "sure",
        "fine",
        "no",
        "go ahead",
        "approve",
        "approve it",
        "do it",
        "cancel",
    }:
        return BookingAnswer(_CLARIFY)
    negative = _EXCLUDE.fullmatch(words)
    if negative and (_known(negative[1]) or negative[1].isalpha()):
        return BookingAnswer("Which booking system should I check instead? Nothing has changed.")
    if re.match(
        r"(?:actually,? |please )?(?:move|change|reschedule|make) (?:it|this|that) ", words
    ):
        return BookingAnswer(
            f"Your request is “{request}”. Choose Edit request to change it. "
            "I still need the booking system."
        )
    matched = _CAN_USE.fullmatch(words) or _ANSWER.fullmatch(words)
    if not matched:
        return None
    name = matched["name"]
    alternatives = re.split(r" (?:or|and) ", name)
    if len(alternatives) > 1 and all(map(_known, alternatives)):
        return BookingAnswer(
            "Please choose one booking system. Reply with just its name. Nothing was booked."
        )
    calendar = _CALENDARS.get(name)
    system = _SYSTEMS.get(calendar.casefold() if calendar else name)
    if not calendar and not system and (not name.isalpha() or asks.ask_of(name) != "other"):
        return None
    label = system.name if system else calendar or "that system"
    if system and isinstance(system.setup, NeedsSetup):
        reason = (
            "I can’t use Outlook because Microsoft sign-in isn’t available here."
            if calendar == "Outlook"
            else f"I can’t connect to {label} for reservations. {system.setup.why}"
        )
    else:
        reason = f"I can’t verify a booking connection to {label} here."
    return BookingAnswer(
        f"{reason} Nothing was booked.\n\n"
        f"I kept “{request}”. "
        "You can book directly in your usual system or choose Edit request."
    )
