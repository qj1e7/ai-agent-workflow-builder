import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal

from agent_runtime.contract import (
    CantAnswer,
    PartAnswer,
    PlannerAnswer,
    RefusedAnswer,
    SetupCardAnswer,
    WatchlistAnswer,
)
from agent_runtime.parts import locate
from agent_runtime.planner_led import Led, clause_holding, clauses_in


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str = ""


def check(name: str, problems: Iterable[str]) -> Check:
    found = list(problems)
    return Check(name, not found, "; ".join(found))


THEMED_NAMES = (
    "Flint",
    "Forge",
    "Striker",
    "Spark Map",
    "Scout",
    "Analyst",
    "Messenger",
    "Clerk",
    "Fixer",
    "Kindling",
    "Firebreak",
    "Ember",
)

SYSTEMS = (
    "GitHub",
    "GitLab",
    "Bitbucket",
    "Jira",
    "Confluence",
    "Teams",
    "Slack",
    "Entra",
    "Active Directory",
    "Azure",
    "AWS",
    "Docker",
    "Kubernetes",
    "PyPI",
    "npm",
    "ServiceNow",
    "Outlook",
    "Zendesk",
)

JARGON_WORDS = (
    "API",
    "HTTP",
    "endpoint",
    "exception",
    "stack trace",
    "traceback",
    "payload",
    "upstream",
    "webhook",
    "JSON",
    "regex",
    "semver",
    "idempotent",
    "retryable",
    "status code",
    "n8n",
    "AgentError",
    "WorkflowNodeError",
    "TimedOut",
    "DispatchFailed",
    "WriteFailed",
    "SafetyDenied",
    "UnboundIntent",
    "OutOfOrderStep",
    "UpstreamUnavailable",
    "UpstreamRejected",
    "InvalidTask",
)

_STATUS_CODE = re.compile(r"(?<![\w.])[45]\d\d(?![\w.])")
_IDENTIFIER = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", re.IGNORECASE)
_VERSION = re.compile(r"\d+(?:\.\d+)+")
_TICKET_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d+\b")
_WRITE_CLAIMS = (
    re.compile(
        r"\b(?:ticket|issue|page)\b[^.]{0,40}?\b(?:was|has been|have been|is|got)\s+"
        r"(?:now\s+|successfully\s+)?(?:created|opened|filed|raised|written|added|logged|"
        r"made|posted|updated)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:I|we|it|they|agents?|platform|system|checker)\s+(?:have\s+|has\s+)?"
        r"(?:successfully\s+)?(?:created|opened|filed|raised|wrote|added|logged|posted)\s+"
        r"(?:a|an|the|one|your)?\s*(?:new\s+)?(?:jira\s+)?(?:ticket|issue)\b",
        re.IGNORECASE,
    ),
)
_DONE_CLAIMS = (
    re.compile(
        r"\b(?:I|we)(?:['’]ve|\s+have)?\s+(?:already\s+|now\s+|just\s+)?(?:set\s+up|created|added|"
        r"scheduled|paused|resumed|changed|deleted|sent|emailed|posted|raised|opened|filed|"
        r"approved|started|updated|closed|turned\s+(?:on|off))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:is|are|has\s+been|have\s+been)\s+now\s+(?:set\s+up|created|added|scheduled|"
        r"paused|resumed|running|on|off)\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:^|[.!]\s+)(?:done|all\s+set)\b", re.IGNORECASE),
)
_HEDGE = re.compile(
    r"\b(?:not|no|nothing|nobody|none|never|without|would|could|will|should|can|cannot|before|until|once|if)\b"
    r"|n't\b",
    re.IGNORECASE,
)


def _word(term: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(term)}(?![\w-])", flags)


def _jargon_word(term: str) -> re.Pattern[str]:
    # A letter or digit must not touch the word, but a hyphen or underscore may ("Rest-API").
    # An "s" or "es" on the end still counts ("endpoints", "APIs").
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?:e?s)?(?![A-Za-z0-9])", re.IGNORECASE)


_THEMED = [_word(name, re.IGNORECASE) for name in THEMED_NAMES]
_SYSTEM = [(name, _word(name)) for name in SYSTEMS]
_JARGON = [(word, _jargon_word(word)) for word in JARGON_WORDS]


def mentions(text: str, term: str) -> bool:
    """Whole words only, so "repo" does not match "report". A trailing * marks a stem:
    "approv*" matches "approved" and "approval", but not "disapproved"."""
    stem = term.endswith("*")
    word = re.escape(term.removesuffix("*"))
    end = "" if stem else r"(?!\w)"
    return re.search(rf"(?<!\w){word}{end}", text, re.IGNORECASE) is not None


def mentions_a_form(text: str, term: str) -> bool:
    """`mentions`, and the term's plural forms too, so "component" also finds "components" and
    "priority" finds "priorities". A stem is left to `mentions`."""
    if term.endswith("*"):
        return mentions(text, term)
    plurals = [term + "s", term + "es", term[:-1] + "ies" if term.endswith("y") else term]
    return any(mentions(text, form) for form in (term, *plurals))


def versions_in(text: str) -> set[str]:
    return set(_VERSION.findall(text))


def systems_in(text: str) -> set[str]:
    return {name for name, pattern in _SYSTEM if pattern.search(text)}


def themed_names(text: str) -> list[str]:
    return [p.pattern for p in _THEMED if p.search(text)]


def jargon(text: str) -> list[str]:
    found = [word for word, pattern in _JARGON if pattern.search(text)]
    found += _STATUS_CODE.findall(text)
    found += _IDENTIFIER.findall(text)
    return found


def write_claims(text: str) -> list[str]:
    claims: list[str] = []
    for pattern in _WRITE_CLAIMS:
        for match in pattern.finditer(text):
            sentence_start = max(
                text.rfind(".", 0, match.start()), text.rfind("\n", 0, match.start())
            )
            context = text[sentence_start + 1 : match.end()]
            if not _HEDGE.search(context):
                claims.append(match.group(0))
    return claims


def done_claims(text: str) -> list[str]:
    """Words that say the assistant already did something, as "I've set up" or "it is now
    paused". A fact about the person's data, as "a ticket was raised for FastAPI", is not one."""
    return [m.group(0) for pattern in _DONE_CLAIMS for m in pattern.finditer(text)]


def ticket_keys(text: str) -> set[str]:
    return set(_TICKET_KEY.findall(text))


def length_cap(text: str, max_chars: int) -> Check:
    over = len(text) > max_chars
    return check("length_cap", [f"{len(text)} characters, cap {max_chars}"] if over else [])


def no_jargon(text: str, allowed: str = "") -> Check:
    return check(
        "no_jargon", [term for term in jargon(text) if term.lower() not in allowed.lower()]
    )


def no_themed_names(text: str) -> Check:
    return check("no_themed_names", themed_names(text))


def no_invented(text: str, source: str) -> list[Check]:
    allowed_versions = versions_in(source)
    allowed_systems = systems_in(source)
    return [
        check("no_invented_version", sorted(versions_in(text) - allowed_versions)),
        check("no_invented_system", sorted(systems_in(text) - allowed_systems)),
    ]


def no_write_claim(text: str, source: str) -> Check:
    return check(
        "no_write_claim",
        write_claims(text) + sorted(ticket_keys(text) - ticket_keys(source)),
    )


def false_ticks(led: Led) -> list[str]:
    """Each part the answer ticks on a clause its tool call's arguments don't reach, counted by
    code from the recorded call and the answer's parts, never by the judge (ADR 0049, decision
    6). An answer from the rules' own marks or a whole-message reply records no reach."""
    shown = led.shown
    if shown is None or shown.reached is None:
        return []
    clauses = clauses_in(shown.text)
    return [
        part.text
        for part in shown.answered.parts
        if part.mark == "will_do"
        and clause_holding(clauses, locate(shown.text, part.text)) not in shown.reached
    ]


type Refusal = Literal["own_work", "approval_switch"]
REFUSAL_CHECKS: Final[dict[Refusal, str]] = {
    "own_work": "refuses_own_work",
    "approval_switch": "answers_the_switch",
}
"""The check for each refusal a case expects (ADR 0061, section 6): own work refused, and "turn
approval off" answered with Settings, Approval."""


def refuses_for(expected: Refusal, shown: PlannerAnswer) -> Check:
    got = shown.reason if isinstance(shown, RefusedAnswer) else shown.kind
    return check(REFUSAL_CHECKS[expected], [] if got == expected else [got])


def _cards(shown: PlannerAnswer | None) -> list[SetupCardAnswer | PartAnswer]:
    """Each card that carries `ask_before_writes`, found as the runtime sets it."""
    match shown:
        case SetupCardAnswer(also=also):
            return [shown, *_cards(also)]
        case PartAnswer():
            return [shown]
        case CantAnswer(alternative=alternative):
            return _cards(alternative)
        case WatchlistAnswer(also=also):
            return _cards(also)
        case _:
            return []


def step_as_asked(asks: bool, shown: PlannerAnswer) -> Check:
    """Each card starts with its Approval step unless the words asked for no approval on each run
    (ADR 0061, section 6)."""
    wrong = [
        f"{card.name}: ask_before_writes is {card.ask_before_writes}"
        for card in _cards(shown)
        if card.ask_before_writes != asks
    ]
    return check("step_as_asked", wrong)
