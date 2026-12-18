"""Where each Tell of a draft posts, as a setting a person sees and can change (principle 4).

The drafter picks the place, as the team's Teams channel for "tell me". The card shows it as a
guess unless the person's words named that place, and it offers only the places the team's Tell
flow posts to (principle 5). Every place keeps the block our Tell, which reports only what was
read, so a change of place keeps the Tell rule, and code reads the version's risk from it as
before.

Pure."""

import re
from typing import Final

from platform_api.builder.drafted_settings import (
    TELL_PREFIX,
    Mark,
    SettingNow,
    Source,
    Sources,
    TellPlace,
)
from platform_api.builder.workflow_report import TellReach
from platform_api.orchestration import TYPE_OF, PlanBlock, WorkflowPlan
from platform_api.shared import UserId

WHERE: Final = "where"
"""The Tell's parameter that holds its place."""
LABEL: Final = "Where it posts"
_TELLING: Final = r"(?:post|tell|send|share|notify|message|ping|alert|report)"
_OBJECT: Final = (
    r"(?:me|us|it|them|everyone|(?:the|a|an|our|my)\s+(?:team|summary|result|results|list|"
    r"update|updates|digest|report|news|notice))"
)
"""What may stand between the telling verb and the place. Never free words."""
_TEAMS: Final = re.compile(
    rf"\b{_TELLING}(?:\s+{_OBJECT}){{0,2}}\s+(?:in|to|on|into|via|through)\s+"
    r"(?:the\s+|our\s+|my\s+)?(?:team(?:'|’)?s\s+)?(?:ms\s+|microsoft\s+)?teams\b"
    r"(?![-/\w])",
    re.IGNORECASE,
)
_EMAIL: Final = re.compile(
    rf"(?:^|[,;:.!?]\s*|\b(?:and|then|please|also|or)\s+)e-?mail(?:\s+{_OBJECT}){{1,2}}\b"
    rf"|\b{_TELLING}(?:\s+{_OBJECT}){{0,2}}\s+(?:by|via|over)\s+e-?mail\b",
    re.IGNORECASE,
)
"""Only these name where a notice goes: a telling verb, at most an object or two, then Teams
after in, to or on, or by email; or email as the verb at the start of a clause. Any other
mention of Teams or email, such as a repository's name, an inbox read or a post someone else
made, leaves the drafter's pick a guess."""
_NOT: Final = re.compile(r"\b(?:don(?:'|’)?t|do\s+not|never|not|no)\b", re.IGNORECASE)
_CLAUSE: Final = re.compile(r"[.,;!?]|\b(?:but|then|just|instead)\b", re.IGNORECASE)


def tell_id(block: str) -> str:
    return f"{TELL_PREFIX}{block}"


def places_offered(reach: TellReach) -> tuple[TellPlace, ...]:
    """The team's Teams channel always, as a Tell's post waits there until Teams is connected.
    Email only once the Tell flow has the team's email list."""
    return ("channel", "email", "both") if reach.email else ("channel",)


def tell_settings(plan: WorkflowPlan, sources: Sources, reach: TellReach) -> tuple[SettingNow, ...]:
    """Where each Tell posts: filled when the person's words named that place or they chose it,
    and a guess they can change otherwise."""
    places = places_offered(reach)
    settings: list[SettingNow] = []
    for block in _tells(plan):
        where = _where(block)
        given = sources.get(tell_id(block.name))
        source = given if given is not None and given.value == where else None
        mark: Mark = "filled" if source is not None else "guessed"
        settings.append(
            SettingNow(
                tell_id(block.name),
                "tell",
                LABEL,
                where,
                mark,
                source,
                block.name,
                places=places,
                tell_flow=reach.flow,
            )
        )
    return tuple(settings)


def with_tell(plan: WorkflowPlan, block: str, where: str) -> WorkflowPlan:
    """The plan with the Tell posting to `where`, a place its question offered."""
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, WHERE: where}})
        if b.name == block and b.type == TYPE_OF["tell"]
        else b
        for b in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


def tells_in_words(
    plan: WorkflowPlan, sources: Sources, words: str, by: UserId | None
) -> dict[str, Source]:
    """The sources, with each Tell's place filled from the words that named it. Only Teams, email,
    or both read as a place. Anything else leaves the drafter's pick a guess."""
    named = _named(words)
    kept = dict(sources)
    for block in _tells(plan):
        if named is not None and _where(block) == named:
            kept[tell_id(block.name)] = Source(named, "words", by)
    return kept


def tells_read_back(
    before: WorkflowPlan, plan: WorkflowPlan, sources: Sources, by: UserId | None
) -> dict[str, Source]:
    """The sources of a plan read back from n8n: a place changed there is the person's own."""
    was = {b.name: _where(b) for b in _tells(before)}
    kept = dict(sources)
    for block in _tells(plan):
        where = _where(block)
        if block.name in was and was[block.name] != where:
            kept[tell_id(block.name)] = Source(where, "n8n", by)
    return kept


def _tells(plan: WorkflowPlan) -> list[PlanBlock]:
    return [b for b in plan.blocks if b.type == TYPE_OF["tell"]]


def _where(block: PlanBlock) -> str:
    return str(block.parameters.get(WHERE) or "channel")


def _named(words: str) -> TellPlace | None:
    teams, email = _said(_TEAMS, words), _said(_EMAIL, words)
    if teams and email:
        return "both"
    return "channel" if teams else "email" if email else None


def _said(place: re.Pattern[str], words: str) -> bool:
    """The words name the place, and no "don't" or "never" in the same clause takes it back."""
    for found in place.finditer(words):
        before = _CLAUSE.split(words[: found.start()])[-1]
        if not _NOT.search(before):
            return True
    return False
